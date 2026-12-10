"""What an API process makes of the licence worker's stored decision (WP-013 S2b-3). Pure.

API pods never read the installation key, so they never decide the binding themselves: the licence
worker does, every 15 minutes, and stores its decision (`licence_state`, 0242). Each API process
reads it at most every 30 seconds and applies it here (lane C, 12-11):

- **Not activated** (no installation recorded): nothing applies; the licence file is the bootstrap.
- **The row is missing after activation**: read-only at once (`licence_state_missing`), never a
  fall back to the file without the binding. Deleting the row must not delete the verdict.
- **The row can't be read**: the last state this process knew stands; with none (a cold start),
  grace from now (`licence_unverified`), never plain active.
- **A stale decision** (older than three check intervals): the worker stopped, so nothing vouches
  for the binding any more: `licence_unverified`, grace from when it was decided, then read-only.
- **A fresh decision**: read-only with the worker's reasons (shown to admins); grace with the
  cluster's mismatch clock; active as it is.

The licence's own end date is not here: it comes from the verified licence against the clock on
every request (D-212), whatever was stored.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

CHECK_INTERVAL = timedelta(minutes=15)  # the licence worker's period (§13.5)
STALE_AFTER = 3 * CHECK_INTERVAL  # lane C: a stopped worker can't freeze "active"
REFRESH = timedelta(seconds=30)  # how often an API process re-reads the stored decision

STATE_MISSING = "licence_state_missing"
UNVERIFIED = "licence_unverified"


class Read(StrEnum):
    """How the stored decision was read."""

    FOUND = "found"
    MISSING = "missing"  # no row at all
    UNREADABLE = "unreadable"  # the database could not be asked


@dataclass(frozen=True)
class Stored:
    """The licence worker's decision as stored (the fields this rule reads)."""

    state: str | None  # active | grace | read_only (None: no decision yet)
    reasons: tuple[str, ...]
    decided_at: datetime | None
    # When the row's licence was stored (its uploaded_at): the anchor while there is no decision
    # yet, so that grace runs from a fixed moment and can end (lane C's #893 review).
    since: datetime | None = None


@dataclass(frozen=True)
class Applied:
    """What the API process applies: read-only and why, or a grace clock, or nothing."""

    read_only: bool = False
    reasons: tuple[str, ...] = ()
    degraded_since: datetime | None = None  # starts the licence's grace (Entitlement)

    @property
    def nothing(self) -> bool:
        """Active, as far as the binding goes."""
        return not self.read_only and self.degraded_since is None


NOTHING = Applied()


def apply(  # noqa: PLR0911, PLR0913 - one return per rule (lane C), its inputs keyword-only
    *,
    activated: bool,
    read: Read,
    stored: Stored | None,
    last_known: Applied | None,
    mismatch_since: datetime | None,
    now: datetime,
) -> Applied:
    """The binding's effect in this API process now."""
    if not activated:
        return NOTHING  # before activation the licence file is the bootstrap
    if read is Read.MISSING:
        return Applied(read_only=True, reasons=(STATE_MISSING,))
    if read is Read.UNREADABLE or stored is None:
        if last_known is not None:
            return last_known  # never a flip to active because the database blinked
        return Applied(reasons=(UNVERIFIED,), degraded_since=now)  # a cold start: grace
    if stored.state is None or stored.decided_at is None:
        # Activated, a licence stored, but no decision yet (an import before the worker's first
        # check, or a worker that never runs): grace from when the licence was stored, a fixed
        # moment, so it ends; never from `now`, which each 30 s read would move on for good.
        return Applied(reasons=(UNVERIFIED,), degraded_since=stored.since or now)
    if now - stored.decided_at > STALE_AFTER:
        return Applied(reasons=(UNVERIFIED,), degraded_since=stored.decided_at)
    if stored.state == "read_only":
        return Applied(read_only=True, reasons=stored.reasons)
    if stored.state == "grace":
        return Applied(reasons=stored.reasons, degraded_since=mismatch_since or stored.decided_at)
    return NOTHING
