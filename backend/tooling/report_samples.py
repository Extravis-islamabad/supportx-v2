"""DEV ONLY: render the shared report page with synthetic demo data (VMQA-55 look review).

    uv run python -m tooling.report_samples <out-dir>

Writes, in English and Arabic: "Open incidents by priority" on the shared page, and a long
table report over several pages. (The "before" PDFs came from main's renderer, pre VMQA-55.)
The numbers and names are made up; no tenant data is read. Needs WeasyPrint (uv sync --group pdf).
"""

import base64
import io
import sys
from pathlib import Path

from app.modules.analytics.domain.compose import Inputs, Measure, Row, Words, compose
from app.modules.analytics.domain.document import Brand, Footer
from app.modules.analytics.domain.tables import CellKind
from app.modules.analytics.infra.template import render_report
from app.modules.analytics.service.report_page import app_duration, list_comma, spelled_duration
from app.shared.labels import plain_label as label
from app.shared.labels.tokens import priority_token
from app.shared.pdf import supportx_mark
from app.shared.reporting import ValueStyle

DAY = 86_400


def _logo() -> str:
    """A plain synthetic mark (no real brand): a rounded square, as a PNG data: URI."""
    from PIL import Image, ImageDraw  # noqa: PLC0415 - dev tool only

    image = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    ImageDraw.Draw(image).rounded_rectangle((0, 0, 127, 127), radius=24, fill=(18, 63, 110, 255))
    ImageDraw.Draw(image).ellipse((36, 36, 92, 92), outline=(255, 255, 255, 255), width=10)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


LOGO = _logo()
PRIORITIES = [  # code, open, overdue, oldest (days), average age (days)
    ("p4", 19, 2, 9, 3.1),
    ("p3", 14, 3, 12, 4.4),
    ("p1", 5, 2, 3, 1.2),
    ("p2", 10, 1, 6, 2.0),
]
STYLES = {f"p{i}": ValueStyle(i, None) for i in range(1, 5)}
PEOPLE_EN = ["Ali Raza", "Sana Malik", "Fatima Noor", "Tariq Mehmood", "Zainab Shah", "Omar Khan"]
PEOPLE_AR = ["علي رضا", "سناء مالك", "فاطمة نور", "طارق محمود", "زينب شاه", "عمر خان"]


def _words(language: str) -> Words:
    return Words(
        total=label("reports.total", language),
        share=label("reports.pdf.share", language),
        duration=lambda seconds: app_duration(seconds, language),
        spelled=lambda seconds: spelled_duration(seconds, language),
    )


def _footer(language: str) -> Footer:
    return Footer(
        confidential=label("reports.pdf.confidential", language),
        generated_by=label("reports.pdf.generated_by", language),
        scope_note=label("reports.pdf.scope", language),
        page_of=label("reports.pdf.page_of", language, page="{page}", pages="{pages}"),
    )


def _when(language: str) -> str:
    month = label("reports.pdf.month.12", language)
    joiner = "، " if language in {"ar", "ur"} else ", "
    return f"24 {month} 2026{joiner}17:38 (Asia/Karachi)"


def _details(language: str, filters: str) -> list[tuple[str, str]]:
    name = "Sana Malik" if language == "en" else "سناء مالك"
    return [
        (label("reports.pdf.date_range", language), label("reports.pdf.all_dates", language)),
        (label("reports.pdf.filters", language), filters),
        (label("reports.pdf.prepared_by", language), name),
        (label("reports.pdf.run_at", language), _when(language)),
    ]


