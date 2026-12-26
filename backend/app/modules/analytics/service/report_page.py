"""The words on the report page that come from the report itself (VMQA-55).

- `app_moment`: a moment as the app writes it by default ("24 Dec 2026, 17:38", D-155: the day
  written out; Arabic and Urdu join with "،"; digits stay Latin, D-135), with its zone.
- `describe_filter`: the report's filter in words, split into its date range and the rest, as
  the console's filter bar reads them. A part it cannot word (an "or" group, an operator it
  doesn't know) is "Filtered" and its operator is returned, so the PR and the page can say so.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, tzinfo
from typing import Any

from app.modules.analytics.service.naming import Namer, field_label
from app.shared.labels import has_label, plain_label
from app.shared.reporting import DimensionKind, ReportingSource

DATE_OPS = frozenset(
    {
        "before_now",
        "after_now",
        "between",
        "last_n_days",
        "next_n_days",
        "today",
        "yesterday",
        "this_week",
        "last_week",
        "this_month",
        "last_month",
    }
)
NAMED_OPS = frozenset({"eq", "ne", "in", "not_in"})
PLAIN_OPS = frozenset({"gt", "gte", "lt", "lte", "contains", "starts_with"})
NO_VALUE_OPS = frozenset({"is_null", "is_not_null", *DATE_OPS - {"between", "last_n_days"}})
RTL_JOIN = frozenset({"ar", "ur"})


def app_moment(moment: datetime, zone: tzinfo, language: str) -> str:
    """`moment` in `zone` as the app writes it, with the zone's name after it."""
    local = moment.astimezone(zone)
    month = plain_label(f"reports.pdf.month.{local.month}", language)
    joiner = "، " if language in RTL_JOIN else ", "
    name = getattr(zone, "key", str(zone))
    return f"{local.day} {month} {local.year}{joiner}{local:%H:%M} ({name})"


@dataclass
class Described:
    """The filter in words: the date range, the other conditions, and what fell back."""

    dates: list[str] = field(default_factory=list)
    others: list[str] = field(default_factory=list)
    fallbacks: set[str] = field(default_factory=set)


def _leaves(tree: Any, out: Described) -> list[Mapping[str, Any]]:  # noqa: ANN401 - filter DSL JSON
    """The conditions joined by "and"; anything else is noted as a fallback."""
    if not isinstance(tree, Mapping):
        return []
    if "and" in tree:
        return [leaf for part in tree["and"] for leaf in _leaves(part, out)]
    if "field" in tree and "op" in tree:
        return [tree]
    out.fallbacks.add(next(iter(tree), "unknown"))  # "or", "not": worded as "Filtered"
    return []


async def describe_filter(
    tree: Any,  # noqa: ANN401 - filter DSL JSON tree
    *,
    namer: Namer,
    source: ReportingSource,
    language: str,
    custom_names: Mapping[str, str],
) -> Described:
    """The filter in words (see the module's docstring)."""
    out = Described()
    for leaf in _leaves(tree, out):
        name, op, value = str(leaf["field"]), str(leaf["op"]), leaf.get("value")
        dimension = source.dimensions.get(name)
        what = field_label(name, language, custom_names)
        verb = plain_label(f"filter_op.{op}", language) if has_label(f"filter_op.{op}") else None
        if verb is None or dimension is None:
            out.fallbacks.add(op)
            continue
        text = await _worded(
            namer,
            name=name,
            dimension=dimension,
            op=op,
            value=value,
            what=what,
            verb=verb,
            language=language,
        )
        if text is None:
            out.fallbacks.add(op)
            continue
        is_date = dimension.kind == DimensionKind.DATETIME and op in DATE_OPS
        (out.dates if is_date else out.others).append(text)
    if out.fallbacks:
        out.others.append(plain_label("reports.pdf.filtered", language))
    return out


