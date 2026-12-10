"""Unit tests for audio and TTS message support in chad_app."""

from __future__ import annotations

import asyncio
import base64
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _install_ha_stubs() -> None:
    """Install lightweight Home Assistant stubs so chad_app can be imported standalone."""
    if "homeassistant" in sys.modules:
        return

    ha = types.ModuleType("homeassistant")
    components = types.ModuleType("homeassistant.components")
    persistent_notification = types.ModuleType("homeassistant.components.persistent_notification")
    persistent_notification.async_create = MagicMock()

    notify_mod = types.ModuleType("homeassistant.components.notify")

    class NotifyEntity:
        pass

    notify_mod.NotifyEntity = NotifyEntity

    tts_mod = types.ModuleType("homeassistant.components.tts")
    tts_mod.generate_media_source_id = MagicMock(return_value="media-source://tts/tts.piper?message=Rauchmelder")
    tts_mod.async_get_media_source_audio = AsyncMock(return_value=("wav", b"RIFF\x00\x00\x00\x00WAVEfmt "))

    config_entries = types.ModuleType("homeassistant.config_entries")

    class ConfigEntry:
        pass

    config_entries.ConfigEntry = ConfigEntry

    core = types.ModuleType("homeassistant.core")

    class HomeAssistant:
        pass

    class ServiceCall:
        def __init__(self, data: dict):
            self.data = data

    core.HomeAssistant = HomeAssistant
    core.ServiceCall = ServiceCall

    helpers = types.ModuleType("homeassistant.helpers")
    cv = types.ModuleType("homeassistant.helpers.config_validation")
    cv.string = str

    aiohttp_client = types.ModuleType("homeassistant.helpers.aiohttp_client")
    aiohttp_client.async_get_clientsession = MagicMock()

    entity_platform = types.ModuleType("homeassistant.helpers.entity_platform")
    entity_platform.AddEntitiesCallback = object

    components.persistent_notification = persistent_notification
    components.notify = notify_mod
    components.tts = tts_mod
    helpers.config_validation = cv
    helpers.aiohttp_client = aiohttp_client
    helpers.entity_platform = entity_platform

    for name, mod in {
        "homeassistant": ha,
        "homeassistant.components": components,
        "homeassistant.components.persistent_notification": persistent_notification,
        "homeassistant.components.notify": notify_mod,
        "homeassistant.components.tts": tts_mod,
        "homeassistant.config_entries": config_entries,
        "homeassistant.core": core,
        "homeassistant.helpers": helpers,
        "homeassistant.helpers.config_validation": cv,
        "homeassistant.helpers.aiohttp_client": aiohttp_client,
        "homeassistant.helpers.entity_platform": entity_platform,
    }.items():
        sys.modules[name] = mod

    # Stub voluptuous if not installed
    if "voluptuous" not in sys.modules:
        vol = types.ModuleType("voluptuous")
        vol.ALLOW_EXTRA = "ALLOW_EXTRA"
        vol.Optional = lambda key: key
        vol.Required = lambda key: key
        vol.Any = lambda *args: args
        vol.Schema = lambda schema, extra=None: schema
        sys.modules["voluptuous"] = vol

    # Stub qrcode if not installed
    if "qrcode" not in sys.modules:
        qr = types.ModuleType("qrcode")

        class _FakeImg:
            def save(self, path):
                Path(path).write_bytes(b"PNG")

        qr.make = lambda payload: _FakeImg()
        sys.modules["qrcode"] = qr

    # Stub aiohttp if not installed
    if "aiohttp" not in sys.modules:
        try:
            import aiohttp  # noqa: F401
        except ImportError:
            aio = types.ModuleType("aiohttp")

            class _ClientTimeout:
                def __init__(self, total=None, sock_connect=None, sock_read=None):
                    self.total = total

            class _FormData:
                def __init__(self):
                    self._fields = []

                def add_field(self, name, value, filename=None, content_type=None):
                    opts = {"name": name}
                    if filename is not None:
                        opts["filename"] = filename
                    headers = {"Content-Type": content_type} if content_type else {}
                    self._fields.append((opts, headers, value))

            class _ClientSession:
                pass

            aio.ClientTimeout = _ClientTimeout
            aio.FormData = _FormData
            aio.ClientSession = _ClientSession
            sys.modules["aiohttp"] = aio