def priority_inputs(language: str) -> Inputs:
    """The demo's "Open incidents by priority"."""
    measures = [
        Measure(label("measure.incident.count", language), CellKind.NUMBER, is_count=True),
        Measure(label("measure.incident.overdue_count", language), CellKind.NUMBER),
        Measure(label("measure.incident.oldest_open_age", language), CellKind.HOURS),
        Measure(label("measure.incident.average_open_age", language), CellKind.HOURS),
    ]
    rows = [
        Row(code, label(f"priority.{code}", language), [n, overdue, oldest * DAY, avg * DAY])
        for code, n, overdue, oldest, avg in PRIORITIES
    ]
    filters = (
        f"{label('report_field.status_category', language)} {label('filter_op.in', language)} "
        f"{label('status_category.open', language)}{list_comma(language)}"
        f"{label('status_category.paused', language)}"
    )
    return Inputs(
        language=language,
        rtl=language in {"ar", "ur"},
        brand=Brand("Demo Bank" if language == "en" else "البنك التجريبي", LOGO, "#123f6e"),
        product_mark=label("reports.pdf.mark", language),
        product_logo=supportx_mark(),
        title=label("report.incidents_open_by_priority", language),
        description=label("report.incidents_open_by_priority.description", language),
        details=_details(language, filters),
        group_header=label("work_item.field.priority", language),
        group_field="priority",
        measures=measures,
        rows=rows,
        totals=[48, 8, 12 * DAY, 2.9 * DAY],
        chart="bar",
        styles=STYLES,
        tokens=priority_token,
        words=_words(language),
        footer=_footer(language),
    )


def long_inputs(language: str) -> Inputs:
    """A long table report (open incidents by assignee): several pages, header row repeated."""
    people = PEOPLE_EN if language == "en" else PEOPLE_AR
    measures = [
        Measure(label("measure.incident.count", language), CellKind.NUMBER, is_count=True),
        Measure(label("measure.incident.overdue_count", language), CellKind.NUMBER),
        Measure(label("measure.incident.oldest_open_age", language), CellKind.HOURS),
        Measure(label("measure.incident.average_open_age", language), CellKind.HOURS),
    ]
    rows = []
    for i in range(72):
        name = f"{people[i % len(people)]} {i // len(people) + 1}"
        oldest = (i % 15 + 1) * DAY + (i % 5) * 3 * 3600
        average = oldest * (0.35 + (i % 4) * 0.12)  # always under the oldest
        rows.append(Row(name, name, [30 - i % 25, i % 4, oldest, average]))
    total = sum(r.values[0] or 0 for r in rows)
    overdue = sum(r.values[1] or 0 for r in rows)
    oldest_all = max(r.values[2] or 0 for r in rows)
    # The mean age of every open incident: each person's mean weighted by their count.
    average_all = sum((r.values[3] or 0) * (r.values[0] or 0) for r in rows) / total
    return Inputs(
        language=language,
        rtl=language in {"ar", "ur"},
        brand=Brand("Demo Bank" if language == "en" else "البنك التجريبي", LOGO, "#123f6e"),
        product_mark=label("reports.pdf.mark", language),
        product_logo=supportx_mark(),
        title=label("report.incidents_open_by_technician", language),
        description=label("report.incidents_open_by_technician.description", language),
        details=_details(language, label("reports.pdf.no_filters", language)),
        group_header=label("work_item.field.technician_id", language),
        group_field="technician_id",
        measures=measures,
        rows=rows,
        totals=[total, overdue, oldest_all, average_all],
        chart="table",
        styles=None,
        tokens=priority_token,
        words=_words(language),
        footer=_footer(language),
    )


def main(argv: list[str]) -> int:  # pragma: no cover - dev tool
    """Write the sample PDFs to argv[0]."""
    out = Path(argv[0] if argv else ".")
    out.mkdir(parents=True, exist_ok=True)
    for language in ("en", "ar"):
        (out / f"after-open-by-priority-{language}.pdf").write_bytes(
            render_report(compose(priority_inputs(language)))
        )
        (out / f"after-long-table-{language}.pdf").write_bytes(
            render_report(compose(long_inputs(language)))
        )
    sys.stdout.write(f"wrote 4 PDFs to {out}\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
