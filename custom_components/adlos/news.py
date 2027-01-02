"""RSS/Atom news fetching, parsing, deduplication, and formatting for Adlos."""

from __future__ import annotations

from dataclasses import dataclass
import html
import logging
import re
from typing import Any
import xml.etree.ElementTree as ET

import aiohttp

from .const import DEFAULT_NEWS_CATEGORIES, NEWS_CATEGORIES

_LOGGER = logging.getLogger(__name__)

MAX_SEEN_IDS = 500
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_ATOM_NS = "{http://www.w3.org/2005/Atom}"


@dataclass
class NewsItem:
    """Single parsed RSS/Atom news item."""

    title: str
    link: str
    item_id: str
    category_key: str
    category_label: str
    summary: str = ""


def _clean_text(raw: str | None) -> str:
    """Strips HTML tags, unescapes entities, and normalizes whitespace."""
    if not raw:
        return ""
    unescaped = html.unescape(raw)
    no_tags = _TAG_RE.sub(" ", unescaped)
    return _WS_RE.sub(" ", no_tags).strip()


def _escape_markdown_title(title: str) -> str:
    """Sanitizes brackets in titles so [Title](URL) stays valid."""
    return title.replace("[", "(").replace("]", ")")


def parse_feed_xml(
    xml_text: str,
    category_key: str = "custom",
    category_label: str = "News",
) -> list[NewsItem]:
    """Parses RSS 2.0 or Atom XML into a list of NewsItem objects."""
    if not xml_text or not xml_text.strip():
        return []

    try:
        root = ET.fromstring(xml_text.strip())
    except ET.ParseError as err:
        _LOGGER.warning("ADLOS News: Failed to parse XML for %s: %s", category_label, err)
        return []

    items: list[NewsItem] = []

    # RSS 2.0 (<rss><channel><item>) or RDF (<rdf:RDF><item>)
    rss_items = root.findall(".//item")
    if rss_items:
        for elem in rss_items:
            title = _clean_text(elem.findtext("title"))
            link = (elem.findtext("link") or "").strip()
            guid = (elem.findtext("guid") or "").strip()
            desc = _clean_text(elem.findtext("description"))
            if not title or not link:
                continue
            item_id = guid or link or title
            items.append(
                NewsItem(
                    title=title,
                    link=link,
                    item_id=item_id,
                    category_key=category_key,
                    category_label=category_label,
                    summary=desc,
                )
            )
        return items

    # Atom (<feed><entry>) with or without default Atom namespace
    atom_entries = root.findall(f".//{_ATOM_NS}entry") or root.findall(".//entry")
    for entry in atom_entries:
        title_el = entry.find(f"{_ATOM_NS}title")
        if title_el is None:
            title_el = entry.find("title")
        title = _clean_text(title_el.text if title_el is not None else "")

        link = ""
        link_els = entry.findall(f"{_ATOM_NS}link") or entry.findall("link")
        for l_el in link_els:
            href = (l_el.attrib.get("href") or "").strip()
            rel = (l_el.attrib.get("rel") or "alternate").strip().lower()
            if href and rel == "alternate":
                link = href
                break
            if href and not link:
                link = href

        id_el = entry.find(f"{_ATOM_NS}id")
        if id_el is None:
            id_el = entry.find("id")
        entry_id = (id_el.text or "").strip() if id_el is not None and id_el.text else ""

        sum_el = entry.find(f"{_ATOM_NS}summary")
        if sum_el is None:
            sum_el = entry.find("summary")
        summary = _clean_text(sum_el.text if sum_el is not None else "")

        if not title or not link:
            continue

        items.append(
            NewsItem(
                title=title,
                link=link,
                item_id=entry_id or link or title,
                category_key=category_key,
                category_label=category_label,
                summary=summary,
            )
        )

    return items


def normalize_categories(raw_categories: Any) -> list[str]:
    """Normalizes category input (list or comma-separated string) to valid keys."""
    if not raw_categories:
        return []
    if isinstance(raw_categories, str):
        parts = [p.strip().lower() for p in re.split(r"[,;\n]+", raw_categories) if p.strip()]
    elif isinstance(raw_categories, (list, tuple, set)):
        parts = [str(p).strip().lower() for p in raw_categories if str(p).strip()]
    else:
        return []

    valid: list[str] = []
    for key in parts:
        if key in NEWS_CATEGORIES and key not in valid:
            valid.append(key)
    return valid


def normalize_custom_feeds(raw_feeds: Any) -> list[str]:
    """Normalizes custom RSS/Atom feed URLs from list or newline/comma string."""
    if not raw_feeds:
        return []
    if isinstance(raw_feeds, str):
        parts = [p.strip() for p in re.split(r"[\n,;]+", raw_feeds) if p.strip()]
    elif isinstance(raw_feeds, (list, tuple, set)):
        parts = [str(p).strip() for p in raw_feeds if str(p).strip()]
    else:
        return []

    urls: list[str] = []
    for url in parts:
        if url.lower().startswith(("http://", "https://")) and url not in urls:
            urls.append(url)
    return urls


def normalize_keywords(raw_keywords: Any) -> list[str]:
    """Normalizes optional keyword filter list."""
    if not raw_keywords:
        return []
    if isinstance(raw_keywords, str):
        parts = [p.strip().lower() for p in re.split(r"[,;\n]+", raw_keywords) if p.strip()]
    elif isinstance(raw_keywords, (list, tuple, set)):
        parts = [str(p).strip().lower() for p in raw_keywords if str(p).strip()]
    else:
        return []
    return list(dict.fromkeys(parts))


