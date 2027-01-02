"""Personal Assistant core logic for Adlos (context routing, quiet queue, reminders, briefings, chat commands)."""

from __future__ import annotations

from datetime import datetime, time as dt_time
import logging
import re
from typing import Any

from .const import NEWS_CATEGORIES, REMINDER_CONTEXTS
from .news import NewsItem, format_news_message, format_news_tts_summary

_LOGGER = logging.getLogger(__name__)

MAX_QUEUE_ITEMS = 50
MAX_REMINDERS = 100


def _parse_hhmm(value: str | None) -> dt_time | None:
    """Parses 'HH:MM' or 'HH:MM:SS' into datetime.time."""
    if not value:
        return None
    cleaned = str(value).strip()
    parts = cleaned.split(":")
    if len(parts) < 2:
        return None
    try:
        hour = int(parts[0])
        minute = int(parts[1])
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return dt_time(hour=hour, minute=minute)
    except ValueError:
        return None
    return None


def is_in_quiet_hours(
    now_dt: datetime,
    quiet_start: str | None,
    quiet_end: str | None,
) -> bool:
    """Returns True if now_dt falls within [quiet_start, quiet_end) (handles overnight windows)."""
    start_t = _parse_hhmm(quiet_start)
    end_t = _parse_hhmm(quiet_end)
    if start_t is None or end_t is None or start_t == end_t:
        return False

    cur = now_dt.time().replace(second=0, microsecond=0)
    if start_t < end_t:
        return start_t <= cur < end_t
    # Overnight window (e.g. 22:30 -> 07:00)
    return cur >= start_t or cur < end_t


def evaluate_delivery_mode(
    *,
    priority: str = "normal",
    is_home: bool = True,
    at_desk: bool = False,
    quiet_hours: bool = False,
    allow_tts: bool = True,
) -> dict[str, Any]:
    """Decides how a notification should be delivered based on context and priority.

    Returns dict with keys:
      - action: 'send' | 'queue'
      - read_aloud: bool
      - autoplay: bool
      - urgent: bool
    """
    prio = (priority or "normal").strip().lower()
    if prio == "urgent":
        return {
            "action": "send",
            "read_aloud": True,
            "autoplay": True,
            "urgent": True,
        }

    if quiet_hours and prio in ("low", "normal"):
        return {
            "action": "queue",
            "read_aloud": False,
            "autoplay": False,
            "urgent": False,
        }

    if prio == "high":
        should_speak = allow_tts and (is_home or at_desk) and not quiet_hours
        return {
            "action": "send",
            "read_aloud": should_speak,
            "autoplay": should_speak,
            "urgent": False,
        }

    # normal / low outside quiet hours
    # Away from home -> silent text only; at home / desk -> speak if allowed
    should_speak = allow_tts and (at_desk or (is_home and prio != "low"))
    return {
        "action": "send",
        "read_aloud": should_speak,
        "autoplay": should_speak,
        "urgent": False,
    }


def weather_clothing_tip(state: str | None, temperature: float | None) -> str:
    """Returns a short, practical German clothing/umbrella tip based on weather."""
    s = (state or "").strip().lower()
    tips: list[str] = []

    if any(w in s for w in ("rain", "pouring", "lightning", "hail", "snowy-rainy")):
        tips.append("Regenschirm oder Regenjacke einpacken")
    elif "snow" in s:
        tips.append("Winterfeste Schuhe und warme Jacke anziehen")
    elif "wind" in s:
        tips.append("Winddichte Jacke empfohlen")

    if temperature is not None:
        if temperature <= 3:
            tips.append("es ist frostig kalt – dicke Winterjacke")
        elif temperature <= 11:
            tips.append("frisch draußen – Jacke mitnehmen")
        elif temperature >= 26:
            tips.append("sehr warm – leicht anziehen und genug trinken")

    if not tips:
        return "Angenehmes Wetter ohne besondere Hinweise."
    joined = ", ".join(tips)
    return joined[0].upper() + joined[1:] + "."


