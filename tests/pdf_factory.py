"""Generate synthetic monthly-plan PDFs that mimic a Word table layout (invented content)."""

from __future__ import annotations

import io
from datetime import date

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

PAGE_WIDTH, PAGE_HEIGHT = A4
_ROW_HEIGHT = 22.0
_FIRST_ROW_Y = 740.0
_LINE_HEIGHT = 10.0

SFO_ACTIVITIES: dict[int, tuple[str, str | None]] = {
    1: ("Fri leg, Bage julebrød", None),
    3: ("Julehygge med film og popcorn i fællesrummet, medbring hjemmesko", "Ida 0A"),
    7: ("Kreativt værksted", None),
    10: ("Fælles julefrokost", "Emil 2B"),
    15: ("Tur til skoven (tag varmt tøj på)", None),
    24: ("SFO'en holder lukket", None),
}

CAFE_ACTIVITIES: dict[int, str] = {
    1: "Pizzabagning",
    2: "Spil og leg",
    3: "Filmaften",
    4: "Juleklip",
    5: "Fodbold i hallen",
    8: "Pebernødder",
    9: "Hyggeaften",
}

CAFE_SIDE_LINES = [
    "Vigtigt info:",
    "Husk cykel og hjelm",
    "når vi skal på tur.",
    "Madpakke skal altid",
    "medbringes på turdage.",
    "Ring til os inden kl. 8",
    "hvis dit barn er syg.",
    "Vi glæder os til december!",
]


def _days_of_december() -> list[date]:
    return [date(2026, 12, n) for n in range(1, 32)]


def make_sfo_plan_pdf() -> bytes:
    """Page 1: title, one row per day (Ma/Ti/…, ``1.``, birthdays, activities, week numbers)."""
    abbreviations = ["Ma", "Ti", "On", "To", "Fr", "Lø", "Sø"]
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawString(34, 800, "Månedsplan - December")
    pdf.setFont("Helvetica", 12)
    pdf.drawString(34, 782, "Det sker i SFO'en")
    pdf.setFont("Helvetica", 10)
    for index, day in enumerate(_days_of_december()):
        y = _FIRST_ROW_Y - index * _ROW_HEIGHT
        activity, birthday = SFO_ACTIVITIES.get(day.day, ("", None))
        pdf.drawString(34, y, abbreviations[day.weekday()])
        pdf.drawString(62, y, f"{day.day}.")
        if birthday:
            pdf.drawString(80, y, birthday)
        if activity:
            first, second = _wrap(activity, 45)
            pdf.drawString(133, y, first)
            if second:
                pdf.drawString(133, y - _LINE_HEIGHT, second)
        if day.weekday() == 0:
            pdf.drawString(546, y, str(day.isocalendar().week))
    pdf.showPage()
    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawString(34, 780, "Forældrebrev fra SFO'en")
    pdf.setFont("Helvetica", 10)
    letter = [
        "Kære forældre,",
        "I december holder vi juleafslutning i SFO'en.",
        "Husk at sende skiftetøj med til alle børn.",
        "Venlig hilsen personalet",
    ]
    for index, line in enumerate(letter):
        pdf.drawString(34, 755 - index * 14, line)
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def make_cafe_plan_pdf() -> bytes:
    """A café plan: Man/Tir/…, activities at x≈97 and a free-text side column at x≈452."""
    words = ["Man", "Tir", "Ons", "Tor", "Fre", "Lør", "Søn"]
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    pdf.setFont("Helvetica-Bold", 16)
    pdf.drawString(34, 800, "Det sker i Café Solsikke i december")
    pdf.setFont("Helvetica", 10)
    for index, day in enumerate(_days_of_december()):
        y = _FIRST_ROW_Y - index * _ROW_HEIGHT
        pdf.drawString(34, y, words[day.weekday()])
        pdf.drawString(62, y, f"{day.day}.")
        activity = CAFE_ACTIVITIES.get(day.day)
        if activity:
            pdf.drawString(97, y, activity)
    for index, line in enumerate(CAFE_SIDE_LINES):
        pdf.drawString(452, _FIRST_ROW_Y - index * _ROW_HEIGHT, line)
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def _wrap(text: str, width: int) -> tuple[str, str]:
    """Split ``text`` at the last space before ``width`` characters."""
    if len(text) <= width:
        return text, ""
    cut = text.rfind(" ", 0, width)
    return text[:cut], text[cut + 1 :]
