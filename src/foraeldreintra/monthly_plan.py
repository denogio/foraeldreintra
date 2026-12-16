"""Parse monthly-plan PDFs (månedsplaner) from SFO, clubs and cafés.

These plans are usually made in Word: a title, then one table row per day
with a weekday abbreviation (``Ma``/``Ti``/…), a day number (``7.``) and the
day's activities. Some have a narrow column with birthdays, a week-number
column at the far right or a free-text side column ("Vigtigt info"). Other
pages (letters to parents) are returned as plain text.

The parser works on word coordinates (via ``pdfminer.six``), so it does not
depend on the exact template:

* a *day anchor* is a line that starts with a weekday abbreviation followed by
  a day number;
* every other line belongs to the nearest anchor above it;
* the activity column starts at the most common left edge of the text after
  the day number; text between the day number and that edge is ``extra``;
* a side column is a right-hand column (x > 45% of the page width) whose left
  edge repeats on several lines after a wide gap; it goes to ``side_text``.
"""

from __future__ import annotations

import io
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date

from .exceptions import LayoutError, PdfSupportMissingError
from .models import MonthlyPlan, MonthlyPlanDay
from .text import WEEKDAY_ABBR, clean, month_from_text, year_from_text

_WEEKDAY_WORDS = {
    **WEEKDAY_ABBR,
    "man": 0,
    "tir": 1,
    "ons": 2,
    "tor": 3,
    "fre": 4,
    "lør": 5,
    "søn": 6,
    "mandag": 0,
    "tirsdag": 1,
    "onsdag": 2,
    "torsdag": 3,
    "fredag": 4,
    "lørdag": 5,
    "søndag": 6,
}
_DAY_NUMBER = re.compile(r"^(\d{1,2})\.?$")
_WEEK_NUMBER = re.compile(r"^\d{1,2}$")


@dataclass(slots=True)
class _Word:
    text: str
    x0: float
    x1: float
    top: float
    bottom: float


@dataclass(slots=True)
class _Line:
    top: float
    words: list[_Word]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)


def _chars(layout: object) -> list[tuple[str, float, float, float, float, float]]:
    from pdfminer.layout import LTChar, LTContainer

    result: list[tuple[str, float, float, float, float, float]] = []
    stack: list[object] = [layout]
    while stack:
        item = stack.pop()
        if isinstance(item, LTChar):
            result.append((item.get_text(), item.x0, item.x1, item.y0, item.y1, item.size))
        elif isinstance(item, LTContainer):
            stack.extend(item)
    return result


def _page_words(layout: object, height: float) -> list[_Word]:
    """Group characters into words (same baseline, small gaps)."""
    chars = sorted(
        ((t, x0, x1, height - y1, height - y0, size) for t, x0, x1, y0, y1, size in _chars(layout)),
        key=lambda c: (round(c[3]), c[1]),
    )
    rows: list[list[tuple[str, float, float, float, float, float]]] = []
    for char in chars:
        for row in rows[-3:]:
            ref = row[0]
            if abs(ref[3] - char[3]) <= max(2.0, ref[5] * 0.25):
                row.append(char)
                break
        else:
            rows.append([char])

    words: list[_Word] = []
    for row in rows:
        row.sort(key=lambda c: c[1])
        current: list[tuple[str, float, float, float, float, float]] = []
        for char in row:
            if char[0].isspace():
                if current:
                    words.append(_make_word(current))
                    current = []
                continue
            if current and char[1] - current[-1][2] > max(1.5, char[5] * 0.2):
                words.append(_make_word(current))
                current = []
            current.append(char)
        if current:
            words.append(_make_word(current))
    return words


def _make_word(chars: list[tuple[str, float, float, float, float, float]]) -> _Word:
    return _Word(
        text="".join(c[0] for c in chars),
        x0=chars[0][1],
        x1=chars[-1][2],
        top=min(c[3] for c in chars),
        bottom=max(c[4] for c in chars),
    )


def _lines(words: list[_Word]) -> list[_Line]:
    words = sorted(words, key=lambda w: (w.top, w.x0))
    lines: list[_Line] = []
    for word in words:
        if lines and abs(lines[-1].top - word.top) <= 2.5:
            lines[-1].words.append(word)
        else:
            lines.append(_Line(top=word.top, words=[word]))
    for line in lines:
        line.words.sort(key=lambda w: w.x0)
    return lines


def _anchor(line: _Line) -> tuple[str, int, _Word] | None:
    if len(line.words) < 2:
        return None
    first, second = line.words[0], line.words[1]
    abbr = first.text.strip(".:").lower()
    m = _DAY_NUMBER.match(second.text)
    if abbr in _WEEKDAY_WORDS and m and second.x0 - first.x1 < 60:
        return first.text.strip(".:"), int(m.group(1)), second
    return None


def _side_column_x(lines: list[_Line], page_width: float) -> float | None:
    starts: Counter[int] = Counter()
    for line in lines:
        for prev, word in zip([None, *line.words], line.words, strict=False):
            if word.x0 < page_width * 0.45 or _WEEK_NUMBER.match(word.text):
                continue
            if prev is None or word.x0 - prev.x1 > 25:
                starts[round(word.x0 / 3)] += 1
    if not starts:
        return None
    bucket, count = starts.most_common(1)[0]
    return bucket * 3 - 2 if count >= 4 else None


