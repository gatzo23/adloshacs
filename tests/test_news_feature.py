"""Tests for RSS/Atom news fetching, parsing, deduplication, formatting, and blueprint."""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys
import types
from unittest.mock import AsyncMock, MagicMock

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

from custom_components.adlos.news import (  # noqa: E402
    async_collect_news,
    filter_news_items,
    format_news_message,
    format_news_tts_summary,
    normalize_categories,
    normalize_custom_feeds,
    normalize_keywords,
    parse_feed_xml,
    update_seen_history,
)

SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Tagesschau Inland</title>
    <item>
      <title>Neues [Eil] Gesetz beschlossen &amp; gestartet</title>
      <link>https://www.tagesschau.de/inland/artikel-1.html</link>
      <guid>guid-1</guid>
      <description>&lt;p&gt;Details zum neuen Gesetz.&lt;/p&gt;</description>
    </item>
    <item>
      <title>Wetterwarnung im Norden</title>
      <link>https://www.tagesschau.de/inland/artikel-2.html</link>
      <guid>guid-2</guid>
      <description>Starker Wind erwartet.</description>
    </item>
  </channel>
</rss>
"""

SAMPLE_ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>heise online</title>
  <entry>
    <title>Home Assistant 2027.1 veröffentlicht</title>
    <link rel="alternate" href="https://www.heise.de/news/ha-2027-1.html"/>
    <id>urn:uuid:ha-2027-1</id>
    <summary>Viele neue Smart-Home-Funktionen.</summary>
  </entry>
</feed>
"""


def test_parse_rss_and_atom():
    rss_items = parse_feed_xml(SAMPLE_RSS, category_key="deutschland", category_label="Deutschland")
    assert len(rss_items) == 2
    assert rss_items[0].title == "Neues [Eil] Gesetz beschlossen & gestartet"
    assert rss_items[0].link == "https://www.tagesschau.de/inland/artikel-1.html"
    assert rss_items[0].item_id == "guid-1"
    assert rss_items[0].summary == "Details zum neuen Gesetz."

    atom_items = parse_feed_xml(SAMPLE_ATOM, category_key="technik", category_label="Technik")
    assert len(atom_items) == 1
    assert atom_items[0].title == "Home Assistant 2027.1 veröffentlicht"
    assert atom_items[0].link == "https://www.heise.de/news/ha-2027-1.html"
    assert atom_items[0].item_id == "urn:uuid:ha-2027-1"


def test_filter_dedup_and_keywords():
    items = parse_feed_xml(SAMPLE_RSS, category_key="deutschland", category_label="Deutschland")
    # Deduplication skips guid-1
    filtered = filter_news_items(items, seen_ids={"guid-1"}, only_new=True, max_items=5)
    assert [i.item_id for i in filtered] == ["guid-2"]

    # Keyword filter matches only Wetterwarnung
    kw_filtered = filter_news_items(items, only_new=False, keywords=["wind"], max_items=5)
    assert [i.item_id for i in kw_filtered] == ["guid-2"]


def test_format_markdown_plain_and_tts():
    rss_items = parse_feed_xml(SAMPLE_RSS, category_key="deutschland", category_label="Deutschland")[:1]
    atom_items = parse_feed_xml(SAMPLE_ATOM, category_key="technik", category_label="Technik")
    grouped = [("Deutschland", rss_items), ("Technik", atom_items)]

    md = format_news_message(grouped, link_format="markdown", title="🗞️ News")
    assert "🗞️ News" in md
    assert "• [Neues (Eil) Gesetz beschlossen & gestartet](https://www.tagesschau.de/inland/artikel-1.html)" in md
    assert "• [Home Assistant 2027.1 veröffentlicht](https://www.heise.de/news/ha-2027-1.html)" in md

    plain = format_news_message(grouped, link_format="plain")
    assert "• Neues [Eil] Gesetz beschlossen & gestartet\n  https://www.tagesschau.de/inland/artikel-1.html" in plain

    tts = format_news_tts_summary(grouped, intro="Guten Morgen.")
    assert "https://" not in tts
    assert "Guten Morgen." in tts
    assert "Deutschland: Neues [Eil] Gesetz beschlossen & gestartet." in tts
    assert "Technik: Home Assistant 2027.1 veröffentlicht." in tts


def test_normalizers_and_seen_history():
    assert normalize_categories("technik, welt, invalid, technik") == ["technik", "welt"]
    assert normalize_custom_feeds("https://example.com/rss\nftp://bad\nhttps://example.com/rss") == [
        "https://example.com/rss"
    ]
    assert normalize_keywords("KI, Home Assistant, ki") == ["ki", "home assistant"]

    history = update_seen_history(["a", "b", "c"], ["c", "d", "e"], limit=4)
    assert history == ["b", "c", "d", "e"]


def test_async_collect_news_with_mock_session():
    class _FakeResp:
        def __init__(self, body: str, status: int = 200):
            self._body = body
            self.status = status

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def text(self, errors: str = "replace"):
            return self._body

    session = MagicMock()
    session.get = MagicMock(side_effect=lambda url, **kwargs: _FakeResp(SAMPLE_ATOM if "heise" in url else SAMPLE_RSS))

    grouped, new_ids = asyncio.run(
        async_collect_news(
            session,
            categories=["deutschland", "technik"],
            max_items=2,
            only_new=True,
            seen_ids={"guid-1"},
        )
    )
    assert len(grouped) == 2
    assert grouped[0][0] == "Deutschland"
    assert [i.item_id for i in grouped[0][1]] == ["guid-2"]
    assert grouped[1][0] == "Technik"
    assert [i.item_id for i in grouped[1][1]] == ["urn:uuid:ha-2027-1"]
    assert new_ids == ["guid-2", "urn:uuid:ha-2027-1"]


def test_news_blueprint_yaml_valid():
    bp_path = REPO_ROOT / "blueprints" / "automation" / "adlos" / "news_briefing.yaml"
    assert bp_path.exists()

    class _HABlueprintLoader(yaml.SafeLoader):
        pass

    _HABlueprintLoader.add_constructor("!input", lambda loader, node: f"!input:{loader.construct_scalar(node)}")

    raw = bp_path.read_text(encoding="utf-8")
    parsed = yaml.load(raw, Loader=_HABlueprintLoader)
    assert isinstance(parsed, dict)
    assert parsed["blueprint"]["domain"] == "automation"
    assert "adlos.send_news" in raw
    assert "github.com/gatzo23/adloshacs" in parsed["blueprint"]["source_url"]
