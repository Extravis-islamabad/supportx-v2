"""A report's results laid out as the shared page (VMQA-55, Haider 2026-12-25). Pure: no I/O.

The export job reads the report and hands its groups, measures and totals here, already named;
`compose` decides what the page shows so every PDF follows one set of rules:
- an ordinal grouping (priority, status) reads in its own order and colour, never by count;
- bars for ordered categories, a donut only for a true parts-of-a-whole, a line over time;
- tiles: the total, the top priority's count in its colour, then the report's next measures;
- the table: the grouping as the app's chip, "% of total" after a count, a bold total row.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from app.modules.analytics.domain.document import (
    Brand,
    Cell,
    Chart,
    ChartKind,
    Footer,
    Pattern,
    ReportDocument,
    Slice,
    Table,
    Tile,
)
from app.modules.analytics.domain.tables import CellKind
from app.shared.reporting import ValueStyle

PATTERNS: tuple[Pattern, ...] = ("solid", "diagonal", "dots", "cross")
LANDSCAPE_COLUMNS = 6  # wider tables turn the page


@dataclass(frozen=True, slots=True)
class Measure:
    """One measure column: its header in words and how its values are written."""

    header: str
    kind: CellKind
    is_count: bool = False


@dataclass(frozen=True, slots=True)
class Row:
    """One group: its raw code (for order and colour), its name, and one value per measure."""

    code: object
    name: str
    values: Sequence[float | int | None]


@dataclass(frozen=True, slots=True)
class Words:
    """The page's fixed words in the reader's language (labels; `compose` never writes any)."""

    total: str
    share: str
    duration: Callable[[float], str]  # seconds as the app writes them: "3 d 4 h", "12 h 30 min"
    spelled: Callable[[float], tuple[str, str | None]]  # a tile's duration: ("23 days", "4 hours")


@dataclass(frozen=True, slots=True)
class Inputs:
    """Everything the page needs, read and named by the caller."""

    language: str
    rtl: bool
    brand: Brand
    product_mark: str
    title: str
    description: str | None
    details: list[tuple[str, str]]
    group_header: str | None
    group_field: str | None
    measures: list[Measure]
    rows: list[Row]
    totals: Sequence[float | int | None]
    chart: str  # the report's chosen chart: bar, column, line, pie, donut, table, kpi, …
    styles: Mapping[str, ValueStyle] | None  # the grouping's order and colours, when ordinal
    tokens: Callable[[str], tuple[str, str] | None]  # a built-in code's (colour, pattern)
    words: Words
    footer: Footer
    product_logo: str | None = None  # the SupportX mark (a data: URI)


def written(value: float | None, kind: CellKind, words: Words) -> str:
    """A value as the page writes it: whole counts, durations in days or hours, percents."""
    if value is None:
        return ""
    if kind == CellKind.PERCENT:
        return f"{value:.1f}%"
    if kind == CellKind.HOURS:
        return words.duration(float(value))
    if float(value).is_integer():
        return f"{int(value):,}"
    return f"{value:,.2f}"


def _ordered(rows: list[Row], styles: Mapping[str, ValueStyle] | None) -> list[Row]:
    if not styles:
        return rows
    last = max((s.rank for s in styles.values()), default=0) + 1

    def rank(item: tuple[int, Row]) -> tuple[int, int]:
        style = styles.get(str(item[1].code))
        return (style.rank if style is not None else last, item[0])

    return [row for _, row in sorted(enumerate(rows), key=rank)]


def _look(code: object, index: int, inputs: Inputs) -> tuple[str | None, Pattern | None]:
    """A value's colour and pattern: the tenant's colour, else the design system's, else none."""
    if inputs.styles is None:
        return None, None
    token = inputs.tokens(str(code))
    style = inputs.styles.get(str(code))
    colour = (style.colour if style is not None else None) or (token[0] if token else None)
    pattern: Pattern = PATTERNS[index % len(PATTERNS)]
    for known in PATTERNS:
        if token is not None and token[1] == known:
            pattern = known
    return colour, pattern


def _chart_kind(chosen: str, *, ordinal: bool) -> ChartKind | None:
    if chosen in {"table", "kpi", "matrix", "gauge"}:
        return None
    if chosen == "line":
        return "line"
    if chosen in {"pie", "donut", "doughnut"} and not ordinal:
        return "donut"
    return "bars"  # ordered categories, and every bar or column chart


