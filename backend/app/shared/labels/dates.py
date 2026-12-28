"""A calendar day as the server writes it (D-155; the console's `formatDay`, packages/ui).

A day is not an instant: it is never moved by a time zone, so a contract ending on 31 December
reads 31 December in Karachi and in New York alike.

By default (and in everything shared, such as e-mails) the day is written out in the reader's
language, "28 Dec 2026", which no reader takes for another day. A numeric form ("28/12/2026")
only when the reader picked it for their own screens (D-155); an unknown form falls back to
the written-out one.
"""

from datetime import date, datetime
from typing import Final

from app.shared.labels import plain_label

# The numeric forms a person may pick (identity_access `date_format`, organization DATE_FORMATS).
DAY_FORMATS: Final = ("dd/mm/yyyy", "mm/dd/yyyy", "yyyy-mm-dd", "dd.mm.yyyy")


def day_text(day: date, language: str, date_format: str | None = None) -> str:
    """`day` in `language`, in `date_format` when it is a numeric form, else written out.

    A datetime passed here keeps its own calendar day (its zone is not applied): callers with an
    instant format it as one, in the reader's zone.
    """
    if isinstance(day, datetime):
        day = day.date()
    d, m, y = f"{day.day:02d}", f"{day.month:02d}", f"{day.year:04d}"
    match date_format:
        case "dd/mm/yyyy":
            return f"{d}/{m}/{y}"
        case "mm/dd/yyyy":
            return f"{m}/{d}/{y}"
        case "yyyy-mm-dd":
            return f"{y}-{m}-{d}"
        case "dd.mm.yyyy":
            return f"{d}.{m}.{y}"
        case _:
            # The same month words as the report PDFs (one dictionary, rule d).
            month = plain_label(f"reports.pdf.month.{day.month}", language)
            return f"{day.day} {month} {day.year}"


__all__ = ["DAY_FORMATS", "day_text"]
