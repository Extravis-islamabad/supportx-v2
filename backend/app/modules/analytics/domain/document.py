"""One report page layout for every PDF (VMQA-55, Haider 2026-12-25).

Report exports, scheduled report e-mails (they attach the same export) and dashboard exports all
fill a `ReportDocument`; `infra.template` turns it into the page. Everything here is already in
words in the reader's language: the template never names a code, it only lays out.
"""

from dataclasses import dataclass, field
from typing import Literal

ChartKind = Literal["bars", "donut", "line"]
Pattern = Literal["solid", "diagonal", "dots", "cross"]


@dataclass(frozen=True, slots=True)
class Brand:
    """The tenant on the header band: its name and logo (a data: URI; the PDF fetches nothing)."""

    name: str
    logo: str | None = None
    colour: str | None = None  # the tenant's brand colour: the table's header row, if it reads


@dataclass(frozen=True, slots=True)
class Tile:
    """A summary figure in the app's KPI card style; `colour` marks a figure that has one."""

    label: str
    value: str
    colour: str | None = None
    note: str | None = None  # a smaller second line: a duration's remainder ("4 hours")


@dataclass(frozen=True, slots=True)
class Slice:
    """One chart category: its words, its amount (and that amount in words), its look."""

    label: str
    value: float | None
    shown: str
    colour: str | None = None
    pattern: Pattern | None = None


@dataclass(frozen=True, slots=True)
class Chart:
    """Bars for ordered categories, a donut only for a true parts-of-a-whole, a line over time."""

    kind: ChartKind
    slices: list[Slice]
    series_name: str


@dataclass(frozen=True, slots=True)
class Cell:
    """A table cell in words; a chip (a priority, a status) is drawn as the app draws it."""

    text: str
    numeric: bool = False
    chip: str | None = None  # the chip's colour
    pattern: Pattern | None = None


@dataclass(frozen=True, slots=True)
class Table:
    """Full width, the header row repeated on every page, a bold total row when there is one."""

    headers: list[str]
    numeric: list[bool]
    rows: list[list[Cell]]
    totals: list[Cell] | None = None


@dataclass(frozen=True, slots=True)
class Footer:
    """The footer on every page: the tenant's confidentiality line and the fixed notes."""

    confidential: str
    generated_by: str
    scope_note: str
    page_of: str  # "Page {page} of {pages}" in the reader's language, with CSS counters filled in


@dataclass(frozen=True, slots=True)
class ReportDocument:
    """Everything one PDF report shows, in words."""

    language: str
    rtl: bool
    landscape: bool
    brand: Brand
    product_mark: str
    title: str
    description: str | None
    details: list[tuple[str, str]]
    tiles: list[Tile]
    chart: Chart | None
    table: Table
    footer: Footer
    product_logo: str | None = None  # the SupportX mark (a data: URI); `product_mark` is its alt
    records_title: str | None = None
    records: Table | None = None
    records_note: str | None = None
    extra_tables: list[tuple[str, Table]] = field(default_factory=list)