def filter_news_items(
    items: list[NewsItem],
    *,
    seen_ids: set[str] | None = None,
    only_new: bool = False,
    keywords: list[str] | None = None,
    max_items: int = 3,
) -> list[NewsItem]:
    """Filters items by deduplication, optional keywords, and per-category limit."""
    seen = seen_ids or set()
    kw_list = keywords or []
    result: list[NewsItem] = []
    local_seen: set[str] = set()

    for item in items:
        if item.item_id in local_seen:
            continue
        if only_new and item.item_id in seen:
            continue
        if kw_list:
            haystack = f"{item.title} {item.summary}".lower()
            if not any(kw in haystack for kw in kw_list):
                continue
        local_seen.add(item.item_id)
        result.append(item)
        if max_items > 0 and len(result) >= max_items:
            break

    return result


def format_news_message(
    grouped_items: list[tuple[str, list[NewsItem]]],
    *,
    link_format: str = "markdown",
    title: str | None = None,
) -> str:
    """Formats grouped news items into an Adlos chat message."""
    sections: list[str] = []
    if title and title.strip():
        sections.append(title.strip())

    fmt = (link_format or "markdown").strip().lower()

    for category_label, items in grouped_items:
        if not items:
            continue
        lines = [f"🗞️ {category_label}"]
        for item in items:
            if fmt == "plain":
                lines.append(f"• {item.title}\n  {item.link}")
            else:
                safe_title = _escape_markdown_title(item.title)
                lines.append(f"• [{safe_title}]({item.link})")
        sections.append("\n".join(lines))

    return "\n\n".join(sections).strip()


def format_news_tts_summary(
    grouped_items: list[tuple[str, list[NewsItem]]],
    *,
    intro: str = "Hier sind deine aktuellen Nachrichten.",
) -> str:
    """Builds a clean spoken TTS summary of headlines without URLs or emojis."""
    parts: list[str] = []
    if intro and intro.strip():
        parts.append(intro.strip())

    for category_label, items in grouped_items:
        if not items:
            continue
        headlines = ". ".join(item.title.rstrip(".!?") for item in items)
        parts.append(f"{category_label}: {headlines}.")

    return " ".join(parts).strip()


async def async_fetch_feed(
    session: aiohttp.ClientSession,
    url: str,
    category_key: str,
    category_label: str,
    timeout_seconds: int = 12,
) -> list[NewsItem]:
    """Fetches and parses a single RSS/Atom feed URL."""
    headers = {
        "User-Agent": "Adlos-HomeAssistant/3.3 (+https://github.com/gatzo23/adloshacs)",
        "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
    }
    try:
        async with session.get(
            url,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=timeout_seconds),
        ) as resp:
            if resp.status != 200:
                _LOGGER.warning("ADLOS News: HTTP %s fetching %s", resp.status, url)
                return []
            xml_text = await resp.text(errors="replace")
            return parse_feed_xml(xml_text, category_key=category_key, category_label=category_label)
    except Exception as err:
        _LOGGER.warning("ADLOS News: Failed to fetch %s: %s", url, err)
        return []


async def async_collect_news(
    session: aiohttp.ClientSession,
    *,
    categories: list[str] | None = None,
    custom_feeds: list[str] | None = None,
    max_items: int = 3,
    only_new: bool = True,
    seen_ids: set[str] | None = None,
    keywords: list[str] | None = None,
) -> tuple[list[tuple[str, list[NewsItem]]], list[str]]:
    """Fetches all selected feeds and returns (grouped_items, new_item_ids)."""
    selected_categories = normalize_categories(categories)
    selected_custom = normalize_custom_feeds(custom_feeds)

    if not selected_categories and not selected_custom:
        selected_categories = list(DEFAULT_NEWS_CATEGORIES)

    feed_specs: list[tuple[str, str, str]] = []
    for cat_key in selected_categories:
        meta = NEWS_CATEGORIES[cat_key]
        feed_specs.append((cat_key, meta["label"], meta["url"]))

    for idx, custom_url in enumerate(selected_custom, start=1):
        label = "Eigener Feed" if len(selected_custom) == 1 else f"Eigener Feed {idx}"
        feed_specs.append((f"custom_{idx}", label, custom_url))

    grouped: list[tuple[str, list[NewsItem]]] = []
    new_ids: list[str] = []
    running_seen = set(seen_ids or set())

    for cat_key, cat_label, url in feed_specs:
        raw_items = await async_fetch_feed(session, url, cat_key, cat_label)
        filtered = filter_news_items(
            raw_items,
            seen_ids=running_seen,
            only_new=only_new,
            keywords=keywords,
            max_items=max_items,
        )
        if filtered:
            grouped.append((cat_label, filtered))
            for item in filtered:
                running_seen.add(item.item_id)
                new_ids.append(item.item_id)

    return grouped, new_ids


def update_seen_history(existing: list[str], new_ids: list[str], limit: int = MAX_SEEN_IDS) -> list[str]:
    """Appends new IDs while keeping order and bounding total stored IDs."""
    combined = list(existing)
    seen = set(combined)
    for item_id in new_ids:
        if item_id not in seen:
            combined.append(item_id)
            seen.add(item_id)
    if len(combined) > limit:
        combined = combined[-limit:]
    return combined