def format_briefing_outputs(
    *,
    user_name: str | None = None,
    weather_summary: str | None = None,
    weather_tip: str | None = None,
    calendar_events: list[dict[str, str]] | None = None,
    reminders: list[dict[str, Any]] | None = None,
    todo_items: list[str] | None = None,
    queued_messages: list[dict[str, Any]] | None = None,
    news_grouped: list[tuple[str, list[NewsItem]]] | None = None,
    link_format: str = "markdown",
    title: str | None = None,
) -> tuple[str, str]:
    """Builds both (chat_markdown_text, spoken_tts_text) for a personal briefing."""
    greeting_name = f" {user_name}" if user_name else ""
    header = title.strip() if title and title.strip() else f"☀️ Guten Morgen{greeting_name} – Dein Briefing"

    text_sections: list[str] = [header]
    tts_parts: list[str] = [f"Guten Morgen{greeting_name}! Hier ist dein persönliches Briefing."]

    if weather_summary:
        w_line = f"🌤️ Wetter: {weather_summary}"
        if weather_tip:
            w_line += f"\n💡 Tipp: {weather_tip}"
        text_sections.append(w_line)
        tts_w = f"Wetter: {weather_summary}."
        if weather_tip:
            tts_w += f" {weather_tip}"
        tts_parts.append(tts_w)

    if calendar_events:
        cal_lines = ["📅 Heutige Termine:"]
        tts_cal = []
        for ev in calendar_events:
            start_lbl = ev.get("start_label", "").strip()
            summary = ev.get("summary", "").strip()
            if not summary:
                continue
            if start_lbl:
                cal_lines.append(f"• {start_lbl}: {summary}")
                tts_cal.append(f"um {start_lbl} {summary}")
            else:
                cal_lines.append(f"• {summary}")
                tts_cal.append(summary)
        if len(cal_lines) > 1:
            text_sections.append("\n".join(cal_lines))
            tts_parts.append(f"Deine Termine heute: {', '.join(tts_cal)}.")
    elif calendar_events is not None:
        text_sections.append("📅 Heutige Termine: Keine Termine eingetragen ✅")
        tts_parts.append("Heute stehen keine Termine im Kalender.")

    combined_tasks: list[str] = []
    if reminders:
        for r in reminders:
            txt = str(r.get("text") or "").strip()
            if txt:
                combined_tasks.append(txt)
    if todo_items:
        for t in todo_items:
            txt = str(t).strip()
            if txt and txt not in combined_tasks:
                combined_tasks.append(txt)

    if combined_tasks:
        task_lines = ["✅ Offene Erinnerungen & Aufgaben:"]
        for t in combined_tasks[:10]:
            task_lines.append(f"• {t}")
        text_sections.append("\n".join(task_lines))
        tts_parts.append(f"Offene Aufgaben: {'. '.join(combined_tasks[:5])}.")

    if queued_messages:
        q_lines = [f"🌙 Während der Ruhezeit gesammelt ({len(queued_messages)}):"]
        for q in queued_messages[:8]:
            q_title = str(q.get("title") or "").strip()
            q_msg = str(q.get("message") or "").strip()
            line = f"{q_title}: {q_msg}" if q_title else q_msg
            if line:
                q_lines.append(f"• {line}")
        if len(q_lines) > 1:
            text_sections.append("\n".join(q_lines))
            tts_parts.append(
                f"Während der Ruhezeit wurden {len(queued_messages)} Meldungen für dich gesammelt."
            )

    if news_grouped:
        news_text = format_news_message(news_grouped, link_format=link_format)
        if news_text:
            text_sections.append(news_text)
        news_tts = format_news_tts_summary(news_grouped, intro="Und hier deine aktuellen Nachrichten.")
        if news_tts:
            tts_parts.append(news_tts)

    return "\n\n".join(text_sections).strip(), " ".join(tts_parts).strip()


# ---------------------------------------------------------------------------
# Natural-language & shortcut command parser for Adlos chat (text + voice)
# ---------------------------------------------------------------------------

_REMINDER_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(
            r"^(?:bitte\s+)?erinnere\s+mich\s+(?:am\s+)?schreibtisch\s+(?:an\s+)?(.+)$",
            re.IGNORECASE,
        ),
        "desk",
    ),
    (
        re.compile(
            r"^(?:bitte\s+)?erinnere\s+mich\s+(?:zu\s*hause|daheim)\s+(?:an\s+)?(.+)$",
            re.IGNORECASE,
        ),
        "home",
    ),
    (
        re.compile(
            r"^(?:bitte\s+)?erinnere\s+mich\s+(?:beim\s+gehen|beim\s+verlassen|unterwegs)\s+(?:an\s+)?(.+)$",
            re.IGNORECASE,
        ),
        "leaving",
    ),
    (
        re.compile(
            r"^(?:bitte\s+)?erinnere\s+mich\s+(?:heute\s+)?(?:am\s+)?abend\s+(?:an\s+)?(.+)$",
            re.IGNORECASE,
        ),
        "evening",
    ),
    (
        re.compile(
            r"^(?:merke|notiere|erinnerung)\s*[:\-]?\s+(.+)$",
            re.IGNORECASE,
        ),
        "home",
    ),
]

