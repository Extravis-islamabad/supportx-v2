"""Installations and licence allocation (WP-065 L4; REQ-SAM-005, REQ-SAM-013). Pure: no I/O.

An installation is a title found on (or added by hand to) an asset. It is never refused for want
of a seat: software that is installed is installed (the coordinator, 2026-12-21). Without a free
seat it simply stays unallocated, "Unlicensed", and compliance (L5) counts it as over-deployed.

Allocation is what the cap governs: a licence gives `allowed_uses` seats (None = unlimited, no
cap), and its live allocations never exceed them (REQ-SAM-013 AC2). A computer-tracked licence
goes to an installation, a user-tracked one to a person; "user or device" to either.

Auto-allocate (AC1) fills free seats against a title's unlicensed installations, the most
specific licence first: one for the installation's site, then its department, then the
organisation's; among equals the one ending soonest, then the oldest. Only licences in force
count.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from app.modules.assets.domain.licences import TrackedBy, in_force


class InstallationSource(StrEnum):
    """How an installation was recorded (REQ-SAM-005 AC2: an import never removes a manual one)."""

    MANUAL = "manual"
    IMPORT = "import"


class ReleaseReason(StrEnum):
    """Why an allocation ended."""

    UNINSTALLED = "uninstalled"  # its installation went (REQ-SAM-013 AC3)
    BY_HAND = "by_hand"
    MOVED = "moved"


class AllocationTarget(StrEnum):
    """What one allocation is given to."""

    INSTALLATION = "installation"
    USER = "user"


FULL = "software_licence_full"
WRONG_TARGET = "software_licence_wrong_target"
NOT_IN_FORCE = "software_licence_expired"
OTHER_TITLE = "software_licence_other_title"


def seats_left(allowed: int | None, live: int) -> int | None:
    """Free seats: None when the licence is unlimited, never below zero."""
    return None if allowed is None else max(allowed - live, 0)


def fits(tracked_by: TrackedBy, target: AllocationTarget) -> bool:
    """Whether a licence tracked this way may be given to this kind of target."""
    if tracked_by is TrackedBy.USER_OR_DEVICE:
        return True
    wanted = (
        AllocationTarget.USER if tracked_by is TrackedBy.USER else AllocationTarget.INSTALLATION
    )
    return target is wanted


def allocation_problem(  # noqa: PLR0913 - the licence's facts and the target, explicit
    *,
    tracked_by: TrackedBy,
    target: AllocationTarget,
    allowed: int | None,
    live: int,
    expires_on: date | None,
    on: date,
    same_title: bool,
) -> str | None:
    """Why this licence can't take this allocation now, or None (REQ-SAM-013 AC2)."""
    if not same_title:
        return OTHER_TITLE  # downgrade rights are L5's (REQ-SAM-014)
    if not fits(tracked_by, target):
        return WRONG_TARGET
    if not in_force(expires_on, on):
        return NOT_IN_FORCE
    left = seats_left(allowed, live)
    if left is not None and left <= 0:
        return FULL
    return None


@dataclass(frozen=True, slots=True)
class Candidate:
    """A licence auto-allocate may draw on, with what it still has."""

    id: uuid.UUID
    site_id: uuid.UUID | None
    department_id: uuid.UUID | None
    org_wide: bool
    expires_on: date | None
    created_at: date
    tracked_by: TrackedBy
    left: int | None  # None = unlimited


@dataclass(frozen=True, slots=True)
class Unlicensed:
    """An installation without a licence, and where it is."""

    id: uuid.UUID
    site_id: uuid.UUID | None
    department_id: uuid.UUID | None


def _specificity(candidate: Candidate, wanted: Unlicensed) -> int | None:
    """0 = the installation's site, 1 = its department, 2 = organisation-wide; None = not for it."""
    if candidate.site_id is not None and candidate.site_id == wanted.site_id:
        return 0
    if candidate.department_id is not None and candidate.department_id == wanted.department_id:
        return 1
    if candidate.org_wide:
        return 2
    return None


def plan_auto_allocation(
    installations: Sequence[Unlicensed], candidates: Sequence[Candidate], on: date
) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """(installation, licence) pairs: each unlicensed installation its most specific free seat.

    Installations are taken in the order given (the caller passes them oldest first); a licence
    stops at its cap; one that doesn't fit computers or has expired is skipped.
    """
    left = {c.id: c.left for c in candidates}
    usable = [
        c
        for c in candidates
        if fits(c.tracked_by, AllocationTarget.INSTALLATION) and in_force(c.expires_on, on)
    ]
    pairs: list[tuple[uuid.UUID, uuid.UUID]] = []
    for wanted in installations:
        ranked = sorted(
            (
                (rank, c.expires_on or date.max, c.created_at, c.id)
                for c in usable
                if (rank := _specificity(c, wanted)) is not None
                and (left[c.id] is None or (left[c.id] or 0) > 0)
            ),
        )
        if not ranked:
            continue
        chosen = ranked[0][3]
        pairs.append((wanted.id, chosen))
        if left[chosen] is not None:
            left[chosen] = (left[chosen] or 0) - 1
    return pairs


__all__ = [
    "FULL",
    "NOT_IN_FORCE",
    "OTHER_TITLE",
    "WRONG_TARGET",
    "AllocationTarget",
    "Candidate",
    "InstallationSource",
    "ReleaseReason",
    "Unlicensed",
    "allocation_problem",
    "fits",
    "plan_auto_allocation",
    "seats_left",
]
