"""Adlos Home Assistant Integration with native Adlos protocol, E2EE, and bidirectional chat."""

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
    CONF_NEWS_CATEGORIES,
    CONF_NEWS_CUSTOM_FEEDS,
    CONF_TOKEN,
    CONF_URL,
    DEFAULT_NEWS_CATEGORIES,
)
from .news import (
    async_collect_news,
    format_news_message,
    format_news_tts_summary,
    normalize_categories,
    normalize_custom_feeds,
    normalize_keywords,
    update_seen_history,
)
from .crypto import (
    derive_room_id,
    derive_all_room_ids,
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


def _to_bool(value: Any) -> bool:
    """Converts booleans and Home Assistant template strings ('true'/'on'/'1') to bool."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "on")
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
    """Set up Adlos from a config entry."""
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

        # Check in paired users (support both '_' and '__' room derivations, plus direct bot_id room)
        cur_users = hass.data[DOMAIN][entry.entry_id].get(CONF_PAIRED_USERS, {})
        for uid, uinfo in cur_users.items():
            if room_id in derive_all_room_ids(uid, bot_id) or room_id == uinfo.get("room_id"):
                r_key = uinfo.get("room_key")
                if r_key:
                    return decode_key_bytes(r_key)
        if room_id == bot_id and len(cur_users) == 1:
            only_user = next(iter(cur_users.values()))
            if only_user.get("room_key"):
                return decode_key_bytes(only_user["room_key"])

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

    async def send_message(call: ServiceCall) -> None:
        """Service to send message, photo/camera snapshot, and/or audio to one or multiple recipients."""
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

        raw_autoplay = call_data.get("autoplay") if "autoplay" in call_data else extra_data.get("autoplay")
        raw_urgent = call_data.get("urgent") if "urgent" in call_data else extra_data.get("urgent")
        audio_urgent = _to_bool(raw_urgent)
        audio_autoplay = _to_bool(raw_autoplay) or audio_urgent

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
            if should_send_primary:
                await asyncio.sleep(0.15)
            effective_audio_text = audio_caption
            if audio_autoplay or audio_urgent:
                effective_audio_text = json.dumps(
                    {
                        "adlos_audio_meta": True,
                        "autoplay": audio_autoplay,
                        "urgent": audio_urgent,
                        "text": audio_caption or "🎤 Sprachnachricht",
                    },
                    ensure_ascii=False,
                )
            audio_tasks = []
            for room in target_rooms:
                if audio_bytes is not None:
                    audio_tasks.append(
                        _async_send_bytes_to_room(
                            room,
                            effective_audio_text,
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
                            effective_audio_text,
                            audio_local_path,
                            custom_key=custom_key,
                            msg_type="audio",
                        )
                    )
            if audio_tasks:
                await asyncio.gather(*audio_tasks, return_exceptions=True)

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
        vol.Optional("autoplay"): vol.Any(bool, cv.string, None),
        vol.Optional("urgent"): vol.Any(bool, cv.string, None),
        vol.Optional("tts_entity"): vol.Any(cv.string, None),
        vol.Optional("tts"): vol.Any(cv.string, None),
        vol.Optional("language"): vol.Any(cv.string, None),
        vol.Optional("options"): vol.Any(dict, None),
        vol.Optional("path"): vol.Any(cv.string, None),
        vol.Optional("encryption_key"): vol.Any(cv.string, None),
        vol.Optional("id"): vol.Any(cv.string, None),
    }, extra=vol.ALLOW_EXTRA)

    # Register send_message service exclusively under integration DOMAIN (adlos)
    hass.services.async_register(DOMAIN, "send_message", send_message, schema=send_message_schema)

    async def send_news(call: ServiceCall) -> None:
        """Fetches RSS/Atom news feeds and sends them encrypted via Adlos (with optional TTS)."""
        raw_categories = call.data.get("categories")
        raw_custom_feeds = call.data.get("custom_feeds")
        categories = normalize_categories(raw_categories)
        custom_feeds = normalize_custom_feeds(raw_custom_feeds)

        if not categories and not custom_feeds:
            default_cats = entry.options.get(CONF_NEWS_CATEGORIES, DEFAULT_NEWS_CATEGORIES)
            default_custom = entry.options.get(CONF_NEWS_CUSTOM_FEEDS, "")
            categories = normalize_categories(default_cats)
            custom_feeds = normalize_custom_feeds(default_custom)

        try:
            max_items = int(call.data.get("max_items", 3))
        except (TypeError, ValueError):
            max_items = 3
        max_items = max(1, min(max_items, 20))

        only_new = _to_bool(call.data.get("only_new", True))
        keywords = normalize_keywords(call.data.get("keywords"))
        link_format = str(call.data.get("link_format") or "markdown").strip().lower()
        title = call.data.get("title")
        target = call.data.get("target")
        read_aloud = _to_bool(call.data.get("read_aloud", False))
        autoplay_raw = call.data.get("autoplay")
        autoplay = read_aloud if autoplay_raw is None else _to_bool(autoplay_raw)
        tts_entity = call.data.get("tts_entity")
        language = call.data.get("language")
        tts_intro = str(call.data.get("tts_intro") or "Hier sind deine aktuellen Nachrichten.").strip()

        # Load persisted seen article IDs for deduplication
        seen_list: list[str] = []
        news_store = None
        try:
            from homeassistant.helpers.storage import Store
            news_store = Store(hass, 1, f"{DOMAIN}_news_seen_{entry.entry_id}")
            stored = await news_store.async_load()
            if isinstance(stored, dict) and isinstance(stored.get("seen_ids"), list):
                seen_list = [str(x) for x in stored["seen_ids"]]
        except Exception as err:
            _LOGGER.debug("ADLOS News: Storage fallback to memory: %s", err)
            seen_list = list(entry_data.get("news_seen_ids", []))

        grouped_items, new_ids = await async_collect_news(
            session,
            categories=categories,
            custom_feeds=custom_feeds,
            max_items=max_items,
            only_new=only_new,
            seen_ids=set(seen_list),
            keywords=keywords,
        )

        if not grouped_items:
            _LOGGER.info("ADLOS News: No matching/new headlines found; skipping message.")
            return

        message_text = format_news_message(
            grouped_items,
            link_format=link_format,
            title=str(title).strip() if title else None,
        )

        payload: dict[str, Any] = {
            "message": message_text,
        }
        if target:
            payload["target"] = target
        if read_aloud:
            payload["audio"] = format_news_tts_summary(grouped_items, intro=tts_intro)
            payload["autoplay"] = autoplay
            if tts_entity:
                payload["tts_entity"] = tts_entity
            if language:
                payload["language"] = language

        await hass.services.async_call(DOMAIN, "send_message", payload, blocking=True)

        # Persist newly delivered article IDs
        if new_ids:
            updated_seen = update_seen_history(seen_list, new_ids)
            entry_data["news_seen_ids"] = updated_seen
            if news_store is not None:
                try:
                    await news_store.async_save({"seen_ids": updated_seen})
                except Exception as err:
                    _LOGGER.debug("ADLOS News: Failed to save seen IDs: %s", err)

    send_news_schema = vol.Schema({
        vol.Optional("categories"): vol.Any(list, cv.string, None),
        vol.Optional("custom_feeds"): vol.Any(list, cv.string, None),
        vol.Optional("max_items"): vol.Any(int, cv.string, None),
        vol.Optional("only_new"): vol.Any(bool, cv.string, None),
        vol.Optional("keywords"): vol.Any(list, cv.string, None),
        vol.Optional("link_format"): vol.Any(cv.string, None),
        vol.Optional("title"): vol.Any(cv.string, None),
        vol.Optional("target"): vol.Any(cv.string, list, None),
        vol.Optional("read_aloud"): vol.Any(bool, cv.string, None),
        vol.Optional("autoplay"): vol.Any(bool, cv.string, None),
        vol.Optional("tts_entity"): vol.Any(cv.string, None),
        vol.Optional("language"): vol.Any(cv.string, None),
        vol.Optional("tts_intro"): vol.Any(cv.string, None),
    }, extra=vol.ALLOW_EXTRA)

    hass.services.async_register(DOMAIN, "send_news", send_news, schema=send_news_schema)

    async def _async_send_voice_reply_to_room(
        target_room: str,
        reply_text: str,
        custom_key: str | None = None,
    ) -> bool:
        """Sends an Assist reply as encrypted TTS audio using the preferred Assist pipeline (with text fallback)."""
        tts_ent: str | None = None
        tts_lang: str | None = None
        tts_options: dict | None = None
        try:
            from homeassistant.components import assist_pipeline
            pipeline = assist_pipeline.async_get_pipeline(hass)
            if pipeline and getattr(pipeline, "tts_engine", None):
                tts_ent = str(pipeline.tts_engine).strip()
                tts_lang = getattr(pipeline, "tts_language", None) or getattr(pipeline, "language", None)
                voice = getattr(pipeline, "tts_voice", None)
                if voice:
                    tts_options = {"voice": voice}
        except Exception:
            pass

        if not tts_ent:
            tts_ent = _resolve_default_tts_entity()
        if not tts_lang:
            tts_lang = getattr(getattr(hass, "config", None), "language", None) or "de-DE"

        if tts_ent:
            generated = await _async_generate_tts_audio(
                tts_ent, reply_text, language=tts_lang, options=tts_options
            )
            if generated:
                audio_bytes, filename, content_type = generated
                audio_caption = json.dumps({
                    "caption": reply_text,
                    "autoplay": True,
                    "urgent": False,
                })
                return await _async_send_bytes_to_room(
                    target_room,
                    audio_caption,
                    audio_bytes,
                    filename=filename,
                    content_type=content_type,
                    custom_key=custom_key,
                    msg_type="audio",
                )
        return await _async_send_text_to_room(target_room, reply_text, custom_key)

    # Start PocketBase background listener
    listener = PocketBaseListener(
        hass=hass,
        entry=entry,
        session=session,
        send_callback=_async_send_text_to_room,
        send_voice_callback=_async_send_voice_reply_to_room,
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
        if hass.services.has_service(DOMAIN, "send_message"):
            hass.services.async_remove(DOMAIN, "send_message")
        if hass.services.has_service(DOMAIN, "send_news"):
            hass.services.async_remove(DOMAIN, "send_news")

    return unload_ok
