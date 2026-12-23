"""Licence compliance (WP-065 L5; REQ-SAM-015). Pure: no I/O.

A title is compliant when the uses its licences allow equal its installations; under-licensed
when more are installed than allowed (L4's unallocated installations, imported ones too, count
as installed, so they land here); over-licensed when more are allowed than installed. Any
unlimited licence in force makes the title compliant whatever is installed.

Uses come from the title's licences in force, plus seats other titles' licences gave it through
downgrade rights (REQ-SAM-014: counted as allocated, one seat of that licence's own cap each).

Per site (AC3): a site's installations against its own site licences plus the
organisation-wide ones; a site licence never counts for another site.
"""

from dataclasses import dataclass
from enum import StrEnum


class Status(StrEnum):
    """How a title stands."""

    COMPLIANT = "compliant"
    UNDER = "under_licensed"
    OVER = "over_licensed"


@dataclass(frozen=True, slots=True)
class Standing:
    """A title's (or a site's) compliance: its status and the gap (0 when compliant)."""

    status: Status
    installed: int
    allowed: int | None  # None: an unlimited licence is in force
    gap: int


def standing(installed: int, allowed: int | None) -> Standing:
    """The status and gap for these counts (AC1: 5 installed, 3 allowed → under-licensed by 2)."""
    if allowed is None or allowed == installed:
        return Standing(Status.COMPLIANT, installed, allowed, 0)
    if installed > allowed:
        return Standing(Status.UNDER, installed, allowed, installed - allowed)
    return Standing(Status.OVER, installed, allowed, allowed - installed)


def add_uses(total: int | None, more: int | None) -> int | None:
    """Uses summed, where any unlimited (None) makes the whole unlimited."""
    if total is None or more is None:
        return None
    return total + more


def site_allowed(own_site: int | None, org_wide: int | None) -> int | None:
    """A site's uses: its own site licences and the organisation-wide ones (AC3)."""
    return add_uses(own_site, org_wide)


__all__ = ["Standing", "Status", "add_uses", "site_allowed", "standing"]