async def _worded(  # noqa: PLR0913 - one condition and its words, explicit
    namer: Namer,
    *,
    name: str,
    dimension: Any,  # noqa: ANN401 - the shared reporting Dimension
    op: str,
    value: Any,  # noqa: ANN401 - a filter DSL value
    what: str,
    verb: str,
    language: str,
) -> str | None:
    if op in NO_VALUE_OPS:  # "Assignee: none", "Created: today"
        empty = op in {"is_null", "is_not_null"}
        return f"{what}: {plain_label(f'reports.pdf.{op}', language) if empty else verb}"
    if op == "last_n_days" and isinstance(value, int):
        return f"{what}: {plain_label('reports.pdf.last_n_days', language, count=value)}"
    if op in NAMED_OPS:
        return await _named(namer, name, dimension, op, value, what, language)
    if op in PLAIN_OPS:
        return f"{what} {verb} {value}"
    if op == "between" and isinstance(value, list) and len(value) == 2:  # noqa: PLR2004 - a pair
        return f"{what}: {value[0]} \u2013 {value[1]}"
    return None


async def _named(  # noqa: PLR0913, PLR0917 - one condition and its words, explicit
    namer: Namer,
    name: str,
    dimension: Any,  # noqa: ANN401 - the shared reporting Dimension
    op: str,
    value: Any,  # noqa: ANN401 - a filter DSL value
    what: str,
    language: str,
) -> str:
    """Haider 12-25: "State: Open or Waiting", the field's label and its values joined by "or"."""
    values: Sequence[Any] = value if isinstance(value, list) else [value]
    await namer.prepare(name, dimension, values)
    names = plain_label("reports.pdf.or", language).join(
        namer.name(name, dimension, v, None) for v in values
    )
    if op in {"ne", "not_in"}:
        return f"{what}: {plain_label('reports.pdf.not', language, values=names)}"
    return f"{what}: {names}"


def list_comma(language: str) -> str:
    """The comma between listed values in the reader's script ("،" in Arabic and Urdu)."""
    return "، " if language in RTL_JOIN else ", "


def app_duration(seconds: float, language: str) -> str:
    """Seconds as the console's reports write them (names.ts `duration`): "3 d 4 h", "12 h 30 min".

    One formatter for screen and paper: whole minutes, never "1.0 days" beside "2 days".
    """
    minutes = round(seconds / 60)
    days, hours, rest = minutes // 1440, (minutes % 1440) // 60, minutes % 60
    if days > 0:
        if hours == 0:
            return plain_label("reports.duration_days_only", language, days=days)
        return plain_label("reports.duration_days", language, days=days, hours=hours)
    if hours > 0:
        if rest == 0:
            return plain_label("reports.duration_hours_only", language, hours=hours)
        return plain_label("reports.duration_hours", language, hours=hours, minutes=rest)
    return plain_label("reports.duration_minutes", language, minutes=rest)


def spelled_parts(seconds: float, language: str) -> tuple[str, str | None]:
    """A tile's duration in words, from the same parts as `app_duration`: (main, rest).

    Haider 12-25: the card and the table agree ("23 days" over "4 hours" beside "23 d 4 h"); the
    tile shows the main part big and the rest on its smaller second line, never wrapped.
    """
    minutes = round(seconds / 60)
    days, hours, rest = minutes // 1440, (minutes % 1440) // 60, minutes % 60
    if days > 0:
        first, second = ("days", days), ("hours", hours)
    elif hours > 0:
        first, second = ("hours", hours), ("minutes", rest)
    else:
        return plain_label("reports.pdf.duration_minutes", language, count=rest), None
    main = plain_label(f"reports.pdf.duration_{first[0]}", language, count=first[1])
    if second[1] == 0:
        return main, None
    return main, plain_label(f"reports.pdf.duration_{second[0]}", language, count=second[1])


def spelled_duration(seconds: float, language: str) -> str:
    """Both parts of `spelled_parts` on one line ("15 days 12 hours")."""
    main, rest = spelled_parts(seconds, language)
    return main if rest is None else f"{main} {rest}"
