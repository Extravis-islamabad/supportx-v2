"""Purchase order approval limits (WP-065 B2; ADR-060): which band an order falls in. Pure.

Admins set bands per currency: [min_total, max_total) of the order's total INCLUDING tax, each
with its approval stages (people, groups or roles, and a rule: any, all, majority). On submit:

- no band at all, in any currency: approved at once (as before B2);
- bands exist, but none in the order's currency: refused (`approval_limits_no_currency`),
  never converted (the coordinator's condition 1: money fails closed);
- in the order's currency, a total below every band's minimum: approved at once (the
  admins' threshold);
- a total that falls in no band (a gap, or above the top): refused (`approval_limits_no_band`);
- else the first band, by position, whose [min, max) holds it.

The band's stages are fixed when the order is submitted (the request keeps them): changing the
limits never re-routes or approves a round already open (condition 3).
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from itertools import pairwise
from typing import Any

STAGES_MAX = 5
APPROVERS_MAX = 20


class ApproverKind(StrEnum):
    """Who a stage names (`po_approver_kind.<code>`)."""

    PERSON = "person"
    GROUP = "group"
    ROLE = "role"


class StageRule(StrEnum):
    """How a stage decides (the engine's level rules)."""

    ANY = "any"
    ALL = "all"
    MAJORITY = "majority"


@dataclass(frozen=True)
class ApproverRef:
    """A person, a group or a role a stage names."""

    kind: ApproverKind
    id: uuid.UUID


@dataclass(frozen=True)
class Stage:
    """One stage of a band: who approves, and how they decide."""

    approvers: tuple[ApproverRef, ...]
    rule: StageRule = StageRule.ANY


@dataclass(frozen=True)
class Band:
    """One limit: a currency's total range and its stages."""

    id: uuid.UUID
    position: int
    currency: str
    min_total: Decimal
    max_total: Decimal | None
    stages: tuple[Stage, ...]

    def holds(self, total: Decimal) -> bool:
        """Whether the order's total falls in [min, max)."""
        return total >= self.min_total and (self.max_total is None or total < self.max_total)


class NoBand(StrEnum):
    """Why an order can't be routed (a labelled refusal, `errors.<code>`)."""

    NO_CURRENCY = "approval_limits_no_currency"
    NO_BAND = "approval_limits_no_band"


def route(bands: Sequence[Band], total: Decimal, currency: str) -> Band | NoBand | None:
    """The band an order goes to; None: approved at once; a NoBand: refused (see the module)."""
    if not bands:
        return None
    mine = sorted((b for b in bands if b.currency == currency), key=lambda b: b.position)
    if not mine:
        return NoBand.NO_CURRENCY
    for band in mine:
        if band.holds(total):
            return band
    if total < min(b.min_total for b in mine):
        return None
    return NoBand.NO_BAND


def stages_of(value: Sequence[Mapping[str, Any]]) -> tuple[Stage, ...]:
    """Stages as stored (JSONB) or sent: [{approvers: [{kind, id}], rule}]."""
    return tuple(
        Stage(
            approvers=tuple(
                ApproverRef(ApproverKind(str(a["kind"])), uuid.UUID(str(a["id"])))
                for a in stage.get("approvers", [])
            ),
            rule=StageRule(str(stage.get("rule", StageRule.ANY))),
        )
        for stage in value
    )


def stages_json(stages: Sequence[Stage]) -> list[dict[str, Any]]:
    """Stages as stored."""
    return [
        {
            "approvers": [{"kind": a.kind.value, "id": str(a.id)} for a in s.approvers],
            "rule": s.rule.value,
        }
        for s in stages
    ]


def band_problems(
    min_total: Decimal, max_total: Decimal | None, stages: Sequence[Stage]
) -> list[tuple[str, str]]:
    """Why a band can't be saved: (field, code)."""
    found: list[tuple[str, str]] = []
    if min_total < 0:
        found.append(("min_total", "out_of_range"))
    if max_total is not None and max_total <= min_total:
        found.append(("max_total", "approval_limit_range"))
    if not stages:
        found.append(("stages", "approval_limit_no_stages"))
    elif len(stages) > STAGES_MAX:
        found.append(("stages", "out_of_range"))
    for i, stage in enumerate(stages):
        if not stage.approvers or len(stage.approvers) > APPROVERS_MAX:
            found.append((f"stages.{i}.approvers", "approval_limit_no_approvers"))
    return found


def overlaps(bands: Sequence[Band]) -> bool:
    """Whether two bands of one currency overlap (an order would match both)."""
    by_currency: dict[str, list[Band]] = {}
    for band in bands:
        by_currency.setdefault(band.currency, []).append(band)
    for same in by_currency.values():
        ordered = sorted(same, key=lambda b: b.min_total)
        for a, b in pairwise(ordered):
            if a.max_total is None or a.max_total > b.min_total:
                return True
    return False
