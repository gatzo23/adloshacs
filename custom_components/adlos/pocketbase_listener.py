"""PocketBase Realtime SSE listener, handshake exchange, and ephemeral relay for Adlos."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Callable
import io
import json
import logging
import struct
from typing import Any
from urllib.parse import urlencode, urlsplit
import wave

import aiohttp

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import (
    DOMAIN,
    DEFAULT_SERVER_URL,
    LEGACY_SERVER_HOSTS,
    DEFAULT_BOT_NAME,
    CONF_SERVER_URL,
    CONF_BOT_NAME,
    CONF_BOT_ID,
    CONF_PAIRED_USERS,
    CONF_TARGET_CONTACTS,
    CONF_ASSISTANT_CONVERSATION_AGENT,
    CONF_TOKEN,
    CONF_URL,
    EVENT_ADLOS_MESSAGE_RECEIVED,
    EVENT_ADLOS_HANDSHAKE_RECEIVED,
)
from .crypto import (
    derive_room_id,
    derive_all_room_ids,
    decrypt_text,
    decrypt_bytes,
    encrypt_text,
)

AUDIO_EXTENSIONS = (".m4a", ".mp3", ".ogg", ".oga", ".opus", ".wav", ".aac", ".webm", ".flac", ".amr")

_LOGGER = logging.getLogger(__name__)


def get_clean_base_url(raw_url: str | None) -> str:
    """Normalizes any PocketBase URL to base domain URL e.g. https://your-pocketbase.example.com."""
    url = (raw_url or "").strip()
    if not url:
        return DEFAULT_SERVER_URL
    if not url.startswith("http://") and not url.startswith("https://"):
        url = f"https://{url}"
    url = url.rstrip("/")

    # Strip subpaths if user passed full collection URL
    for suffix in [
        "/api/collections/messages/records",
        "/api/collections/messages",
        "/api/realtime",
        "/api",
    ]:
        if url.endswith(suffix):
            url = url[:-len(suffix)].rstrip("/")
            break

    if not url:
        return DEFAULT_SERVER_URL

    hostname = (urlsplit(url).hostname or "").lower()
    if hostname in LEGACY_SERVER_HOSTS:
        return DEFAULT_SERVER_URL

    return url


