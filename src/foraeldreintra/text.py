"""Text and date helpers shared by the parsers."""

from __future__ import annotations

import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, Tag
from bs4.element import NavigableString

TZ = ZoneInfo("Europe/Copenhagen")

_BLOCK_TAGS = {
    "p",
    "div",
    "br",
    "li",
    "ul",
    "ol",
    "tr",
    "table",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "blockquote",
    "section",
    "article",
    "pre",
    "hr",
    "tbody",
    "thead",
}

MONTHS: dict[str, int] = {
    "jan": 1,
    "januar": 1,
    "feb": 2,
    "februar": 2,
    "mar": 3,
    "marts": 3,
    "apr": 4,
    "april": 4,
    "maj": 5,
    "jun": 6,
    "juni": 6,
    "jul": 7,
    "juli": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "okt": 10,
    "oktober": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}

_FULL_MONTHS = {
    "januar",
    "februar",
    "marts",
    "april",
    "maj",
    "juni",
    "juli",
    "august",
    "september",
    "oktober",
    "november",
    "december",
}

WEEKDAYS: dict[str, int] = {
    "mandag": 0,
    "tirsdag": 1,
    "onsdag": 2,
    "torsdag": 3,
    "fredag": 4,
    "lørdag": 5,
    "søndag": 6,
}
WEEKDAY_ABBR: dict[str, int] = {"ma": 0, "ti": 1, "on": 2, "to": 3, "fr": 4, "lø": 5, "sø": 6}


def clean(text: str | None) -> str:
    """Collapse whitespace (including NBSP) on one line."""
    return re.sub(r"[\s ​]+", " ", text or "").strip()


def html_to_text(fragment: str | Tag | None) -> str:
    """Convert an HTML fragment to text, keeping block-level line breaks only.

    Inline elements (``<strong>``, ``<span>`` …) stay on the same line, so
    ``<p>på <b>tirsdag</b>.</p>`` becomes ``på tirsdag.``.
    """
    if fragment is None:
        return ""
    soup = fragment if isinstance(fragment, Tag) else BeautifulSoup(fragment, "html.parser")
    parts: list[str] = []

    def walk(node: Tag) -> None:
        for child in node.children:
            if isinstance(child, NavigableString):
                if child.__class__.__name__ in ("Comment", "Doctype", "Declaration"):
                    continue
                parts.append(str(child))
            elif isinstance(child, Tag):
                if child.name in ("script", "style"):
                    continue
                block = child.name in _BLOCK_TAGS
                if block:
                    parts.append("\n")
                walk(child)
                if block:
                    parts.append("\n")

    walk(soup)
    lines = [clean(line) for line in "".join(parts).split("\n")]
    return "\n".join(line for line in lines if line)


def flat_text(node: Tag | None) -> str:
    """Flatten a node the way ``get_text(" ", strip=True)`` does (legacy ids)."""
    if node is None:
        return ""
    return (node.get_text(" ", strip=True) or "").replace("\xa0", " ").strip()


def parse_danish_date(text: str | None, *, default_year: int | None = None) -> date | None:
    """Parse ``Onsdag, 16. dec. 2026``, ``16. dec. 2026``, ``16. december`` …"""
    if not text:
        return None
    value = clean(text).lower()
    if "," in value:
        value = value.split(",", 1)[1].strip()
    m = re.match(r"^(\d{1,2})\.?\s*([a-zæøå]+)\.?\s*(\d{4})?", value)
    if not m:
        m2 = re.match(r"^(\d{4})-(\d{2})-(\d{2})", value)
        if m2:
            return date(int(m2.group(1)), int(m2.group(2)), int(m2.group(3)))
        return None
    month = MONTHS.get(m.group(2))
    year = int(m.group(3)) if m.group(3) else default_year
    if not month or not year:
        return None
    try:
        return date(year, month, int(m.group(1)))
    except ValueError:
        return None


def parse_danish_datetime(text: str | None) -> datetime | None:
    """Parse ``Mandag, 30. nov. 2026 15:48`` into an aware datetime."""
    if not text:
        return None
    day = parse_danish_date(text)
    if day is None:
        return None
    m = re.search(r"(\d{1,2})[:.](\d{2})\s*$", clean(text))
    hour, minute = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=TZ)


def month_from_text(text: str | None) -> int | None:
    """Find the first Danish month name in a text (``månedsplan december 2026`` → 12)."""
    words = re.findall(r"[a-zæøå]+", clean(text).lower())
    # Full names first: "jul" is also the Danish word for Christmas.
    for word in words:
        if word in _FULL_MONTHS:
            return MONTHS[word]
    for word in words:
        if word in MONTHS and word != "jul":
            return MONTHS[word]
    return None


def year_from_text(text: str | None) -> int | None:
    m = re.search(r"\b(20\d{2})\b", text or "")
    return int(m.group(1)) if m else None


def normalize_subject(value: str | None) -> str:
    """``MATEMATIK:`` → ``Matematik`` (same rule as integration <= 2.x)."""
    s = (value or "").strip().replace(":", "")
    if not s:
        return ""
    return s.lower().capitalize()