_ACK_WORDS = {
    "erledigt",
    "abgehakt",
    "fertig",
    "gemacht",
    "ok erledigt",
    "ist erledigt",
    "hab ich gemacht",
    "habe ich gemacht",
    "done",
}

_CATEGORY_SYNONYMS: dict[str, str] = {
    "top": "eilmeldungen",
    "eilmeldungen": "eilmeldungen",
    "eilmeldung": "eilmeldungen",
    "deutschland": "deutschland",
    "inland": "deutschland",
    "welt": "welt",
    "ausland": "welt",
    "technik": "technik",
    "tech": "technik",
    "it": "technik",
    "computer": "technik",
    "wirtschaft": "wirtschaft",
    "finanzen": "wirtschaft",
    "wissenschaft": "wissenschaft",
    "wissen": "wissenschaft",
    "sport": "sport",
    "kultur": "kultur",
}


_GENERIC_REMINDER_RE = re.compile(
    r"^(?:bitte\s+)?erinnere\s+mich\s+(?:an\s+)?(.+)$",
    re.IGNORECASE,
)

_WHATS_NEW_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\bneuigkeiten\b", re.IGNORECASE),
    re.compile(r"gibt\s*(?:es|'s|s)\s+(?:etwas\s+|was\s+)?neues\b", re.IGNORECASE),
    re.compile(r"was\s+gibt\s*(?:es|'s|s)\s+(?:heute\s+)?neues\b", re.IGNORECASE),
    re.compile(r"was\s+ist\s+(?:heute\s+)?neu\b", re.IGNORECASE),
]

_CANCEL_WORDS = {"abbrechen", "egal", "nichts", "stopp", "stop", "vergiss es", "cancel"}


def _extract_categories_from_text(lower_text: str) -> list[str]:
    tokens = re.findall(r"[a-zäöüß]+", lower_text)
    cats: list[str] = []
    for tok in tokens:
        mapped = _CATEGORY_SYNONYMS.get(tok)
        if mapped and mapped in NEWS_CATEGORIES and mapped not in cats:
            cats.append(mapped)
    return cats


def parse_clarification_reply(pending: dict[str, Any], raw_text: str) -> dict[str, Any] | None:
    """Resolves a short follow-up answer to a pending assistant clarification question."""
    if not pending or not raw_text:
        return None
    cleaned = re.sub(r"[.!?]+$", "", raw_text.strip()).strip()
    lower = cleaned.lower()
    if not lower:
        return None

    if lower in _CANCEL_WORDS:
        return {"type": "cancel"}

    kind = pending.get("kind")

    if kind == "whats_new":
        if any(w in lower for w in ("beides", "alles", "briefing", "komplett", "sowohl")):
            return {"type": "briefing"}
        if any(w in lower for w in ("verpasst", "warteschlange", "queue")):
            return {"type": "flush_queue"}
        if any(w in lower for w in ("im haus", "haus", "hausstatus", "zuhause", "zu hause", "daheim")):
            return {"type": "house_status"}
        cats = _extract_categories_from_text(lower)
        if cats or any(w in lower for w in ("nachricht", "news", "schlagzeil", "presse", "welt", "rss")):
            return {"type": "news", "categories": cats}
        return None

    if kind == "reminder_context":
        rem_text = str(pending.get("text") or "").strip()
        if not rem_text:
            return None
        if any(w in lower for w in ("schreibtisch", "büro", "buero", "arbeit", "desk")):
            return {"type": "add_reminder", "context": "desk", "text": rem_text}
        if any(w in lower for w in ("zu hause", "zuhause", "daheim", "home", "ankunft")):
            return {"type": "add_reminder", "context": "home", "text": rem_text}
        if any(w in lower for w in ("gehen", "verlassen", "unterwegs", "abfahrt", "tür", "tuer")):
            return {"type": "add_reminder", "context": "leaving", "text": rem_text}
        if any(w in lower for w in ("abend", "abends", "später", "spaeter")):
            return {"type": "add_reminder", "context": "evening", "text": rem_text}
        return None

    return None