_install_ha_stubs()

import aiohttp  # noqa: E402
from custom_components.chad_app import _is_audio_file, async_setup_entry  # noqa: E402
from custom_components.chad_app.const import CONF_BOT_ID, CONF_BOT_NAME, CONF_PAIRED_USERS, CONF_SERVER_URL, DOMAIN  # noqa: E402
from custom_components.chad_app.crypto import decrypt_bytes, decrypt_text  # noqa: E402
from custom_components.chad_app.notify import AdlosChadNotifyEntity, AdlosUserNotifyEntity  # noqa: E402


class _FakeResponse:
    def __init__(self, status: int = 200, body: bytes = b"{}", headers: dict | None = None):
        self.status = status
        self._body = body
        self.headers = headers or {}

    async def text(self) -> str:
        return self._body.decode("utf-8", errors="ignore")

    async def read(self) -> bytes:
        return self._body

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


def _extract_form_fields(form_data: aiohttp.FormData) -> dict[str, tuple[dict, object]]:
    fields = {}
    for type_options, headers, value in form_data._fields:
        fields[type_options["name"]] = (type_options, value)
    return fields


class TestAudioSupport(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.room_key = base64.b64encode(os.urandom(32)).decode("utf-8")

        self.posted_calls: list[tuple[str, dict]] = []
        self.get_responses: dict[str, _FakeResponse] = {}

        class _FakeSession:
            def __init__(self, outer):
                self._outer = outer

            def post(self, url, **kwargs):
                self._outer.posted_calls.append((url, kwargs))
                return _FakeResponse(200, b'{"id": "rec1"}')

            def get(self, url, **kwargs):
                return self._outer.get_responses.get(url, _FakeResponse(404, b""))

        self.fake_session = _FakeSession(self)

        # Patch PocketBaseListener.start and async_get_clientsession on chad_app
        import custom_components.chad_app as chad_init

        self._orig_listener_start = chad_init.PocketBaseListener.start
        self._orig_get_session = chad_init.async_get_clientsession
        chad_init.PocketBaseListener.start = AsyncMock()
        chad_init.async_get_clientsession = MagicMock(return_value=self.fake_session)

        self.registered_services: dict[tuple[str, str], object] = {}

        self.hass = MagicMock()
        self.hass.data = {}
        self.hass.config.path = lambda *parts: os.path.join(self.tmp_dir.name, *parts)

        async def _exec(func, *args):
            return func(*args)

        self.hass.async_add_executor_job = _exec
        self.hass.config_entries.async_forward_entry_setups = AsyncMock()
        self.hass.services.async_register = lambda domain, name, handler, schema=None: self.registered_services.__setitem__(
            (domain, name), handler
        )
        self.hass.services.async_call = AsyncMock()
        self.hass.states.async_entity_ids = MagicMock(return_value=["tts.google_translate_de", "tts.piper"])
        self.hass.states.get = MagicMock(return_value=MagicMock(state="2026-12-10T10:00:00+00:00"))

        self.entry = MagicMock()
        self.entry.entry_id = "entry_1"
        self.entry.data = {
            CONF_SERVER_URL: "https://pb.example.com",
            CONF_BOT_ID: "ha_bot_12345678",
            CONF_BOT_NAME: "Home Assistant",
            CONF_PAIRED_USERS: {
                "user12345678901": {
                    "name": "Kai",
                    "room_key": self.room_key,
                }
            },
        }
        self.entry.options = {}
        self.entry.async_on_unload = MagicMock()
        self.entry.add_update_listener = MagicMock()

        ok = await async_setup_entry(self.hass, self.entry)
        self.assertTrue(ok)

    async def asyncTearDown(self) -> None:
        import custom_components.chad_app as chad_init

        chad_init.PocketBaseListener.start = self._orig_listener_start
        chad_init.async_get_clientsession = self._orig_get_session
        self.tmp_dir.cleanup()

    def test_is_audio_file_detection(self) -> None:
        self.assertTrue(_is_audio_file("/config/www/alarm.wav"))
        self.assertTrue(_is_audio_file("voice.MP3"))
        self.assertTrue(_is_audio_file("clip.ogg?v=1"))
        self.assertTrue(_is_audio_file("memo.m4a"))
        self.assertTrue(_is_audio_file("unknown.bin", "audio/mpeg"))
        self.assertFalse(_is_audio_file("snapshot.jpg", "image/jpeg"))
        self.assertFalse(_is_audio_file("photo.png"))

    async def test_send_audio_local_wav_file(self) -> None:
        wav_path = Path(self.tmp_dir.name) / "www" / "rauchmelder.wav"
        wav_path.parent.mkdir(parents=True, exist_ok=True)
        raw_wav = b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00"
        wav_path.write_bytes(raw_wav)

        send_audio = self.registered_services[(DOMAIN, "send_audio")]
        call = sys.modules["homeassistant.core"].ServiceCall({"audio": "/local/rauchmelder.wav", "target": "Kai"})
        await send_audio(call)

        self.assertEqual(len(self.posted_calls), 1)
        _, kwargs = self.posted_calls[0]
        fields = _extract_form_fields(kwargs["data"])
        self.assertEqual(fields["type"][1], "audio")
        self.assertEqual(decrypt_text(fields["text"][1], self.room_key), "🎤 Sprachnachricht")
        self.assertEqual(decrypt_bytes(fields["file"][1], self.room_key), raw_wav)
        self.assertEqual(fields["file"][0]["filename"], "rauchmelder.wav")

    async def test_send_audio_via_tts_entity(self) -> None:
        tts_mod = sys.modules["homeassistant.components.tts"]
        tts_bytes = b"RIFF\x10\x00\x00\x00WAVEfmt TTS_DATA"
        tts_mod.generate_media_source_id.reset_mock()
        tts_mod.async_get_media_source_audio = AsyncMock(return_value=("wav", tts_bytes))

        send_audio = self.registered_services[(DOMAIN, "send_audio")]
        call = sys.modules["homeassistant.core"].ServiceCall({
            "tts_entity": "tts.piper",
            "message": "Rauchmelder meldet Rauch",
            "language": "de_DE",
            "target": "Kai",
        })
        await send_audio(call)

        tts_mod.generate_media_source_id.assert_called_once()
        self.assertEqual(len(self.posted_calls), 1)
        _, kwargs = self.posted_calls[0]
        fields = _extract_form_fields(kwargs["data"])
        self.assertEqual(fields["type"][1], "audio")
        self.assertEqual(decrypt_text(fields["text"][1], self.room_key), "Rauchmelder meldet Rauch")
        self.assertEqual(decrypt_bytes(fields["file"][1], self.room_key), tts_bytes)
        self.assertTrue(fields["file"][0]["filename"].endswith(".wav"))

    async def test_send_audio_via_http_url(self) -> None:
        url = "https://example.local/alarm.mp3"
        mp3_bytes = b"ID3\x03\x00\x00\x00\x00\x00\x00FAKE_MP3"
        self.get_responses[url] = _FakeResponse(200, mp3_bytes, {"Content-Type": "audio/mpeg"})

        send_audio = self.registered_services[(DOMAIN, "send_audio")]
        call = sys.modules["homeassistant.core"].ServiceCall({"audio": url, "message": "Feueralarm"})
        await send_audio(call)

        self.assertEqual(len(self.posted_calls), 1)
        _, kwargs = self.posted_calls[0]
        fields = _extract_form_fields(kwargs["data"])
        self.assertEqual(fields["type"][1], "audio")
        self.assertEqual(decrypt_bytes(fields["file"][1], self.room_key), mp3_bytes)
        self.assertEqual(fields["file"][0]["filename"], "alarm.mp3")

    async def test_send_message_auto_detects_audio_path(self) -> None:
        mp3_path = Path(self.tmp_dir.name) / "alarm.mp3"
        mp3_bytes = b"ID3AUDIO"
        mp3_path.write_bytes(mp3_bytes)

        send_message = self.registered_services[(DOMAIN, "send_message")]
        call = sys.modules["homeassistant.core"].ServiceCall({"path": str(mp3_path), "message": "Test Audio"})
        await send_message(call)

        self.assertEqual(len(self.posted_calls), 1)
        _, kwargs = self.posted_calls[0]
        fields = _extract_form_fields(kwargs["data"])
        self.assertEqual(fields["type"][1], "audio")
        self.assertEqual(decrypt_bytes(fields["file"][1], self.room_key), mp3_bytes)

    async def test_send_audio_plain_text_auto_tts(self) -> None:
        tts_mod = sys.modules["homeassistant.components.tts"]
        tts_bytes = b"RIFF\x10\x00\x00\x00WAVEfmt AUTO_TTS"
        tts_mod.generate_media_source_id.reset_mock()
        tts_mod.async_get_media_source_audio = AsyncMock(return_value=("wav", tts_bytes))

        send_audio = self.registered_services[(DOMAIN, "send_audio")]
        call = sys.modules["homeassistant.core"].ServiceCall({
            "audio": "Rauchmelder meldet Rauch",
            "target": "Kai",
        })
        await send_audio(call)

        tts_mod.generate_media_source_id.assert_called_once()
        _, tts_kwargs = tts_mod.generate_media_source_id.call_args
        self.assertEqual(tts_kwargs["engine"], "tts.piper")
        self.assertEqual(tts_kwargs["message"], "Rauchmelder meldet Rauch")

        self.assertEqual(len(self.posted_calls), 1)
        _, kwargs = self.posted_calls[0]
        fields = _extract_form_fields(kwargs["data"])
        self.assertEqual(fields["type"][1], "audio")
        self.assertEqual(decrypt_text(fields["text"][1], self.room_key), "Rauchmelder meldet Rauch")
        self.assertEqual(decrypt_bytes(fields["file"][1], self.room_key), tts_bytes)

    async def test_send_audio_missing_path_does_not_fallback_to_tts(self) -> None:
        tts_mod = sys.modules["homeassistant.components.tts"]
        tts_mod.generate_media_source_id.reset_mock()

        send_audio = self.registered_services[(DOMAIN, "send_audio")]
        call = sys.modules["homeassistant.core"].ServiceCall({
            "audio": "/config/www/does_not_exist.wav",
            "target": "Kai",
        })
        await send_audio(call)

        tts_mod.generate_media_source_id.assert_not_called()
        self.assertEqual(len(self.posted_calls), 0)

    async def test_send_audio_message_only_auto_tts(self) -> None:
        tts_mod = sys.modules["homeassistant.components.tts"]
        tts_bytes = b"RIFF\x10\x00\x00\x00WAVEfmt MSG_ONLY"
        tts_mod.generate_media_source_id.reset_mock()
        tts_mod.async_get_media_source_audio = AsyncMock(return_value=("wav", tts_bytes))

        send_audio = self.registered_services[(DOMAIN, "send_audio")]
        call = sys.modules["homeassistant.core"].ServiceCall({
            "message": "Waschmaschine ist fertig",
            "target": "Kai",
        })
        await send_audio(call)

        tts_mod.generate_media_source_id.assert_called_once()
        self.assertEqual(len(self.posted_calls), 1)
        _, kwargs = self.posted_calls[0]
        fields = _extract_form_fields(kwargs["data"])
        self.assertEqual(fields["type"][1], "audio")
        self.assertEqual(decrypt_bytes(fields["file"][1], self.room_key), tts_bytes)

    async def test_send_message_combined_image_text_and_audio(self) -> None:
        img_path = Path(self.tmp_dir.name) / "www" / "door.jpg"
        img_path.parent.mkdir(parents=True, exist_ok=True)
        img_bytes = b"\xff\xd8\xff\xe0FAKE_JPG"
        img_path.write_bytes(img_bytes)

        tts_mod = sys.modules["homeassistant.components.tts"]
        tts_bytes = b"RIFF\x10\x00\x00\x00WAVEfmt COMBO"
        tts_mod.generate_media_source_id.reset_mock()
        tts_mod.async_get_media_source_audio = AsyncMock(return_value=("wav", tts_bytes))

        send_message = self.registered_services[(DOMAIN, "send_message")]
        call = sys.modules["homeassistant.core"].ServiceCall({
            "title": "Haustür",
            "message": "Bewegung erkannt",
            "image": "/local/door.jpg",
            "audio": "Bewegung an der Haustür",
            "target": "Kai",
        })
        await send_message(call)

        self.assertEqual(len(self.posted_calls), 2)
        # First call: image + text
        first_fields = _extract_form_fields(self.posted_calls[0][1]["data"])
        self.assertEqual(first_fields["type"][1], "image")
        self.assertEqual(decrypt_text(first_fields["text"][1], self.room_key), "Haustür\nBewegung erkannt")
        self.assertEqual(decrypt_bytes(first_fields["file"][1], self.room_key), img_bytes)

        # Second call: audio
        second_fields = _extract_form_fields(self.posted_calls[1][1]["data"])
        self.assertEqual(second_fields["type"][1], "audio")
        self.assertEqual(decrypt_bytes(second_fields["file"][1], self.room_key), tts_bytes)

    async def test_send_message_combined_text_and_audio(self) -> None:
        tts_mod = sys.modules["homeassistant.components.tts"]
        tts_bytes = b"RIFF\x10\x00\x00\x00WAVEfmt TEXT_AUDIO"
        tts_mod.generate_media_source_id.reset_mock()
        tts_mod.async_get_media_source_audio = AsyncMock(return_value=("wav", tts_bytes))

        send_message = self.registered_services[(DOMAIN, "send_message")]
        call = sys.modules["homeassistant.core"].ServiceCall({
            "message": "Rauchmelder im Flur!",
            "audio": "Achtung Rauchmelder",
            "target": "Kai",
        })
        await send_message(call)

        self.assertEqual(len(self.posted_calls), 2)
        # First call: text JSON payload
        first_json = self.posted_calls[0][1]["json"]
        self.assertEqual(first_json["type"], "text")
        self.assertEqual(decrypt_text(first_json["text"], self.room_key), "Rauchmelder im Flur!")

        # Second call: audio FormData payload
        second_fields = _extract_form_fields(self.posted_calls[1][1]["data"])
        self.assertEqual(second_fields["type"][1], "audio")
        self.assertEqual(decrypt_bytes(second_fields["file"][1], self.room_key), tts_bytes)

    async def test_notify_entities_forward_audio_and_tts(self) -> None:
        broadcast = AdlosChadNotifyEntity(self.hass, self.entry)
        await broadcast.async_send_message(
            "Rauchmelder meldet Rauch",
            data={"tts_entity": "tts.piper", "language": "de_DE"},
        )
        args = self.hass.services.async_call.call_args[0]
        self.assertEqual(args[0], DOMAIN)
        self.assertEqual(args[1], "send_message")
        self.assertEqual(args[2]["tts_entity"], "tts.piper")
        self.assertEqual(args[2]["language"], "de_DE")

        user_entity = AdlosUserNotifyEntity(self.hass, self.entry, "user12345678901", "Kai")
        await user_entity.async_send_message(
            "Alarm",
            data={"audio": "/local/rauchmelder.wav"},
        )
        args = self.hass.services.async_call.call_args[0]
        self.assertEqual(args[2]["audio"], "/local/rauchmelder.wav")
        self.assertEqual(args[2]["target"], "user12345678901")


if __name__ == "__main__":
    unittest.main()
