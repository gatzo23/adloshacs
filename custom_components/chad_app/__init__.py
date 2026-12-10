"""Chad App / Adlos Home Assistant Integration with native Adlos protocol, E2EE, and bidirectional chat."""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import os
import re
import time
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    DOMAIN,
    DEFAULT_SERVER_URL,
    DEFAULT_BOT_NAME,
    CONF_SERVER_URL,
    CONF_BOT_NAME,
    CONF_BOT_ID,
    CONF_PAIRED_USERS,
    CONF_ROOM_ID,
    CONF_TARGET_CONTACTS,
    CONF_ENCRYPTION_KEY,
    CONF_TOKEN,
    CONF_URL,
)
from .crypto import (
    derive_room_id,
    encrypt_text,
    encrypt_bytes,
    decode_key_bytes,
)
from .pocketbase_listener import PocketBaseListener, get_clean_base_url

_LOGGER = logging.getLogger(__name__)

AUDIO_EXTENSIONS = (".wav", ".mp3", ".ogg", ".opus", ".m4a", ".aac", ".flac", ".webm")


def _is_audio_file(filename: str | None, content_type: str | None = None) -> bool:
    """Returns True if filename or MIME type indicates an audio file."""
    if content_type and str(content_type).lower().startswith("audio/"):
        return True
    if filename:
        clean = str(filename).lower().split("?", 1)[0].split("#", 1)[0]
        return clean.endswith(AUDIO_EXTENSIONS)
    return False


def _looks_like_file_path(value: str) -> bool:
    """Returns True if a string looks like a local filesystem path or audio filename."""
    cleaned = value.strip()
    if not cleaned:
        return False
    if cleaned.startswith(("/", "./", "../", "~/")):
        return True
    if _is_audio_file(cleaned) and " " not in cleaned:
        return True
    return False


def _read_file_bytes(file_path: str) -> bytes:
    """Synchronously reads bytes from a local file (must be executed in executor)."""
    with open(file_path, "rb") as f:
        return f.read()


def _save_pairing_qr_code(www_dir: str, pairing_payload: str) -> str:
    """Synchronously renders and saves the pairing QR PNG (must be executed in executor)."""
    import qrcode

    img = qrcode.make(pairing_payload)
    os.makedirs(www_dir, exist_ok=True)
    img_path = os.path.join(www_dir, "adlos_qr.png")
    img.save(img_path)
    return img_path