def parse_assistant_chat_command(raw_text: str) -> dict[str, Any] | None:
    """Parses built-in personal assistant commands from chat text or transcribed voice.

    Returns a command dict (with 'type' and arguments) or None if the message should
    be passed through to regular Home Assistant Assist.
    """
    if not raw_text:
        return None

    text = raw_text.strip()
    if not text:
        return None

    # Strip trailing punctuation for matching
    cleaned_no_punct = re.sub(r"[.!?]+$", "", text).strip()
    lower = cleaned_no_punct.lower()

    # 1. Task acknowledgement ("erledigt", "abgehakt", "fertig")
    if lower in _ACK_WORDS:
        return {"type": "acknowledge", "raw": text}

    # 2. Context reminders ("Erinnere mich am Schreibtisch an ...")
    for pattern, ctx in _REMINDER_PATTERNS:
        m = pattern.match(cleaned_no_punct)
        if m:
            reminder_text = m.group(1).strip(" :-")
            if reminder_text:
                return {
                    "type": "add_reminder",
                    "context": ctx,
                    "text": reminder_text,
                }

    # 2b. Generic reminder without context ("Erinnere mich an die Rechnung") -> ask where/when!
    m_gen = _GENERIC_REMINDER_RE.match(cleaned_no_punct)
    if m_gen:
        rem_text = m_gen.group(1).strip(" :-")
        if rem_text:
            return {
                "type": "clarify_reminder_context",
                "text": rem_text,
            }

    # 3. List open reminders ("erinnerungen", "was sind meine erinnerungen")
    if lower in (
        "erinnerungen",
        "meine erinnerungen",
        "offene erinnerungen",
        "was sind meine erinnerungen",
        "welche erinnerungen habe ich",
        "!erinnerungen",
    ):
        return {"type": "list_reminders"}

    # 4. Flush quiet-hours queue ("verpasst", "warteschlange", "was habe ich verpasst")
    if lower in (
        "verpasst",
        "warteschlange",
        "queue",
        "was habe ich verpasst",
        "gesammelte nachrichten",
        "!queue",
    ):
        return {"type": "flush_queue"}

    # 5. Personal briefing ("briefing", "was steht heute an", "tagesbriefing")
    if lower in (
        "briefing",
        "tagesbriefing",
        "morgenbriefing",
        "mein briefing",
        "was steht heute an",
        "was steht an",
        "!briefing",
    ):
        return {"type": "briefing"}

    # 6. House status ("status", "haus status", "wie ist der hausstatus")
    if lower in (
        "status",
        "haus status",
        "hausstatus",
        "wie ist der status",
        "wie ist der hausstatus",
        "alles ok",
        "!status",
    ):
        return {"type": "house_status"}

    # 7. News on demand ("news", "news technik", "schick mir technik nachrichten")
    if (
        lower in ("news", "nachrichten", "!news", "aktuelle nachrichten", "gib mir nachrichten", "schick mir nachrichten")
        or (
            lower.startswith(("news ", "nachrichten ", "!news ", "schick mir ", "gib mir ", "zeig mir "))
            and any(w in lower for w in ("news", "nachrichten"))
        )
    ):
        return {"type": "news", "categories": _extract_categories_from_text(lower)}

    # 8. Ambiguous "What's new / Welche Neuigkeiten gibt es?" -> route directly if specific, else ask back!
    if any(p.search(lower) for p in _WHATS_NEW_PATTERNS):
        if any(w in lower for w in ("im haus", "zuhause", "zu hause", "daheim", "hausstatus")):
            return {"type": "house_status"}
        cats = _extract_categories_from_text(lower)
        if cats:
            return {"type": "news", "categories": cats}
        return {"type": "clarify_whats_new"}

    return None


def format_reminders_list(reminders: list[dict[str, Any]], context: str | None = None) -> str:
    """Formats stored reminders as a readable chat list."""
    if not reminders:
        if context and context in REMINDER_CONTEXTS:
            return f"📌 Keine offenen Erinnerungen für „{REMINDER_CONTEXTS[context]}“."
        return "📌 Du hast aktuell keine offenen Erinnerungen."

    lines = ["📌 Offene Erinnerungen:"]
    for item in reminders:
        ctx_key = str(item.get("context") or "home")
        ctx_label = REMINDER_CONTEXTS.get(ctx_key, ctx_key)
        txt = str(item.get("text") or "").strip()
        if txt:
            lines.append(f"• [{ctx_label}] {txt}")
    return "\n".join(lines)