@dataclass(frozen=True, slots=True)
class _Laid:
    """The ordered rows with their looks, and what the first measure says."""

    rows: list[Row]
    looks: list[tuple[str | None, Pattern | None]]
    first: Measure | None
    total: float | int | None
    share: bool


def _lay(inputs: Inputs) -> _Laid:
    rows = _ordered(list(inputs.rows), inputs.styles)
    first = inputs.measures[0] if inputs.measures else None
    total = inputs.totals[0] if inputs.totals else None
    share = first is not None and first.is_count and isinstance(total, int | float) and total > 0
    looks = [_look(r.code, i, inputs) for i, r in enumerate(rows)]
    return _Laid(rows, looks, first, total, share)


def _table(inputs: Inputs, laid: _Laid) -> Table:
    words = inputs.words
    headers: list[str] = []
    numeric: list[bool] = []
    if inputs.group_header is not None:
        headers.append(inputs.group_header)
        numeric.append(False)
    for index, m in enumerate(inputs.measures):
        headers.append(m.header)
        numeric.append(True)
        if index == 0 and laid.share:
            headers.append(words.share)
            numeric.append(True)

    def cells(values: Sequence[float | int | None]) -> list[Cell]:
        out: list[Cell] = []
        for index, (m, v) in enumerate(zip(inputs.measures, values, strict=False)):
            out.append(Cell(written(v, m.kind, words), numeric=True))
            if index == 0 and laid.share and isinstance(laid.total, int | float):
                part = (float(v) / float(laid.total) * 100) if isinstance(v, int | float) else None
                out.append(Cell(written(part, CellKind.PERCENT, words), numeric=True))
        return out

    grouped = inputs.group_header is not None
    body = [
        ([Cell(row.name, chip=colour, pattern=pattern)] if grouped else []) + cells(row.values)
        for row, (colour, pattern) in zip(laid.rows, laid.looks, strict=True)
    ]
    totals = None
    if inputs.totals:
        totals = ([Cell(words.total)] if grouped else []) + cells(inputs.totals)
    return Table(headers=headers, numeric=numeric, rows=body, totals=totals)


def _tiles(inputs: Inputs, laid: _Laid) -> list[Tile]:
    words, first = inputs.words, laid.first
    if first is None:
        return []
    tiles = [Tile(words.total, written(laid.total, first.kind, words))]
    if inputs.group_field == "priority" and laid.rows:
        top = laid.rows[0]
        tiles.append(Tile(top.name, written(top.values[0], first.kind, words), laid.looks[0][0]))
    for index, m in enumerate(inputs.measures[1:3], start=1):
        value = inputs.totals[index] if index < len(inputs.totals) else None
        if m.kind == CellKind.HOURS and value is not None:
            main, rest = words.spelled(float(value))
            tiles.append(Tile(m.header, main, note=rest))
        else:
            tiles.append(Tile(m.header, written(value, m.kind, words)))
    return tiles


def _chart(inputs: Inputs, laid: _Laid) -> Chart | None:
    first = laid.first
    kind = _chart_kind(inputs.chart, ordinal=inputs.styles is not None)
    if kind is None or inputs.group_header is None or first is None or not laid.rows:
        return None
    return Chart(
        kind=kind,
        slices=[
            Slice(
                label=r.name,
                value=float(r.values[0]) if isinstance(r.values[0], int | float) else None,
                shown=written(r.values[0], first.kind, inputs.words),
                colour=colour,
                pattern=pattern,
            )
            for r, (colour, pattern) in zip(laid.rows, laid.looks, strict=True)
        ],
        series_name=first.header,
    )


def compose(inputs: Inputs) -> ReportDocument:
    """The page for `inputs`."""
    laid = _lay(inputs)
    table = _table(inputs, laid)
    return ReportDocument(
        language=inputs.language,
        rtl=inputs.rtl,
        landscape=len(table.headers) > LANDSCAPE_COLUMNS,
        brand=inputs.brand,
        product_mark=inputs.product_mark,
        product_logo=inputs.product_logo,
        title=inputs.title,
        description=inputs.description,
        details=inputs.details,
        tiles=_tiles(inputs, laid),
        chart=_chart(inputs, laid),
        table=table,
        footer=inputs.footer,
    )