class PocketBaseListener:
    """Manages SSE Realtime stream and polling fallback to PocketBase messages collection."""

    MAX_PROCESSED_IDS = 1000
    FAST_POLL_INTERVAL_SECONDS = 15
    SLOW_POLL_INTERVAL_SECONDS = 240
    POLL_CHECK_STEP_SECONDS = 15

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        session: aiohttp.ClientSession,
        send_callback: Callable[[str, str, str | None], Any] | None = None,
        send_voice_callback: Callable[[str, str, str | None], Any] | None = None,
        command_callback: Callable[..., Any] | None = None,
    ) -> None:
        self.hass = hass
        self.entry = entry
        self.session = session
        self.send_callback = send_callback
        self.send_voice_callback = send_voice_callback
        self.command_callback = command_callback

        self._running = False
        self._sse_connected = False
        self._has_connected_once = False
        self._sse_task: asyncio.Task[None] | None = None
        self._poll_task: asyncio.Task[None] | None = None
        self._processed_record_ids: OrderedDict[str, None] = OrderedDict()

    def _mark_record_processed(self, record_id: str) -> None:
        """Records a processed record ID in a bounded FIFO cache without clearing recent IDs."""
        if not record_id:
            return
        self._processed_record_ids[record_id] = None
        self._processed_record_ids.move_to_end(record_id)
        while len(self._processed_record_ids) > self.MAX_PROCESSED_IDS:
            self._processed_record_ids.popitem(last=False)

    @property
    def server_url(self) -> str:
        raw = (
            self.entry.options.get(CONF_SERVER_URL)
            or self.entry.data.get(CONF_SERVER_URL)
            or self.entry.options.get(CONF_URL)
            or self.entry.data.get(CONF_URL)
            or DEFAULT_SERVER_URL
        )
        return get_clean_base_url(raw)

    @property
    def bot_id(self) -> str:
        return (
            self.entry.options.get(CONF_BOT_ID)
            or self.entry.data.get(CONF_BOT_ID)
            or "homeassistant_bot"
        ).strip()

    @property
    def bot_name(self) -> str:
        return (
            self.entry.options.get(CONF_BOT_NAME)
            or self.entry.data.get(CONF_BOT_NAME)
            or DEFAULT_BOT_NAME
        ).strip()

    @property
    def token(self) -> str | None:
        t = self.entry.options.get(CONF_TOKEN) or self.entry.data.get(CONF_TOKEN)
        return str(t).strip() if t else None

    @property
    def paired_users(self) -> dict[str, dict]:
        users = self.entry.options.get(
            CONF_PAIRED_USERS,
            self.entry.data.get(CONF_PAIRED_USERS, {})
        )
        if isinstance(users, dict):
            return dict(users)
        return {}

    def _get_headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    async def start(self) -> None:
        """Starts the background listener tasks."""
        if self._running:
            return
        self._running = True
        self._sse_connected = False
        self._sse_task = self.entry.async_create_background_task(
            self.hass,
            self._sse_loop(),
            name="adlos_pb_sse_loop",
        )
        self._poll_task = self.entry.async_create_background_task(
            self.hass,
            self._poll_loop(),
            name="adlos_pb_poll_loop",
        )
        _LOGGER.info("ADLOS_PB: Started listener for bot '%s' on %s", self.bot_id, self.server_url)

    async def stop(self) -> None:
        """Stops the background listener tasks and waits for clean termination."""
        self._running = False
        self._sse_connected = False

        tasks_to_await: list[asyncio.Task[Any]] = []
        if self._sse_task is not None:
            if not self._sse_task.done():
                self._sse_task.cancel()
            tasks_to_await.append(self._sse_task)
        if self._poll_task is not None:
            if not self._poll_task.done():
                self._poll_task.cancel()
            tasks_to_await.append(self._poll_task)

        if tasks_to_await:
            await asyncio.gather(*tasks_to_await, return_exceptions=True)

        self._sse_task = None
        self._poll_task = None
        _LOGGER.info("ADLOS_PB: Stopped listener for bot '%s'", self.bot_id)

    async def _sse_loop(self) -> None:
        """Main SSE event stream consumer with automatic reconnect."""
        backoff = 2
        while self._running:
            realtime_url = f"{self.server_url}/api/realtime"
            _LOGGER.debug("ADLOS_PB: Connecting to SSE realtime at %s", realtime_url)
            try:
                headers = {
                    "Accept": "text/event-stream",
                    "Cache-Control": "no-cache",
                }
                if self.token:
                    headers["Authorization"] = f"Bearer {self.token}"

                async with self.session.get(
                    realtime_url,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=None, sock_connect=15, sock_read=360),
                ) as resp:
                    if resp.status != 200:
                        self._sse_connected = False
                        _LOGGER.warning(
                            "ADLOS_PB: SSE connection failed with HTTP %s (reconnecting in %ss)",
                            resp.status,
                            backoff,
                        )
                        await asyncio.sleep(backoff)
                        backoff = min(backoff * 2, 60)
                        continue

                    client_id = None
                    event_type = "message"

                    # Read SSE stream line by line
                    while self._running:
                        line_bytes = await resp.content.readline()
                        if not line_bytes:
                            self._sse_connected = False
                            _LOGGER.debug("ADLOS_PB: SSE stream closed by server, reconnecting")
                            break

                        line = line_bytes.decode("utf-8", errors="replace").rstrip("\r\n")

                        # Empty line marks end of SSE event frame -> reset event_type
                        if not line:
                            event_type = "message"
                            continue

                        # SSE comment / keepalive heartbeat line
                        if line.startswith(":"):
                            continue

                        if line.startswith("event:"):
                            event_type = line[6:].strip() or "message"
                        elif line.startswith("data:"):
                            current_event_type = event_type
                            event_type = "message"
                            data_str = line[5:].strip()
                            try:
                                data = json.loads(data_str)
                            except Exception:
                                continue

                            if not isinstance(data, dict):
                                continue

                            # 1. PocketBase PB_CONNECT handshake
                            if current_event_type == "PB_CONNECT":
                                client_id = data.get("clientId")
                                _LOGGER.debug("ADLOS_PB: Received PB_CONNECT with clientId: %s", client_id)
                                if client_id:
                                    subscribed = await self._subscribe_to_messages(client_id)
                                    self._sse_connected = subscribed
                                    if subscribed:
                                        backoff = 2
                            else:
                                # Regular record event
                                await self._handle_incoming_event(data)

                    self._sse_connected = False
                    if self._running:
                        await asyncio.sleep(backoff)
                        backoff = min(backoff * 2, 60)

            except asyncio.CancelledError:
                self._sse_connected = False
                break
            except (aiohttp.ClientPayloadError, aiohttp.ServerDisconnectedError) as err:
                self._sse_connected = False
                if not self._running:
                    break
                # Reverse proxies / Cloudflare Tunnels periodically close idle SSE streams -> normal reconnect.
                _LOGGER.debug(
                    "ADLOS_PB: SSE stream closed by proxy/server (%s), reconnecting in %ss",
                    err,
                    backoff,
                )
                try:
                    await asyncio.sleep(backoff)
                except asyncio.CancelledError:
                    break
                backoff = min(backoff * 2, 60)
            except Exception as err:
                self._sse_connected = False
                if not self._running:
                    break
                _LOGGER.warning(
                    "ADLOS_PB: SSE stream error: %s (reconnecting in %ss)",
                    err,
                    backoff,
                )
                try:
                    await asyncio.sleep(backoff)
                except asyncio.CancelledError:
                    break
                backoff = min(backoff * 2, 60)

    async def _subscribe_to_messages(self, client_id: str) -> bool:
        """Subscribes to messages collection in PocketBase using client_id."""
        url = f"{self.server_url}/api/realtime"
        payload = {
            "clientId": client_id,
            "subscriptions": ["messages"],
        }
        try:
            async with self.session.post(
                url,
                json=payload,
                headers=self._get_headers(),
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status in (200, 204):
                    if not self._has_connected_once:
                        self._has_connected_once = True
                        _LOGGER.info(
                            "ADLOS_PB: Successfully subscribed clientId %s to 'messages'",
                            client_id,
                        )
                    else:
                        _LOGGER.debug(
                            "ADLOS_PB: Re-subscribed clientId %s to 'messages'",
                            client_id,
                        )
                    return True
                resp_text = await resp.text()
                _LOGGER.warning(
                    "ADLOS_PB: Failed to subscribe clientId %s: HTTP %s - %s",
                    client_id,
                    resp.status,
                    resp_text,
                )
        except asyncio.CancelledError:
            raise
        except Exception as err:
            _LOGGER.warning("ADLOS_PB: Exception subscribing to realtime messages: %s", err)
        return False

    async def _poll_loop(self) -> None:
        """Adaptive polling fallback: slow (240s) while SSE is healthy, fast (15s) when disconnected."""
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            return

        while self._running:
            try:
                await self._poll_records()
            except asyncio.CancelledError:
                break
            except Exception as err:
                _LOGGER.debug("ADLOS_PB: Polling fallback exception: %s", err)

            elapsed = 0
            try:
                while self._running:
                    target_interval = (
                        self.SLOW_POLL_INTERVAL_SECONDS
                        if self._sse_connected
                        else self.FAST_POLL_INTERVAL_SECONDS
                    )
                    if elapsed >= target_interval:
                        break
                    sleep_chunk = min(self.POLL_CHECK_STEP_SECONDS, target_interval - elapsed)
                    await asyncio.sleep(sleep_chunk)
                    elapsed += sleep_chunk
            except asyncio.CancelledError:
                break

    def _build_poll_filter_chunks(self) -> list[str]:
        """Builds explicit room/handshake filter chunks compatible with hardened PocketBase relays."""
        rooms: list[str] = []
        seen: set[str] = set()

        def _add(rid: str) -> None:
            r = (rid or "").strip()
            if r and r not in seen and '"' not in r and "'" not in r:
                seen.add(r)
                rooms.append(r)

        _add(self.bot_id)
        for uid, uinfo in self.paired_users.items():
            if isinstance(uinfo, dict):
                _add(str(uinfo.get("room_id") or ""))
                uname = str(uinfo.get("name") or "")
                for cand in all_candidate_rooms(uid, self.bot_id, uname):
                    _add(cand)

        clauses = [f'room = "{r}"' for r in rooms]
        clauses.append('type = "handshake"')
        chunk_size = 8
        return [
            " || ".join(clauses[i : i + chunk_size])
            for i in range(0, len(clauses), chunk_size)
        ]

    async def _poll_records(self) -> None:
        """Queries recent messages from PocketBase using explicit room/handshake filters."""
        for filter_expr in self._build_poll_filter_chunks():
            query = urlencode({
                "perPage": "30",
                "sort": "-created",
                "filter": filter_expr,
            })
            records_url = f"{self.server_url}/api/collections/messages/records?{query}"
            try:
                async with self.session.get(
                    records_url,
                    headers=self._get_headers(),
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as resp:
                    if resp.status != 200:
                        continue
                    data = await resp.json()
                    items = data.get("items", [])
                    for record in items:
                        await self._process_record(record)
            except asyncio.CancelledError:
                raise
            except Exception as err:
                _LOGGER.debug("ADLOS_PB: Poll request failed: %s", err)

    async def _handle_incoming_event(self, data: dict) -> None:
        """Handles an SSE payload with action and record."""
        action = data.get("action")
        record = data.get("record")
        if action in ("create", "update") and isinstance(record, dict):
            await self._process_record(record)

    async def _process_record(self, record: dict) -> None:
        """Core message and handshake processor."""
        record_id = str(record.get("id") or "").strip()
        if not record_id or record_id in self._processed_record_ids:
            return

        sender = str(record.get("sender") or "").strip()
        msg_type = str(record.get("type") or "").strip()
        room = str(record.get("room") or "").strip()
        raw_text = str(record.get("text") or "").strip()

        # Ignore our own messages
        if sender == self.bot_name or sender == "Home Assistant":
            return

        # Case A: Handshake message
        if msg_type == "handshake":
            handled = await self._handle_handshake(record_id, room, raw_text)
            if handled:
                self._mark_record_processed(record_id)
            return

        # Case B: Chat message from a paired user
        paired_users = self.paired_users
        matched_user = None

        for uid, uinfo in paired_users.items():
            if room in derive_all_room_ids(uid, self.bot_id) or room == uinfo.get("room_id"):
                matched_user = (uid, uinfo)
                break

        # Also accept direct messages addressed to bot_id itself (e.g. room == "ha_07d3773f14d6")
        if matched_user is None and room == self.bot_id and paired_users:
            sender_lower = sender.lower()
            for uid, uinfo in paired_users.items():
                uname = str(uinfo.get("name") or "").strip().lower()
                if sender_lower and (sender_lower == uid.lower() or sender_lower == uname):
                    matched_user = (uid, uinfo)
                    break
            if matched_user is None and len(paired_users) == 1:
                uid, uinfo = next(iter(paired_users.items()))
                matched_user = (uid, uinfo)

        if matched_user:
            self._mark_record_processed(record_id)
            await self._handle_user_message(record_id, matched_user, room, sender, raw_text, record)

    async def _handle_handshake(self, record_id: str, room: str, raw_text: str) -> bool:
        """Processes incoming handshake from Adlos App."""
        try:
            payload = json.loads(raw_text) if raw_text.startswith("{") else {}
        except Exception:
            payload = {}

        if not isinstance(payload, dict):
            return False

        sender_id = str(payload.get("sender_id") or "").strip()
        sender_name = str(payload.get("sender_name") or "").strip() or sender_id
        room_key = str(payload.get("room_key") or "").strip()

        if not sender_id:
            return False

        # Verify whether this handshake room matches our bot_id (single '_' or double '__' derivation)
        if room not in derive_all_room_ids(sender_id, self.bot_id):
            # Handshake not for this bot
            return False

        _LOGGER.info(
            "ADLOS_PB: Received valid handshake from '%s' (%s) with room_key for room %s",
            sender_name, sender_id, room
        )

        # 1. Ephemeral relay: delete record from PocketBase immediately
        await self._delete_record(record_id)

        # 2. Persist user in Home Assistant config entry
        await self._save_paired_user(sender_id, sender_name, room_key, room)

        # 3. Fire Home Assistant event
        self.hass.bus.async_fire(
            EVENT_ADLOS_HANDSHAKE_RECEIVED,
            {
                "user_id": sender_id,
                "user_name": sender_name,
                "room_id": room,
                "has_key": bool(room_key),
            },
        )

        # 4. Create persistent notification in HA
        try:
            notification_msg = (
                f"### 🎉 Adlos-Kontakt gekoppelt!\n\n"
                f"**Name:** {sender_name}\n"
                f"**Kontakt-ID:** `{sender_id}`\n"
                f"**Raum-ID:** `{room}`\n\n"
                f"Home Assistant kann ab sofort Benachrichtigungen an **{sender_name}** senden "
                f"und auf Chat-Befehle antworten."
            )
            persistent_notification.async_create(
                self.hass,
                notification_msg,
                title="Adlos Kopplung erfolgreich",
                notification_id=f"adlos_paired_{sender_id}",
            )
        except Exception:
            pass

        # 5. Send welcome message to user in Adlos Chat
        if self.send_callback:
            welcome_text = f"Hallo {sender_name}! Home Assistant ist jetzt erfolgreich mit deiner Adlos-App gekoppelt. 🚀"
            self.entry.async_create_background_task(
                self.hass,
                self.send_callback(room, welcome_text, room_key),
                name="adlos_pb_welcome_message",
            )

        return True

    @staticmethod
    def _is_audio_record(msg_type: str, filename: str) -> bool:
        if (msg_type or "").strip().lower() == "audio":
            return True
        fname = (filename or "").strip().lower()
        return any(fname.endswith(ext) for ext in AUDIO_EXTENSIONS)

    async def _download_and_decrypt_file(
        self,
        record_id: str,
        filename: str,
        room_key: str | None,
    ) -> bytes | None:
        """Downloads an encrypted attachment from PocketBase and decrypts it in RAM."""
        if not record_id or not filename:
            return None
        file_url = f"{self.server_url}/api/files/messages/{record_id}/{filename}"
        headers: dict[str, str] = {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            async with self.session.get(
                file_url,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                if resp.status != 200:
                    _LOGGER.warning("ADLOS_PB: Audio download failed (HTTP %s) for record %s", resp.status, record_id)
                    return None
                raw_bytes = await resp.read()
                if not raw_bytes:
                    return None
                if room_key:
                    return decrypt_bytes(raw_bytes, room_key)
                return raw_bytes
        except asyncio.CancelledError:
            raise
        except Exception as err:
            _LOGGER.warning("ADLOS_PB: Exception downloading audio for record %s: %s", record_id, err)
            return None

    @staticmethod
    def _prepare_pcm_for_stt(audio_bytes: bytes, filename: str) -> tuple[bytes, bool]:
        """Extracts raw 16kHz 16-bit mono PCM frames from a WAV file (stripping the RIFF header).

        Returns (payload_bytes, is_wav_pcm). For non-WAV inputs (e.g. OGG/Opus), returns
        the original bytes with is_wav_pcm=False.
        """
        if len(audio_bytes) >= 12 and audio_bytes[:4] == b"RIFF" and audio_bytes[8:12] == b"WAVE":
            with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                nchannels = wf.getnchannels()
                sampwidth = wf.getsampwidth()
                framerate = wf.getframerate()
                frames = wf.readframes(wf.getnframes())

            if not frames:
                return b"", True

            # Decode to signed 16-bit mono sample list
            if sampwidth == 2:
                total_samples = len(frames) // 2
                raw_samples = struct.unpack(f"<{total_samples}h", frames[: total_samples * 2])
            elif sampwidth == 1:
                raw_samples = tuple((b - 128) << 8 for b in frames)
            else:
                # 24-bit or 32-bit PCM fallback: take top 16 bits of each sample
                step = sampwidth
                count = len(frames) // step
                vals = []
                for i in range(count):
                    chunk = frames[i * step : (i + 1) * step]
                    vals.append(struct.unpack("<h", chunk[-2:])[0])
                raw_samples = tuple(vals)

            if nchannels > 1:
                mono = []
                for i in range(0, len(raw_samples) - nchannels + 1, nchannels):
                    mono.append(sum(raw_samples[i : i + nchannels]) // nchannels)
                samples = mono
            else:
                samples = list(raw_samples)

            # Linear resampling to 16000 Hz if the recorder used another sample rate (e.g. 44100/48000 Hz)
            target_rate = 16000
            if framerate > 0 and framerate != target_rate and len(samples) > 1:
                ratio = framerate / target_rate
                new_len = max(1, int(len(samples) / ratio))
                resampled = []
                max_idx = len(samples) - 1
                for i in range(new_len):
                    pos = i * ratio
                    idx = int(pos)
                    frac = pos - idx
                    if idx >= max_idx:
                        resampled.append(samples[max_idx])
                    else:
                        val = int(samples[idx] * (1.0 - frac) + samples[idx + 1] * frac)
                        resampled.append(max(-32768, min(32767, val)))
                samples = resampled

            pcm_bytes = struct.pack(f"<{len(samples)}h", *samples)
            _LOGGER.info(
                "ADLOS_PB: Prepared WAV->PCM for STT (orig=%dHz/%dch/%dbit, pcm=%d bytes)",
                framerate,
                nchannels,
                sampwidth * 8,
                len(pcm_bytes),
            )
            return pcm_bytes, True

        return audio_bytes, False

    def _get_preferred_assist_pipeline(self) -> Any | None:
        """Returns Home Assistant's preferred Assist pipeline if configured."""
        try:
            from homeassistant.components import assist_pipeline
            return assist_pipeline.async_get_pipeline(self.hass)
        except Exception:
            return None

    async def _transcribe_audio(
        self,
        audio_bytes: bytes,
        filename: str,
    ) -> tuple[str | None, bool]:
        """Transcribes incoming voice bytes using the preferred HA Assist pipeline STT (or fallback STT entity).

        Returns (transcript, stt_available).
        """
        pipeline = self._get_preferred_assist_pipeline()
        chosen_entity_id: str | None = None
        preferred_lang: str | None = None

        if pipeline is not None and getattr(pipeline, "stt_engine", None):
            chosen_entity_id = str(pipeline.stt_engine).strip()
            preferred_lang = getattr(pipeline, "stt_language", None) or getattr(pipeline, "language", None)

        if not chosen_entity_id:
            try:
                stt_entities = list(self.hass.states.async_entity_ids("stt"))
            except Exception:
                stt_entities = []

            if not stt_entities:
                return None, False

            available: list[str] = []
            for ent_id in stt_entities:
                st = self.hass.states.get(ent_id)
                if getattr(st, "state", None) not in ("unavailable", "unknown"):
                    available.append(ent_id)
            candidates = available or stt_entities

            chosen_entity_id = candidates[0]
            for preferred in ("google_ai", "whisper", "faster_whisper", "home_assistant_cloud", "cloud"):
                for ent_id in candidates:
                    if preferred in ent_id.lower():
                        chosen_entity_id = ent_id
                        break
                else:
                    continue
                break

        try:
            from homeassistant.components import stt as ha_stt

            entity = ha_stt.async_get_speech_to_text_entity(self.hass, chosen_entity_id)
            if entity is None:
                return None, False

            stream_bytes, is_wav_pcm = self._prepare_pcm_for_stt(audio_bytes, filename)
            if not stream_bytes:
                _LOGGER.warning("ADLOS_PB: Empty audio payload after WAV/PCM preparation for %s", filename)
                return None, True

            fname = (filename or "").lower()
            if is_wav_pcm or fname.endswith(".wav"):
                if not is_wav_pcm:
                    _LOGGER.warning(
                        "ADLOS_PB: Audio file %s does not have a valid RIFF/WAVE header (possible room_key mismatch; first 4 bytes=%r)",
                        filename,
                        audio_bytes[:4],
                    )
                audio_format = ha_stt.AudioFormats.WAV
                audio_codec = ha_stt.AudioCodecs.PCM
            else:
                audio_format = ha_stt.AudioFormats.OGG
                audio_codec = ha_stt.AudioCodecs.OPUS

            lang = preferred_lang or getattr(getattr(self.hass, "config", None), "language", None) or "de-DE"
            metadata = ha_stt.SpeechMetadata(
                language=lang,
                format=audio_format,
                codec=audio_codec,
                bit_rate=ha_stt.AudioBitRates.BITRATE_16,
                sample_rate=ha_stt.AudioSampleRates.SAMPLERATE_16000,
                channel=ha_stt.AudioChannels.CHANNEL_MONO,
            )

            async def _audio_stream():
                chunk_size = 4096
                for idx in range(0, len(stream_bytes), chunk_size):
                    yield stream_bytes[idx:idx + chunk_size]

            result = await entity.async_process_audio_stream(metadata, _audio_stream())
            if result and getattr(result, "text", None):
                return str(result.text).strip(), True
            _LOGGER.warning(
                "ADLOS_PB: STT entity '%s' (lang=%s) returned empty transcript (result=%s)",
                chosen_entity_id,
                lang,
                getattr(result, "result", None),
            )
            return None, True
        except Exception as err:
            _LOGGER.warning("ADLOS_PB: STT transcription via '%s' failed: %s", chosen_entity_id, err)
            return None, True

    async def _handle_user_message(
        self,
        record_id: str,
        matched_user: tuple[str, dict],
        room: str,
        sender: str,
        raw_text: str,
        raw_record: dict,
    ) -> None:
        """Processes an incoming chat or voice message from a paired user."""
        user_id, uinfo = matched_user
        user_name = uinfo.get("name") or sender or user_id
        room_key = uinfo.get("room_key")

        msg_type = str(raw_record.get("type") or "").strip()
        filename = str(raw_record.get("file") or "").strip()
        is_voice = bool(filename) and self._is_audio_record(msg_type, filename)

        # 1. Decrypt text if encrypted
        decrypted_text = decrypt_text(raw_text, room_key) if room_key else raw_text

        # 1b. Voice-to-Assist: download & decrypt audio BEFORE deleting ephemeral record
        audio_bytes: bytes | None = None
        if is_voice:
            audio_bytes = await self._download_and_decrypt_file(record_id, filename, room_key)

        _LOGGER.info("ADLOS_PB: Incoming %s from %s in %s: %s", "voice" if is_voice else "message", user_name, room, decrypted_text)

        # 2. Ephemeral relay: delete record from PocketBase immediately
        await self._delete_record(record_id)

        if is_voice:
            transcript: str | None = None
            stt_available = False
            if audio_bytes:
                transcript, stt_available = await self._transcribe_audio(audio_bytes, filename)

            effective_text = transcript or ""
            self.hass.bus.async_fire(
                EVENT_ADLOS_MESSAGE_RECEIVED,
                {
                    "user_id": user_id,
                    "user_name": user_name,
                    "room": room,
                    "text": effective_text or decrypted_text,
                    "is_voice": True,
                    "transcript": transcript,
                    "record": raw_record,
                },
            )

            if not stt_available:
                if self.send_callback:
                    await self.send_callback(
                        room,
                        "🎙️ Sprachnachricht empfangen – in Home Assistant ist aktuell kein STT-Dienst (z. B. Whisper) konfiguriert.",
                        room_key,
                    )
                return

            if not transcript:
                if self.send_callback:
                    await self.send_callback(
                        room,
                        "🎙️ Sprachnachricht konnte leider nicht verstanden werden. Bitte erneut versuchen.",
                        room_key,
                    )
                return

            _LOGGER.info("ADLOS_PB: Voice-to-Assist transcript from %s: %s", user_name, transcript)
            await self._process_conversation(
                room, user_id, user_name, transcript, room_key, reply_as_voice=True
            )
            return

        # 3. Fire HA event for text messages
        self.hass.bus.async_fire(
            EVENT_ADLOS_MESSAGE_RECEIVED,
            {
                "user_id": user_id,
                "user_name": user_name,
                "room": room,
                "text": decrypted_text,
                "is_voice": False,
                "record": raw_record,
            },
        )

        # 4. Conversation API integration (Home Assistant Assist)
        await self._process_conversation(room, user_id, user_name, decrypted_text, room_key)

    async def _process_conversation(
        self,
        room: str,
        user_id: str,
        user_name: str,
        text: str,
        room_key: str | None,
        reply_as_voice: bool = False,
    ) -> None:
        """Sends user message to HA Conversation agent and returns answer (text or TTS voice) back to Adlos."""
        if not text:
            return

        # Built-in personal assistant commands (reminders, news, briefing, status, ack)
        if self.command_callback:
            try:
                handled = await self.command_callback(
                    room, user_id, user_name, text, room_key, reply_as_voice
                )
                if handled:
                    return
            except Exception as cmd_err:
                _LOGGER.warning("ADLOS_PB: Assistant command handler error: %s", cmd_err)

        try:
            from homeassistant.components import conversation
            if hasattr(conversation, "async_converse"):
                pipeline = self._get_preferred_assist_pipeline()
                configured_agent = (
                    self.entry.options.get(CONF_ASSISTANT_CONVERSATION_AGENT)
                    or self.entry.data.get(CONF_ASSISTANT_CONVERSATION_AGENT)
                    or ""
                ).strip()
                agent_id = configured_agent or (
                    getattr(pipeline, "conversation_engine", None) if pipeline else None
                )
                lang = (getattr(pipeline, "language", None) if pipeline else None) or getattr(
                    getattr(self.hass, "config", None), "language", None
                )
                _LOGGER.info(
                    "ADLOS_PB: Forwarding message to Assist (agent=%s, lang=%s): %s",
                    agent_id or "default",
                    lang,
                    text,
                )
                try:
                    from homeassistant.core import Context
                    conv_context = Context()
                except Exception:
                    conv_context = None

                kwargs: dict[str, Any] = {
                    "text": text,
                    "conversation_id": room,
                    "context": conv_context,
                }
                if agent_id:
                    kwargs["agent_id"] = agent_id
                if lang:
                    kwargs["language"] = lang

                result = await conversation.async_converse(self.hass, **kwargs)

                response_text = None
                if hasattr(result, "response") and result.response:
                    speech = getattr(result.response, "speech", {})
                    if isinstance(speech, dict):
                        response_text = speech.get("plain", {}).get("speech")
                elif isinstance(result, dict):
                    speech = result.get("response", {}).get("speech", {})
                    if isinstance(speech, dict):
                        response_text = speech.get("plain", {}).get("speech")

                if response_text:
                    _LOGGER.info("ADLOS_PB: Assist response: %s", response_text)
                    if reply_as_voice and self.send_voice_callback:
                        await self.send_voice_callback(room, response_text, room_key)
                    elif self.send_callback:
                        await self.send_callback(room, response_text, room_key)
                else:
                    _LOGGER.warning("ADLOS_PB: Assist returned empty speech for: %s", text)
        except Exception as err:
            _LOGGER.warning("ADLOS_PB: Conversation processing error: %s", err)

    async def _delete_record(self, record_id: str) -> bool:
        """Ephemeral relay: Deletes message/handshake record from PocketBase."""
        url = f"{self.server_url}/api/collections/messages/records/{record_id}"
        try:
            async with self.session.delete(
                url,
                headers=self._get_headers(),
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status in (200, 204):
                    _LOGGER.debug("ADLOS_PB: Ephemeral deleted record %s from PocketBase", record_id)
                    return True
                _LOGGER.warning("ADLOS_PB: Failed to delete record %s (HTTP %s)", record_id, resp.status)
        except asyncio.CancelledError:
            raise
        except Exception as err:
            _LOGGER.debug("ADLOS_PB: Exception deleting record %s: %s", record_id, err)
        return False

    async def _save_paired_user(
        self,
        user_id: str,
        user_name: str,
        room_key: str,
        room_id: str,
    ) -> None:
        """Updates integration config entry with new paired user."""
        current_users = dict(self.paired_users)
        current_users[user_id] = {
            "contact_id": user_id,
            "name": user_name,
            "room_key": room_key,
            "room_id": room_id,
        }

        # Also update target_contacts string for backwards compatibility
        cur_targets_raw = self.entry.options.get(CONF_TARGET_CONTACTS, self.entry.data.get(CONF_TARGET_CONTACTS, ""))
        targets_list = [t.strip() for t in cur_targets_raw.split(",") if t.strip()]
        if user_id not in targets_list:
            targets_list.append(user_id)

        new_options = dict(self.entry.options)
        new_options[CONF_PAIRED_USERS] = current_users
        new_options[CONF_TARGET_CONTACTS] = ", ".join(targets_list)

        # Update in-memory entry_data immediately so outgoing notifications use the new key before reload finishes
        entry_bucket = self.hass.data.get(DOMAIN, {}).get(self.entry.entry_id)
        if isinstance(entry_bucket, dict):
            entry_bucket[CONF_PAIRED_USERS] = dict(current_users)

        self.hass.config_entries.async_update_entry(self.entry, options=new_options)
        _LOGGER.info("ADLOS_PB: Saved paired user %s. Total paired users: %s", user_name, len(current_users))
