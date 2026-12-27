"""The software catalogue (WP-065 L1; REQ-SAM-001..004). Pure.

A title belongs to a type, and every type keeps one fixed meaning (REQ-SAM-002): what
compliance, alerts and reports do with its titles never depends on an admin's naming.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any


class SoftwareMeaning(StrEnum):
    """What a software type means, fixed (REQ-SAM-002)."""

    MANAGED = "managed"  # tracked for licences and compliance
    PROHIBITED = "prohibited"  # not allowed: alerts (REQ-SAM-018)
    FREEWARE = "freeware"
    SHAREWARE = "shareware"
    EXCLUDED = "excluded"  # not tracked: out of compliance and installation counts (AC2)
    UNIDENTIFIED = "unidentified"  # found by an import, not yet classified (REQ-SAM-001 AC1)


# A title found by an import starts here until someone classifies it (REQ-SAM-001 AC1).
DEFAULT_MEANING = SoftwareMeaning.UNIDENTIFIED
# Compliance (REQ-SAM-015) covers managed titles only; excluded ones are not counted at all.
COMPLIANCE_MEANINGS = frozenset({SoftwareMeaning.MANAGED})
COUNTED_MEANINGS = frozenset(SoftwareMeaning) - {SoftwareMeaning.EXCLUDED}

NAME_MAX = 300
VERSION_MAX = 100
ENTITY_NAME_MAX = 200
COST_MAX = Decimal(1000000000000)  # Numeric(14, 2)
SUITE_MEMBERS_MAX = 50
BULK_MAX = 1_000  # architecture §10: bulk ≤ 1,000 as a background job


@dataclass(frozen=True)
class Cleaned:
    """Checked values (only the fields sent), and each problem as (field, code)."""

    values: dict[str, Any]
    problems: list[tuple[str, str]]


def _text(
    values: Mapping[str, Any],  # Any: untrusted JSON
    key: str,
    limit: int,
    *,
    required: bool,
    out: Cleaned,
) -> None:
    if key not in values:
        if required:
            out.problems.append((key, "required"))
        return
    raw = values[key]
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if required:
            out.problems.append((key, "required"))
        else:
            out.values[key] = None
        return
    if not isinstance(raw, str):
        out.problems.append((key, "invalid_type"))
        return
    text = raw.strip()
    if len(text) > limit:
        out.problems.append((key, "too_long"))
        return
    out.values[key] = text


def money(raw: Any) -> Decimal | None:  # noqa: ANN401 - untrusted JSON
    """An amount, if `raw` is one: at least 0, at most two decimals, within the column."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str, Decimal)):
        return None
    try:
        amount = Decimal(str(raw))
    except InvalidOperation:
        return None
    if not amount.is_finite() or amount < 0 or amount >= COST_MAX:
        return None
    if amount != amount.quantize(Decimal("0.01")):
        return None
    return amount.quantize(Decimal("0.01"))


def clean_title(values: Mapping[str, Any], *, creating: bool) -> Cleaned:
    """A title's own fields; its manufacturer, category and type are checked by the service."""
    out = Cleaned({}, [])
    _text(values, "name", NAME_MAX, required=creating, out=out)
    _text(values, "version_label", VERSION_MAX, required=False, out=out)
    _text(values, "description", 10_000, required=False, out=out)
    if "is_suite" in values:
        if isinstance(values["is_suite"], bool):
            out.values["is_suite"] = values["is_suite"]
        else:
            out.problems.append(("is_suite", "invalid_type"))
    if "cost" in values:
        if values["cost"] is None:
            out.values["cost"] = None
        elif (amount := money(values["cost"])) is None:
            out.problems.append(("cost", "invalid_number"))
        else:
            out.values["cost"] = amount
    return out


def clean_named(values: Mapping[str, Any], *, creating: bool, display: bool) -> Cleaned:
    """A manufacturer's or category's fields (`display`: a manufacturer's display name too)."""
    out = Cleaned({}, [])
    _text(values, "name", ENTITY_NAME_MAX, required=creating, out=out)
    if display:
        _text(values, "display_name", ENTITY_NAME_MAX, required=False, out=out)
    _text(values, "description", 10_000, required=False, out=out)
    return out


def version_key(name: str) -> str:
    """The name versions of one title group under (REQ-SAM-001 AC3): case and spaces folded."""
    return " ".join(name.split()).casefold()
