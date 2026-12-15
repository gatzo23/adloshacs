"""Tests for Voice-to-Assist (Walkie-Talkie), HA Blueprints YAML validity, and HACS metadata."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys
import types
from unittest.mock import AsyncMock, MagicMock, patch

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _ensure_ha_stubs() -> None:
    """Provide minimal homeassistant module stubs so tests run without full HA installed."""
    if "homeassistant" in sys.modules:
        return

    ha = types.ModuleType("homeassistant")
    components = types.ModuleType("homeassistant.components")
    pn = types.ModuleType("homeassistant.components.persistent_notification")
    pn.async_create = MagicMock()
    ce = types.ModuleType("homeassistant.config_entries")
    ce.ConfigEntry = MagicMock
    core = types.ModuleType("homeassistant.core")
    core.HomeAssistant = MagicMock
    core.Context = MagicMock

    sys.modules["homeassistant"] = ha
    sys.modules["homeassistant.components"] = components
    sys.modules["homeassistant.components.persistent_notification"] = pn
    sys.modules["homeassistant.config_entries"] = ce
    sys.modules["homeassistant.core"] = core


_ensure_ha_stubs()

from custom_components.adlos.crypto import (  # noqa: E402
    derive_room_id,
    derive_room_id_single,
    encrypt_bytes,
    encrypt_text,
)
from custom_components.adlos.pocketbase_listener import PocketBaseListener  # noqa: E402


def _make_listener(stt_entities: list[str] | None = None):
    hass = MagicMock()
    hass.config.language = "de"
    hass.bus = MagicMock()
    hass.states = MagicMock()
    hass.states.async_entity_ids.return_value = stt_entities or []
    hass.states.get.return_value = MagicMock(state="idle")

    entry = MagicMock()
    entry.data = {
        "server_url": "https://pb.example.test",
        "bot_id": "ha_bot_12345678",
        "bot_name": "Home Assistant",
        "paired_users": {},
    }
    entry.options = {}

    session = MagicMock()
    send_cb = AsyncMock(return_value=True)
    voice_cb = AsyncMock(return_value=True)

    listener = PocketBaseListener(
        hass=hass,
        entry=entry,
        session=session,
        send_callback=send_cb,
        send_voice_callback=voice_cb,
    )
    return listener, hass, send_cb, voice_cb


def test_blueprints_valid_yaml_and_hacs_manifest():
    blueprints_dir = REPO_ROOT / "blueprints" / "automation" / "adlos"
    expected = {
        "doorbell_camera_snapshot.yaml",
        "critical_alarm_urgent_tts.yaml",
        "appliance_finished.yaml",
        "away_intrusion_alert.yaml",
        "morning_home_briefing.yaml",
    }
    found = {p.name for p in blueprints_dir.glob("*.yaml")}
    assert expected.issubset(found), f"Missing blueprints: {expected - found}"

    # Register !input tag loader for Home Assistant Blueprint YAML
    class _HABlueprintLoader(yaml.SafeLoader):
        pass

    _HABlueprintLoader.add_constructor("!input", lambda loader, node: f"!input:{loader.construct_scalar(node)}")

    for bp_name in expected:
        raw = (blueprints_dir / bp_name).read_text(encoding="utf-8")
        parsed = yaml.load(raw, Loader=_HABlueprintLoader)
        assert isinstance(parsed, dict)
        assert parsed["blueprint"]["domain"] == "automation"
        assert "adlos.send_message" in raw
        assert "github.com/gatzo23/adloshacs" in parsed["blueprint"]["source_url"]

    # Validate HACS Default Repository requirements
    manifest = json.loads((REPO_ROOT / "custom_components" / "adlos" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["domain"] == "adlos"
    assert manifest["documentation"] == "https://github.com/gatzo23/adloshacs"
    assert manifest["issue_tracker"] == "https://github.com/gatzo23/adloshacs/issues"
    assert manifest["iot_class"] == "cloud_push"
    assert manifest["config_flow"] is True

    hacs = json.loads((REPO_ROOT / "hacs.json").read_text(encoding="utf-8"))
    assert hacs["name"] == "Adlos"
    assert hacs["render_readme"] is True
    assert "iot_class" not in hacs


def test_voice_to_assist_full_flow():
    async def _run():
        listener, hass, send_cb, voice_cb = _make_listener(stt_entities=["stt.faster_whisper"])
        room_key = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
        enc_audio = encrypt_bytes(b"RIFF_FAKE_WAV_AUDIO", room_key)

        # Stub download + delete
        listener._download_and_decrypt_file = AsyncMock(return_value=b"RIFF_FAKE_WAV_AUDIO")
        listener._delete_record = AsyncMock(return_value=True)
        listener._transcribe_audio = AsyncMock(return_value=("Schalte das Wohnzimmerlicht an", True))

        # Stub homeassistant.components.conversation
        conv_mod = types.ModuleType("homeassistant.components.conversation")
        fake_resp = MagicMock()
        fake_resp.response.speech = {"plain": {"speech": "Das Wohnzimmerlicht wurde eingeschaltet."}}
        conv_mod.async_converse = AsyncMock(return_value=fake_resp)

        with patch.dict(sys.modules, {"homeassistant.components.conversation": conv_mod}):
            await listener._handle_user_message(
                record_id="rec_voice_1",
                matched_user=("user_kai", {"name": "Kai", "room_key": room_key}),
                room="room_1234567890",
                sender="Kai",
                raw_text=encrypt_text("🎤 Sprachnachricht", room_key),
                raw_record={"id": "rec_voice_1", "type": "audio", "file": "voice.wav"},
            )

        assert enc_audio.startswith(b"ADG2")
        listener._download_and_decrypt_file.assert_awaited_once()
        listener._delete_record.assert_awaited_once_with("rec_voice_1")
        conv_mod.async_converse.assert_awaited_once()
        call_kwargs = conv_mod.async_converse.call_args.kwargs
        assert call_kwargs["text"] == "Schalte das Wohnzimmerlicht an"
        assert call_kwargs["conversation_id"] == "room_1234567890"
        assert "context" in call_kwargs
        voice_cb.assert_awaited_once_with(
            "room_1234567890",
            "Das Wohnzimmerlicht wurde eingeschaltet.",
            room_key,
        )
        send_cb.assert_not_called()

    asyncio.run(_run())


def test_voice_to_assist_fallback_when_no_stt_configured():
    async def _run():
        listener, hass, send_cb, voice_cb = _make_listener(stt_entities=[])
        room_key = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"

        listener._download_and_decrypt_file = AsyncMock(return_value=b"OGG_AUDIO")
        listener._delete_record = AsyncMock(return_value=True)

        await listener._handle_user_message(
            record_id="rec_voice_2",
            matched_user=("user_kai", {"name": "Kai", "room_key": room_key}),
            room="room_1234567890",
            sender="Kai",
            raw_text=encrypt_text("🎤 Sprachnachricht", room_key),
            raw_record={"id": "rec_voice_2", "type": "audio", "file": "memo.ogg"},
        )

        listener._delete_record.assert_awaited_once_with("rec_voice_2")
        send_cb.assert_awaited_once()
        sent_text = send_cb.call_args[0][1]
        assert "kein STT-Dienst" in sent_text
        voice_cb.assert_not_called()

    asyncio.run(_run())


def test_process_record_matches_single_and_double_underscore_room_ids():
    async def _run():
        listener, _, _, _ = _make_listener()
        uid = "13fm5m5s9zhjfxa"
        bot_id = listener.bot_id
        double_room = derive_room_id(uid, bot_id)
        single_room = derive_room_id_single(uid, bot_id)
        assert double_room != single_room

        listener.entry.data["registered_users"] = {
            uid: {"name": "Kai", "room_key": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", "room_id": double_room}
        }
        listener._handle_user_message = AsyncMock()

        # Incoming message from Adlos Flutter app using single-underscore room ID
        await listener._process_record({
            "id": "rec_single_1",
            "room": single_room,
            "sender": "Kai",
            "type": "audio",
            "text": "",
            "file": "voice.wav",
        })
        listener._handle_user_message.assert_awaited_once()
        assert listener._handle_user_message.call_args[0][2] == single_room

        # Also match direct room == bot_id (e.g. "ha_07d3773f14d6")
        listener._handle_user_message.reset_mock()
        await listener._process_record({
            "id": "rec_direct_bot_1",
            "room": bot_id,
            "sender": "Kai",
            "type": "audio",
            "text": "",
            "file": "voice.wav",
        })
        listener._handle_user_message.assert_awaited_once()
        assert listener._handle_user_message.call_args[0][2] == bot_id

    asyncio.run(_run())


def test_prepare_pcm_for_stt_strips_wav_header_and_resamples():
    import io
    import struct
    import wave

    # Build a valid 48kHz stereo 16-bit WAV (0.1s = 4800 stereo frames)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(48000)
        samples = [1000, -1000] * 4800  # stereo L/R
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))

    wav_bytes = buf.getvalue()
    assert wav_bytes[:4] == b"RIFF"

    pcm, is_wav = PocketBaseListener._prepare_pcm_for_stt(wav_bytes, "voice.wav")
    assert is_wav is True
    assert not pcm.startswith(b"RIFF")
    # 0.1s at 16000 Hz mono 16-bit = 1600 samples = 3200 bytes
    assert len(pcm) == 3200