def _week_column(lines: list[_Line]) -> float | None:
    """Left edge of a week-number column: lone 1–2 digit words after a wide gap."""
    starts: Counter[int] = Counter()
    for line in lines:
        for prev, word in zip(line.words, line.words[1:], strict=False):
            if _WEEK_NUMBER.match(word.text) and word.x0 - prev.x1 > 30 and int(word.text) <= 53:
                starts[round(word.x0 / 4)] += 1
    if not starts:
        return None
    bucket, count = starts.most_common(1)[0]
    return bucket * 4 if count >= 3 else None


def _activities(text: str) -> list[str]:
    parts = [clean(p) for p in re.split(r",\s+(?![^()]*\))", text)]
    return [p for p in parts if p]


def parse_monthly_plan_pdf(
    data: bytes,
    *,
    year: int | None = None,
    month: int | None = None,
    title_hint: str = "",
) -> MonthlyPlan:
    """Parse a monthly-plan PDF. ``year``/``month`` are used when the PDF does not say."""
    try:
        from pdfminer.high_level import extract_pages
        from pdfminer.pdfparser import PDFSyntaxError
    except ImportError as err:  # pragma: no cover - depends on the environment
        raise PdfSupportMissingError(
            "Install the pdf extra: pip install 'foraeldreintra[pdf]'"
        ) from err

    try:
        pages = list(extract_pages(io.BytesIO(data)))
    except (PDFSyntaxError, ValueError, TypeError) as err:
        raise LayoutError(f"Not a readable PDF: {err}") from err

    title = ""
    days: list[MonthlyPlanDay] = []
    side: list[str] = []
    other: list[str] = []

    for page in pages:
        width, height = page.width, page.height
        lines = _lines(_page_words(page, height))
        anchors = [(i, a) for i, line in enumerate(lines) if (a := _anchor(line))]
        if len(anchors) < (1 if days else 5):
            text = "\n".join(line.text for line in lines).strip()
            if text:
                other.append(text)
            continue

        side_x = _side_column_x(lines, width)
        week_x = _week_column(lines)

        first_anchor_top = lines[anchors[0][0]].top
        head = [
            " ".join(w.text for w in line.words if side_x is None or w.x0 < side_x - 2)
            for line in lines
            if line.top < first_anchor_top - 2
        ]
        if not title:
            title = clean(" ".join(h for h in head if h))

        date_right = max(a[2].x1 for _, a in anchors)
        lefts: Counter[int] = Counter()
        for line in lines:
            body = [
                w
                for w in line.words
                if w.x0 > date_right + 2 and (side_x is None or w.x0 < side_x - 2)
            ]
            if body:
                lefts[round(body[0].x0 / 4)] += 1
        activity_x = (lefts.most_common(1)[0][0] * 4 - 3) if lefts else date_right + 4

        buckets: dict[int, dict[str, list[str]]] = {}
        anchor_tops = [(lines[i].top, a) for i, a in anchors]
        for line in lines:
            if line.top < first_anchor_top - 2:
                continue
            side_words = [w for w in line.words if side_x is not None and w.x0 >= side_x - 2]
            if side_words:
                side.append(" ".join(w.text for w in side_words))
            owner = None
            for top, a in anchor_tops:
                if top <= line.top + 3:
                    owner = a
                else:
                    break
            if owner is None:
                continue
            day_no = owner[1]
            bucket = buckets.setdefault(day_no, {"weekday": [owner[0]], "extra": [], "main": []})
            extra_words: list[str] = []
            main_words: list[str] = []
            skip = 2 if _anchor(line) else 0
            for word in line.words[skip:]:
                if side_x is not None and word.x0 >= side_x - 2:
                    continue
                if (
                    week_x is not None
                    and abs(word.x0 - week_x) <= 6
                    and _WEEK_NUMBER.match(word.text)
                ):
                    continue
                (extra_words if word.x0 < activity_x - 1 else main_words).append(word.text)
            if extra_words:
                bucket["extra"].append(" ".join(extra_words))
            if main_words:
                bucket["main"].append(" ".join(main_words))

        hint_text = " ".join([title, title_hint])
        plan_month = month_from_text(title) or month or month_from_text(title_hint)
        plan_year = year_from_text(title) or year or year_from_text(hint_text)
        if not plan_month or not plan_year:
            raise LayoutError("Could not tell which month the plan covers")
        for day_no, bucket in sorted(buckets.items()):
            try:
                day = date(plan_year, plan_month, day_no)
            except ValueError:
                continue
            text = clean(" ".join(bucket["main"]))
            days.append(
                MonthlyPlanDay(
                    date=day,
                    weekday=bucket["weekday"][0],
                    text=text,
                    activities=_activities(text),
                    extra=[clean(e).rstrip(",") for e in bucket["extra"] if clean(e)],
                )
            )

    if not days:
        raise LayoutError("No day calendar found in the PDF")
    first = days[0].date
    return MonthlyPlan(
        title=title or clean(title_hint) or "Månedsplan",
        year=first.year,
        month=first.month,
        days=sorted(days, key=lambda d: d.date),
        side_text=clean(" ".join(side)),
        other_pages=other,
    )