def _resolve_local_file_path(hass: HomeAssistant, raw_path: str | None) -> str | None:
    """Resolves a local filesystem path or Home Assistant /local/... path."""
    if not raw_path:
        return None
    cleaned = str(raw_path).strip()
    if not cleaned:
        return None
    if cleaned == "/local" or cleaned.startswith("/local/"):
        rel_part = cleaned[len("/local"):].split("?", 1)[0].split("#", 1)[0].lstrip("/")
        if not rel_part:
            return None
        return hass.config.path("www", rel_part)
    return cleaned


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Chad App / Adlos from a config entry."""
    hass.data.setdefault(DOMAIN, {})

    # Migrate legacy server URLs to configured DEFAULT_SERVER_URL
    new_data = dict(entry.data)
    data_changed = False
    for key in (CONF_SERVER_URL, CONF_URL):
        if key in new_data and new_data[key]:
            cleaned_val = get_clean_base_url(str(new_data[key]))
            if new_data[key] != cleaned_val:
                new_data[key] = cleaned_val
                data_changed = True

    new_options = dict(entry.options)
    options_changed = False
    for key in (CONF_SERVER_URL, CONF_URL):
        if key in new_options and new_options[key]:
            cleaned_val = get_clean_base_url(str(new_options[key]))
            if new_options[key] != cleaned_val:
                new_options[key] = cleaned_val
                options_changed = True

    if data_changed or options_changed:
        _LOGGER.info(
            "ADLOS: Migrated PocketBase server URL in config entry to %s",
            new_options.get(CONF_SERVER_URL) or new_data.get(CONF_SERVER_URL) or DEFAULT_SERVER_URL,
        )
        hass.config_entries.async_update_entry(
            entry,
            data=new_data if data_changed else entry.data,
            options=new_options if options_changed else entry.options,
        )

    server_url = get_clean_base_url(
        entry.options.get(CONF_SERVER_URL)
        or entry.data.get(CONF_SERVER_URL)
        or entry.options.get(CONF_URL)
        or entry.data.get(CONF_URL)
        or DEFAULT_SERVER_URL
    )
    bot_id = (
        entry.options.get(CONF_BOT_ID)
        or entry.data.get(CONF_BOT_ID)
        or "homeassistant_bot"
    ).strip()
    bot_name = (
        entry.options.get(CONF_BOT_NAME)
        or entry.data.get(CONF_BOT_NAME)
        or DEFAULT_BOT_NAME
    ).strip()
    token = entry.options.get(CONF_TOKEN, entry.data.get(CONF_TOKEN))

    paired_users = entry.options.get(
        CONF_PAIRED_USERS,
        entry.data.get(CONF_PAIRED_USERS, {})
    )
    if not isinstance(paired_users, dict):
        paired_users = {}

    session = async_get_clientsession(hass)

    entry_data = {
        CONF_SERVER_URL: server_url,
        CONF_BOT_ID: bot_id,
        CONF_BOT_NAME: bot_name,
        CONF_TOKEN: token,
        CONF_PAIRED_USERS: dict(paired_users),
    }
    hass.data[DOMAIN][entry.entry_id] = entry_data

    def _resolve_user_key_for_room(room_id: str, custom_key: str | None = None) -> bytes:
        """Determines the AES key for a room."""
        if custom_key and str(custom_key).strip():
            return decode_key_bytes(custom_key)

        # Check in paired users
        cur_users = hass.data[DOMAIN][entry.entry_id].get(CONF_PAIRED_USERS, {})
        for uid, uinfo in cur_users.items():
            u_room = derive_room_id(uid, bot_id)
            if room_id == u_room or room_id == uinfo.get("room_id"):
                r_key = uinfo.get("room_key")
                if r_key:
                    return decode_key_bytes(r_key)

        return b""

    async def _async_send_text_to_room(
        target_room: str,
        text: str,
        custom_key: str | None = None,
        extra_fields: dict | None = None,
    ) -> bool:
        """Sends an encrypted (or plaintext fallback) text message to PocketBase."""
        records_url = f"{server_url}/api/collections/messages/records"
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"

        key_bytes = _resolve_user_key_for_room(target_room, custom_key)
        encrypted_text = encrypt_text(text, key_bytes) if key_bytes else text

        payload = {
            "room": target_room,
            "sender": bot_name,
            "text": encrypted_text,
            "type": "text",
        }

        try:
            async with session.post(
                records_url,
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                resp_text = await resp.text()
                if resp.status in (200, 201, 204):
                    _LOGGER.info("ADLOS: Message sent successfully (HTTP %s) to room %s", resp.status, target_room)
                    return True
                _LOGGER.error("ADLOS: Failed to send message to room %s (HTTP %s): %s", target_room, resp.status, resp_text)
        except Exception as err:
            _LOGGER.error("ADLOS: Exception sending message to room %s: %s", target_room, err)
        return False

    async def _async_send_bytes_to_room(
        target_room: str,
        text: str,
        raw_bytes: bytes,
        filename: str = "snapshot.jpg",
        content_type: str = "image/jpeg",
        custom_key: str | None = None,
        extra_fields: dict | None = None,
        msg_type: str = "image",
    ) -> bool:
        """Sends raw image/audio/file bytes encrypted (or plaintext fallback) to PocketBase in RAM."""
        records_url = f"{server_url}/api/collections/messages/records"
        headers: dict[str, str] = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"

        resolved_type = msg_type or ("audio" if _is_audio_file(filename, content_type) else "image")
        key_bytes = _resolve_user_key_for_room(target_room, custom_key)
        encrypted_file_bytes = encrypt_bytes(raw_bytes, key_bytes) if key_bytes else raw_bytes
        effective_text = text or ("🎤 Sprachnachricht" if resolved_type == "audio" else "")
        encrypted_text = encrypt_text(effective_text, key_bytes) if (effective_text and key_bytes) else effective_text

        default_filename = "audio.wav" if resolved_type == "audio" else "snapshot.jpg"
        default_content_type = "audio/wav" if resolved_type == "audio" else "image/jpeg"

        form_data = aiohttp.FormData()
        form_data.add_field("text", encrypted_text)
        form_data.add_field("sender", bot_name)
        form_data.add_field("room", target_room)
        form_data.add_field("type", resolved_type)
        form_data.add_field(
            "file",
            encrypted_file_bytes,
            filename=filename or default_filename,
            content_type="application/octet-stream" if key_bytes else (content_type or default_content_type),
        )

        try:
            async with session.post(
                records_url,
                data=form_data,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                resp_text = await resp.text()
                if resp.status in (200, 201, 204):
                    _LOGGER.info(
                        "ADLOS: %s sent successfully (HTTP %s) to room %s",
                        resolved_type.capitalize(),
                        resp.status,
                        target_room,
                    )
                    return True
                _LOGGER.error(
                    "ADLOS: Failed to send %s to room %s (HTTP %s): %s",
                    resolved_type,
                    target_room,
                    resp.status,
                    resp_text,
                )
        except Exception as err:
            _LOGGER.error("ADLOS: Exception sending %s to room %s: %s", resolved_type, target_room, err)
        return False

    async def _async_send_file_to_room(
        target_room: str,
        text: str,
        file_path: str,
        custom_key: str | None = None,
        extra_fields: dict | None = None,
        msg_type: str | None = None,
    ) -> bool:
        """Reads a local file via executor and sends it encrypted to PocketBase."""
        resolved_path = _resolve_local_file_path(hass, file_path)
        if not resolved_path or not await hass.async_add_executor_job(os.path.exists, resolved_path):
            _LOGGER.error("ADLOS: File does not exist: '%s'", file_path)
            return False

        try:
            raw_bytes = await hass.async_add_executor_job(_read_file_bytes, resolved_path)
        except Exception as err:
            _LOGGER.error("ADLOS: Could not read file '%s': %s", resolved_path, err)
            return False

        filename = os.path.basename(resolved_path) or ("audio.wav" if msg_type == "audio" else "image.jpg")
        guessed_type, _ = mimetypes.guess_type(filename)
        resolved_type = msg_type or ("audio" if _is_audio_file(filename, guessed_type) else "image")
        default_content_type = "audio/wav" if resolved_type == "audio" else "image/jpeg"
        return await _async_send_bytes_to_room(
            target_room=target_room,
            text=text,
            raw_bytes=raw_bytes,
            filename=filename,
            content_type=guessed_type or default_content_type,
            custom_key=custom_key,
            extra_fields=extra_fields,
            msg_type=resolved_type,
        )

    async def _async_fetch_url_bytes(
        url: str,
        default_filename: str = "audio.wav",
        default_content_type: str = "audio/wav",
    ) -> tuple[bytes, str, str] | None:
        """Downloads media bytes from an HTTP(S) URL."""
        try:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                if resp.status != 200:
                    _LOGGER.error("ADLOS: Failed to download media URL '%s' (HTTP %s)", url, resp.status)
                    return None
                raw_bytes = await resp.read()
                if not raw_bytes:
                    _LOGGER.error("ADLOS: Downloaded media URL '%s' is empty", url)
                    return None
                url_path = url.split("?", 1)[0].split("#", 1)[0]
                filename = os.path.basename(url_path) or default_filename
                content_type = (resp.headers.get("Content-Type") or "").split(";", 1)[0].strip()
                if not content_type:
                    guessed, _ = mimetypes.guess_type(filename)
                    content_type = guessed or default_content_type
                return raw_bytes, filename, content_type
        except Exception as err:
            _LOGGER.error("ADLOS: Exception downloading media URL '%s': %s", url, err)
            return None

    def _resolve_default_tts_entity() -> str | None:
        """Auto-detects an available Home Assistant TTS entity when none is explicitly provided."""
        try:
            tts_entities = list(hass.states.async_entity_ids("tts"))
        except Exception:
            tts_entities = []

        if not tts_entities:
            return None

        # Prefer available (non-unavailable/unknown) entities
        available: list[str] = []
        for ent_id in tts_entities:
            state_obj = hass.states.get(ent_id)
            state_val = getattr(state_obj, "state", None)
            if state_val not in ("unavailable", "unknown"):
                available.append(ent_id)

        candidates = available or tts_entities
        for preferred in ("piper", "home_assistant_cloud", "cloud", "google_translate"):
            for ent_id in candidates:
                if preferred in ent_id.lower():
                    return ent_id
        return candidates[0]

    async def _async_generate_tts_audio(
        tts_entity: str,
        message: str,
        language: str | None = None,
        options: dict | None = None,
    ) -> tuple[bytes, str, str] | None:
        """Generates TTS audio bytes in RAM using Home Assistant's TTS component."""
        try:
            from homeassistant.components.tts import (
                async_get_media_source_audio,
                generate_media_source_id,
            )

            media_source_id = generate_media_source_id(
                hass,
                message=message,
                engine=tts_entity,
                language=language,
                options=options,
            )
            extension, audio_bytes = await async_get_media_source_audio(hass, media_source_id)
            if not audio_bytes:
                _LOGGER.error("ADLOS: TTS engine '%s' returned empty audio", tts_entity)
                return None

            ext = str(extension or "mp3").lstrip(".").lower()
            filename = f"tts_{int(time.time())}.{ext}"
            guessed, _ = mimetypes.guess_type(filename)
            content_type = guessed or f"audio/{ext}"
            return audio_bytes, filename, content_type
        except Exception as err:
            _LOGGER.error("ADLOS: Failed to generate TTS audio via '%s': %s", tts_entity, err)
            return None

    def _parse_recipients(raw_input: Any) -> list[str]:
        """Parses various recipient formats into a list of strings."""
        if not raw_input:
            return []
        if isinstance(raw_input, list):
            res = []
            for item in raw_input:
                res.extend(_parse_recipients(item))
            return res
        if isinstance(raw_input, str):
            parts = re.split(r'[,;\s]+', raw_input.strip())
            return [p.strip() for p in parts if p.strip()]
        return [str(raw_input).strip()]

    def _resolve_target_rooms(specified_targets: list[str], explicit_room: str | None = None) -> list[str]:
        """Resolves target names, IDs, or explicit rooms to derived room IDs."""
        if explicit_room and str(explicit_room).strip():
            return [str(explicit_room).strip()]

        cur_paired = hass.data[DOMAIN][entry.entry_id].get(CONF_PAIRED_USERS, {})

        if not specified_targets:
            # If no target specified, send to all paired users
            if cur_paired:
                return [derive_room_id(uid, bot_id) for uid in cur_paired]
            # Fallback room
            return [derive_room_id("homeassistant_user", bot_id)]

        target_rooms = []
        for rec in specified_targets:
            if not rec:
                continue
            rec_str = str(rec).strip()
            if rec_str.startswith("room:"):
                target_rooms.append(rec_str[5:].strip())
            else:
                matched = False
                for uid, uinfo in cur_paired.items():
                    uname = str(uinfo.get("name", "")).lower()
                    if rec_str.lower() == uid.lower() or (uname and rec_str.lower() in uname):
                        target_rooms.append(derive_room_id(uid, bot_id))
                        matched = True
                        break

                if not matched:
                    # Treat rec_str directly as contact ID
                    target_rooms.append(derive_room_id(rec_str, bot_id))

        return list(dict.fromkeys(target_rooms))

    def _extract_params(call: ServiceCall):
        data = call.data
        extra_data = data.get("data") if isinstance(data.get("data"), dict) else {}

        raw_text = (
            data.get("message")
            or data.get("text")
            or data.get("caption")
            or data.get("content")
            or extra_data.get("message")
            or extra_data.get("text")
            or extra_data.get("caption")
            or ""
        )

        title = data.get("title") or extra_data.get("title")
        if title and raw_text and not str(raw_text).startswith(str(title)):
            text = f"{title}\n{raw_text}"
        elif title and not raw_text:
            text = str(title)
        else:
            text = str(raw_text)

        explicit_room = data.get("room") or extra_data.get("room")
        raw_targets = (
            data.get("target")
            or data.get("targets")
            or data.get("contact_id")
            or extra_data.get("target")
            or extra_data.get("targets")
        )
        parsed_targets = _parse_recipients(raw_targets)
        target_rooms = _resolve_target_rooms(parsed_targets, explicit_room)

        file_path = (
            data.get("path")
            or data.get("image")
            or data.get("file_path")
            or extra_data.get("path")
            or extra_data.get("image")
            or extra_data.get("file_path")
        )
        if file_path:
            file_path = str(file_path).strip()
            if not file_path:
                file_path = None

        custom_key = data.get("encryption_key") or extra_data.get("encryption_key")
        return target_rooms, text, file_path, custom_key

    async def send_message(call: ServiceCall, force_audio: bool = False) -> None:
        """Service to send message, photo, or audio to one or multiple recipients."""
        target_rooms, text, file_path, custom_key = _extract_params(call)
        original_text = text

        call_data = call.data
        extra_data = call_data.get("data") if isinstance(call_data.get("data"), dict) else {}

        # Handle audio path / URL or TTS generation
        raw_audio = (
            call_data.get("audio")
            or extra_data.get("audio")
            or call_data.get("audio_path")
            or extra_data.get("audio_path")
        )
        audio_source = str(raw_audio).strip() if raw_audio and str(raw_audio).strip() else None

        raw_tts_entity = (
            call_data.get("tts_entity")
            or extra_data.get("tts_entity")
            or call_data.get("tts")
            or extra_data.get("tts")
        )
        tts_entity = str(raw_tts_entity).strip() if raw_tts_entity and str(raw_tts_entity).strip() else None

        tts_language = call_data.get("language") or extra_data.get("language")
        if tts_language:
            tts_language = str(tts_language).strip() or None

        tts_options = call_data.get("options") or extra_data.get("options")
        if not isinstance(tts_options, dict):
            tts_options = None

        if force_audio and not audio_source and not tts_entity and file_path:
            audio_source = file_path
            file_path = None

        audio_bytes: bytes | None = None
        audio_local_path: str | None = None
        audio_filename = "audio.wav"
        audio_content_type = "audio/wav"
        audio_caption = original_text
        tts_text_to_speak: str | None = None

        if tts_entity:
            tts_text_to_speak = original_text or (
                audio_source
                if (audio_source and not audio_source.startswith(("http://", "https://")) and not _looks_like_file_path(audio_source))
                else None
            )
            if not tts_text_to_speak:
                _LOGGER.warning("ADLOS: tts_entity '%s' specified without message text", tts_entity)
        elif audio_source:
            if audio_source.startswith(("http://", "https://")):
                fetched = await _async_fetch_url_bytes(
                    audio_source,
                    default_filename="audio.wav",
                    default_content_type="audio/wav",
                )
                if fetched is not None:
                    audio_bytes, audio_filename, audio_content_type = fetched
            else:
                resolved_audio_path = _resolve_local_file_path(hass, audio_source)
                if resolved_audio_path and await hass.async_add_executor_job(os.path.exists, resolved_audio_path):
                    audio_local_path = resolved_audio_path
                elif _looks_like_file_path(audio_source):
                    _LOGGER.error("ADLOS: Audio file does not exist: '%s'", audio_source)
                else:
                    # Plain text passed in the audio field -> automatically synthesize via TTS
                    tts_text_to_speak = audio_source
                    if not audio_caption:
                        audio_caption = audio_source
        elif force_audio and original_text:
            # send_audio called with message only -> automatically synthesize via TTS
            tts_text_to_speak = original_text

        if tts_text_to_speak:
            resolved_tts = tts_entity or _resolve_default_tts_entity()
            if not resolved_tts:
                _LOGGER.error(
                    "ADLOS: Cannot synthesize audio for text '%s' because no TTS entity (tts.*) is configured in Home Assistant",
                    tts_text_to_speak[:60],
                )
            else:
                tts_result = await _async_generate_tts_audio(
                    tts_entity=resolved_tts,
                    message=tts_text_to_speak,
                    language=tts_language,
                    options=tts_options,
                )
                if tts_result is not None:
                    audio_bytes, audio_filename, audio_content_type = tts_result

        has_audio_payload = audio_bytes is not None or audio_local_path is not None

        if force_audio:
            if not has_audio_payload:
                _LOGGER.warning(
                    "ADLOS: send_audio called without valid audio file, URL, or tts_entity + message"
                )
                return
            audio_tasks = []
            for room in target_rooms:
                if audio_bytes is not None:
                    audio_tasks.append(
                        _async_send_bytes_to_room(
                            room,
                            audio_caption,
                            audio_bytes,
                            filename=audio_filename,
                            content_type=audio_content_type,
                            custom_key=custom_key,
                            msg_type="audio",
                        )
                    )
                elif audio_local_path is not None:
                    audio_tasks.append(
                        _async_send_file_to_room(
                            room,
                            audio_caption,
                            audio_local_path,
                            custom_key=custom_key,
                            msg_type="audio",
                        )
                    )
            if audio_tasks:
                await asyncio.gather(*audio_tasks, return_exceptions=True)
            return

        # Handle camera snapshot
        camera_entity = (
            call_data.get("camera")
            or extra_data.get("camera")
            or call_data.get("camera_entity")
            or extra_data.get("camera_entity")
        )
        if not camera_entity and call_data.get("entity_id") and str(call_data.get("entity_id")).startswith("camera."):
            camera_entity = call_data.get("entity_id")
        if camera_entity:
            camera_entity = str(camera_entity).strip() or None

        # Support legacy /api/camera_proxy/camera.xyz references in image/path
        if file_path and file_path.startswith("/api/camera_proxy/"):
            proxy_entity = file_path[len("/api/camera_proxy/"):].split("?", 1)[0].strip()
            if not camera_entity and proxy_entity:
                camera_entity = proxy_entity
            file_path = None

        resolved_file_path = _resolve_local_file_path(hass, file_path)

        snapshot_bytes: bytes | None = None
        snapshot_filename = "snapshot.jpg"
        snapshot_content_type = "image/jpeg"

        if camera_entity and not resolved_file_path:
            try:
                from homeassistant.components.camera import async_get_image

                image_data = await async_get_image(hass, camera_entity)
                if image_data and image_data.content:
                    snapshot_bytes = image_data.content
                    snapshot_content_type = getattr(image_data, "content_type", None) or "image/jpeg"
                    ext = ".png" if "png" in snapshot_content_type.lower() else ".jpg"
                    snapshot_filename = f"{camera_entity.replace('.', '_')}{ext}"
            except Exception as err:
                _LOGGER.error("ADLOS: Failed to take camera snapshot for '%s': %s", camera_entity, err)

        local_file_exists = False
        if resolved_file_path and snapshot_bytes is None:
            local_file_exists = await hass.async_add_executor_job(os.path.exists, resolved_file_path)
            if not local_file_exists:
                _LOGGER.warning("ADLOS: File path '%s' does not exist, sending text only", resolved_file_path)

        # 1. Send image/camera or text message first (unless this was an audio-only call with no text/image)
        should_send_primary = (
            snapshot_bytes is not None
            or (resolved_file_path and local_file_exists)
            or bool(original_text)
            or not has_audio_payload
        )
        if should_send_primary:
            primary_tasks = []
            for room in target_rooms:
                if snapshot_bytes is not None:
                    primary_tasks.append(
                        _async_send_bytes_to_room(
                            room,
                            original_text,
                            snapshot_bytes,
                            filename=snapshot_filename,
                            content_type=snapshot_content_type,
                            custom_key=custom_key,
                            msg_type="image",
                        )
                    )
                elif resolved_file_path and local_file_exists:
                    primary_tasks.append(_async_send_file_to_room(room, original_text, resolved_file_path, custom_key))
                else:
                    primary_tasks.append(_async_send_text_to_room(room, original_text, custom_key))
            if primary_tasks:
                await asyncio.gather(*primary_tasks, return_exceptions=True)

        # 2. Send audio message additionally if requested
        if has_audio_payload:
            audio_tasks = []
            for room in target_rooms:
                if audio_bytes is not None:
                    audio_tasks.append(
                        _async_send_bytes_to_room(
                            room,
                            audio_caption,
                            audio_bytes,
                            filename=audio_filename,
                            content_type=audio_content_type,
                            custom_key=custom_key,
                            msg_type="audio",
                        )
                    )
                elif audio_local_path is not None:
                    audio_tasks.append(
                        _async_send_file_to_room(
                            room,
                            audio_caption,
                            audio_local_path,
                            custom_key=custom_key,
                            msg_type="audio",
                        )
                    )
            if audio_tasks:
                await asyncio.gather(*audio_tasks, return_exceptions=True)

    async def send_photo(call: ServiceCall):
        """Service alias to send photo."""
        await send_message(call)

    async def send_audio(call: ServiceCall):
        """Service to send an encrypted audio file or TTS voice message."""
        await send_message(call, force_audio=True)

    async def register_user(call: ServiceCall):
        """Registers a user contact manually."""
        contact_id = str(call.data.get("contact_id") or call.data.get("id") or "").strip()
        user_name = str(call.data.get("name") or call.data.get("user_name") or "").strip() or contact_id
        if contact_id:
            room_key = str(call.data.get("room_key") or call.data.get("key") or "").strip()
            cur_paired = dict(hass.data[DOMAIN][entry.entry_id].get(CONF_PAIRED_USERS, {}))
            cur_paired[contact_id] = {
                "contact_id": contact_id,
                "name": user_name,
                "room_key": room_key,
                "room_id": derive_room_id(contact_id, bot_id),
            }
            new_options = dict(entry.options)
            new_options[CONF_PAIRED_USERS] = cur_paired
            hass.config_entries.async_update_entry(entry, options=new_options)
            hass.data[DOMAIN][entry.entry_id][CONF_PAIRED_USERS] = cur_paired
            _LOGGER.info("ADLOS: Manually registered user '%s' (%s)", user_name, contact_id)

    async def unregister_user(call: ServiceCall):
        """Unregisters a user contact."""
        contact_id = str(call.data.get("contact_id") or call.data.get("id") or "").strip()
        if contact_id:
            cur_paired = dict(hass.data[DOMAIN][entry.entry_id].get(CONF_PAIRED_USERS, {}))
            cur_paired.pop(contact_id, None)
            new_options = dict(entry.options)
            new_options[CONF_PAIRED_USERS] = cur_paired
            hass.config_entries.async_update_entry(entry, options=new_options)
            hass.data[DOMAIN][entry.entry_id][CONF_PAIRED_USERS] = cur_paired
            _LOGGER.info("ADLOS: Unregistered user contact ID: %s", contact_id)

    send_message_schema = vol.Schema({
        vol.Optional("message"): vol.Any(cv.string, None),
        vol.Optional("text"): vol.Any(cv.string, None),
        vol.Optional("title"): vol.Any(cv.string, None),
        vol.Optional("target"): vol.Any(cv.string, list, None),
        vol.Optional("targets"): vol.Any(cv.string, list, None),
        vol.Optional("room"): vol.Any(cv.string, None),
        vol.Optional("camera"): vol.Any(cv.string, None),
        vol.Optional("camera_entity"): vol.Any(cv.string, None),
        vol.Optional("image"): vol.Any(cv.string, None),
        vol.Optional("audio"): vol.Any(cv.string, None),
        vol.Optional("audio_path"): vol.Any(cv.string, None),
        vol.Optional("tts_entity"): vol.Any(cv.string, None),
        vol.Optional("tts"): vol.Any(cv.string, None),
        vol.Optional("language"): vol.Any(cv.string, None),
        vol.Optional("options"): vol.Any(dict, None),
        vol.Optional("path"): vol.Any(cv.string, None),
        vol.Optional("encryption_key"): vol.Any(cv.string, None),
        vol.Optional("id"): vol.Any(cv.string, None),
    }, extra=vol.ALLOW_EXTRA)

    register_user_schema = vol.Schema({
        vol.Required("contact_id"): cv.string,
        vol.Optional("name"): vol.Any(cv.string, None),
        vol.Optional("room_key"): vol.Any(cv.string, None),
    }, extra=vol.ALLOW_EXTRA)

    unregister_user_schema = vol.Schema({
        vol.Required("contact_id"): cv.string,
    }, extra=vol.ALLOW_EXTRA)

    # Register services exclusively under integration DOMAIN (chad_app)
    hass.services.async_register(DOMAIN, "send_message", send_message, schema=send_message_schema)
    hass.services.async_register(DOMAIN, "send_photo", send_photo, schema=send_message_schema)
    hass.services.async_register(DOMAIN, "send_audio", send_audio, schema=send_message_schema)
    hass.services.async_register(DOMAIN, "register_user", register_user, schema=register_user_schema)
    hass.services.async_register(DOMAIN, "unregister_user", unregister_user, schema=unregister_user_schema)

    # Start PocketBase background listener
    listener = PocketBaseListener(
        hass=hass,
        entry=entry,
        session=session,
        send_callback=_async_send_text_to_room,
    )
    hass.data[DOMAIN][entry.entry_id]["listener"] = listener
    await listener.start()

    # Forward platform setups (notify & image QR code entity)
    await hass.config_entries.async_forward_entry_setups(entry, ["notify", "image"])

    # Create Pairing QR Code Notification in Home Assistant (via executor to avoid blocking event loop)
    try:
        pairing_payload = json.dumps({
            "action": "adlos_bot",
            "id": bot_id,
            "name": bot_name,
            "url": server_url,
            "home_server": server_url,
        })
        www_dir = hass.config.path("www")
        await hass.async_add_executor_job(_save_pairing_qr_code, www_dir, pairing_payload)

        notification_msg = (
            f"### 📱 Adlos App Kopplung\n\n"
            f"Scanne diesen QR-Code mit der Adlos-App (**'Kontakt hinzufügen'**):\n\n"
            f"![QR-Code](/local/adlos_qr.png?t={int(time.time())})\n\n"
            f"- **Bot-ID:** `{bot_id}`\n"
            f"- **Name:** `{bot_name}`\n"
            f"- **Server:** `{server_url}`\n\n"
            f"```json\n{pairing_payload}\n```"
        )
        persistent_notification.async_create(
            hass,
            notification_msg,
            title="Adlos QR-Code",
            notification_id="adlos_pairing_qr",
        )
    except Exception as err:
        _LOGGER.warning("Could not generate pairing QR notification: %s", err)

    # Reload entry when options are updated
    entry.async_on_unload(entry.add_update_listener(async_reload_entry))

    return True


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload config entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    entry_store = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
    listener: PocketBaseListener | None = entry_store.get("listener")
    if listener:
        await listener.stop()

    unload_ok = await hass.config_entries.async_unload_platforms(entry, ["notify", "image"])

    hass.data[DOMAIN].pop(entry.entry_id, None)
    if not hass.data[DOMAIN]:
        for service_name in ("send_message", "send_photo", "send_audio", "register_user", "unregister_user"):
            if hass.services.has_service(DOMAIN, service_name):
                hass.services.async_remove(DOMAIN, service_name)

    return unload_ok
