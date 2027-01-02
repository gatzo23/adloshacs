"""Tests for Adlos Personal Assistant (context routing, quiet queue, reminders, briefing, chat commands, blueprints)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import sys
import types
from unittest.mock import MagicMock

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _ensure_ha_stubs() -> None:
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
    core.ServiceCall = MagicMock
    core.Context = MagicMock
    helpers = types.ModuleType("homeassistant.helpers")
    cv = types.ModuleType("homeassistant.helpers.config_validation")
    cv.string = str
    aiohttp_client = types.ModuleType("homeassistant.helpers.aiohttp_client")
    aiohttp_client.async_get_clientsession = MagicMock()

    sys.modules["homeassistant"] = ha
    sys.modules["homeassistant.components"] = components
    sys.modules["homeassistant.components.persistent_notification"] = pn
    sys.modules["homeassistant.config_entries"] = ce
    sys.modules["homeassistant.core"] = core
    sys.modules["homeassistant.helpers"] = helpers
    sys.modules["homeassistant.helpers.config_validation"] = cv
    sys.modules["homeassistant.helpers.aiohttp_client"] = aiohttp_client


_ensure_ha_stubs()

from custom_components.adlos.assistant import (  # noqa: E402
    evaluate_delivery_mode,
    format_briefing_outputs,
    format_reminders_list,
    is_in_quiet_hours,
    parse_assistant_chat_command,
    parse_clarification_reply,
    weather_clothing_tip,
)
from custom_components.adlos.news import NewsItem  # noqa: E402


def test_quiet_hours_overnight_and_daytime():
    # Overnight window 22:30 -> 07:00
    assert is_in_quiet_hours(datetime(2027, 1, 2, 23, 15), "22:30", "07:00") is True
    assert is_in_quiet_hours(datetime(2027, 1, 2, 6, 45), "22:30", "07:00") is True
    assert is_in_quiet_hours(datetime(2027, 1, 2, 7, 0), "22:30", "07:00") is False
    assert is_in_quiet_hours(datetime(2027, 1, 2, 14, 0), "22:30", "07:00") is False

    # Daytime window 12:00 -> 13:30
    assert is_in_quiet_hours(datetime(2027, 1, 2, 12, 30), "12:00", "13:30") is True
    assert is_in_quiet_hours(datetime(2027, 1, 2, 14, 0), "12:00", "13:30") is False


def test_evaluate_delivery_mode_contexts():
    # Quiet hours + normal -> queue
    assert evaluate_delivery_mode(priority="normal", is_home=True, quiet_hours=True) == {
        "action": "queue",
        "read_aloud": False,
        "autoplay": False,
        "urgent": False,
    }
    # Quiet hours + urgent -> immediate alarm TTS
    assert evaluate_delivery_mode(priority="urgent", is_home=False, quiet_hours=True) == {
        "action": "send",
        "read_aloud": True,
        "autoplay": True,
        "urgent": True,
    }
    # Away from home + normal -> silent text only
    assert evaluate_delivery_mode(priority="normal", is_home=False, at_desk=False, quiet_hours=False) == {
        "action": "send",
        "read_aloud": False,
        "autoplay": False,
        "urgent": False,
    }
    # Home / at desk + normal -> TTS autoplay
    assert evaluate_delivery_mode(priority="normal", is_home=True, at_desk=True, quiet_hours=False) == {
        "action": "send",
        "read_aloud": True,
        "autoplay": True,
        "urgent": False,
    }


def test_weather_clothing_tip_and_briefing_formatting():
    tip = weather_clothing_tip("rainy", 6.0)
    assert "Regenschirm" in tip
    assert "Jacke" in tip

    news_item = NewsItem(
        title="Neue KI-Chips vorgestellt",
        link="https://www.heise.de/news/chips.html",
        item_id="id1",
        category_key="technik",
        category_label="Technik",
    )
    chat_text, tts_text = format_briefing_outputs(
        user_name="Kai",
        weather_summary="rainy (6 °C)",
        weather_tip=tip,
        calendar_events=[{"start_label": "10:00", "summary": "Architektur-Review"}],
        reminders=[{"context": "desk", "text": "Rechnung prüfen"}],
        todo_items=["Batterien kaufen"],
        queued_messages=[{"title": "Waschmaschine", "message": "Fertig"}],
        news_grouped=[("Technik", [news_item])],
        link_format="markdown",
    )

    assert "Guten Morgen Kai" in chat_text
    assert "• 10:00: Architektur-Review" in chat_text
    assert "• Rechnung prüfen" in chat_text
    assert "• Batterien kaufen" in chat_text
    assert "Während der Ruhezeit gesammelt (1)" in chat_text
    assert "[Neue KI-Chips vorgestellt](https://www.heise.de/news/chips.html)" in chat_text

    assert "https://" not in tts_text
    assert "Guten Morgen Kai!" in tts_text
    assert "Architektur-Review" in tts_text
    assert "Rechnung prüfen" in tts_text
    assert "Neue KI-Chips vorgestellt" in tts_text


def test_parse_assistant_chat_commands():
    assert parse_assistant_chat_command("Erinnere mich am Schreibtisch an die Rechnung prüfen.") == {
        "type": "add_reminder",
        "context": "desk",
        "text": "die Rechnung prüfen",
    }
    assert parse_assistant_chat_command("Erinnere mich zu Hause an die Überweisung") == {
        "type": "add_reminder",
        "context": "home",
        "text": "die Überweisung",
    }
    assert parse_assistant_chat_command("Erinnere mich beim Gehen an den Müll!") == {
        "type": "add_reminder",
        "context": "leaving",
        "text": "den Müll",
    }
    assert parse_assistant_chat_command("Merke: Batterien kaufen") == {
        "type": "add_reminder",
        "context": "home",
        "text": "Batterien kaufen",
    }
    assert parse_assistant_chat_command("erledigt") == {"type": "acknowledge", "raw": "erledigt"}
    assert parse_assistant_chat_command("Was steht heute an?") == {"type": "briefing"}
    assert parse_assistant_chat_command("Hausstatus") == {"type": "house_status"}
    assert parse_assistant_chat_command("Was habe ich verpasst?") == {"type": "flush_queue"}
    assert parse_assistant_chat_command("Meine Erinnerungen") == {"type": "list_reminders"}
    assert parse_assistant_chat_command("Schick mir Technik und Welt News") == {
        "type": "news",
        "categories": ["technik", "welt"],
    }
    # Normal smart-home command must fall through to HA Assist (None)
    assert parse_assistant_chat_command("Schalte das Licht im Wohnzimmer ein") is None

    formatted = format_reminders_list([{"context": "desk", "text": "Anruf bei Max"}])
    assert "[Am Schreibtisch] Anruf bei Max" in formatted


def test_personal_assistant_blueprints_valid_yaml():
    blueprints_dir = REPO_ROOT / "blueprints" / "automation" / "adlos"
    expected = {
        "desk_start_briefing.yaml": "adlos.send_briefing",
        "context_reminders.yaml": "adlos.deliver_reminders",
        "departure_door_check.yaml": "adlos.send_smart",
        "evening_trash_check.yaml": "adlos_task_acknowledged",
    }

    class _HABlueprintLoader(yaml.SafeLoader):
        pass

    _HABlueprintLoader.add_constructor("!input", lambda loader, node: f"!input:{loader.construct_scalar(node)}")

    for bp_name, expected_token in expected.items():
        bp_path = blueprints_dir / bp_name
        assert bp_path.exists(), f"Missing blueprint: {bp_name}"
        raw = bp_path.read_text(encoding="utf-8")
        parsed = yaml.load(raw, Loader=_HABlueprintLoader)
        assert isinstance(parsed, dict)
        assert parsed["blueprint"]["domain"] == "automation"
        assert expected_token in raw
        assert "github.com/gatzo23/adloshacs" in parsed["blueprint"]["source_url"]


def test_desk_briefing_blueprint_supports_multiple_calendars():
    bp_path = REPO_ROOT / "blueprints" / "automation" / "adlos" / "desk_start_briefing.yaml"
    raw = bp_path.read_text(encoding="utf-8")

    class _HABlueprintLoader(yaml.SafeLoader):
        pass

    _HABlueprintLoader.add_constructor("!input", lambda loader, node: f"!input:{loader.construct_scalar(node)}")
    parsed = yaml.load(raw, Loader=_HABlueprintLoader)
    cal_input = parsed["blueprint"]["input"]["calendar_entity"]
    assert cal_input["selector"]["entity"]["domain"] == "calendar"
    assert cal_input["selector"]["entity"]["multiple"] is True
    assert cal_input["default"] == []


def test_context_clarification_dialogs():
    # Ambiguous "welche neuigkeiten gibt es" triggers clarification
    assert parse_assistant_chat_command("welche neuigkeiten gibt es") == {"type": "clarify_whats_new"}
    assert parse_assistant_chat_command("Was gibt es Neues?") == {"type": "clarify_whats_new"}

    # Specific variants route immediately without needing a question back
    assert parse_assistant_chat_command("Was gibt es Neues im Haus?") == {"type": "house_status"}
    assert parse_assistant_chat_command("Welche Technik Neuigkeiten gibt es?") == {
        "type": "news",
        "categories": ["technik"],
    }

    # Follow-up answers resolve the pending clarification
    pending_news = {"kind": "whats_new"}
    assert parse_clarification_reply(pending_news, "Nachrichten") == {"type": "news", "categories": []}
    assert parse_clarification_reply(pending_news, "Technik") == {"type": "news", "categories": ["technik"]}
    assert parse_clarification_reply(pending_news, "im Haus") == {"type": "house_status"}
    assert parse_clarification_reply(pending_news, "Beides") == {"type": "briefing"}
    assert parse_clarification_reply(pending_news, "egal") == {"type": "cancel"}

    # Generic reminder without context asks back, then resolves on reply
    assert parse_assistant_chat_command("Erinnere mich an die Steuer") == {
        "type": "clarify_reminder_context",
        "text": "die Steuer",
    }
    pending_rem = {"kind": "reminder_context", "text": "die Steuer"}
    assert parse_clarification_reply(pending_rem, "am Schreibtisch") == {
        "type": "add_reminder",
        "context": "desk",
        "text": "die Steuer",
    }
    assert parse_clarification_reply(pending_rem, "zu Hause") == {
        "type": "add_reminder",
        "context": "home",
        "text": "die Steuer",
    }
