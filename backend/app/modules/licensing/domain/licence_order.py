"""Which licence is newer: anti-rollback for uploads and restores (WP-013 S2b-3; lane C). Pure.

Every older licence stays validly signed until it expires, so a signature alone can't stop
someone re-uploading an earlier one with a higher tier or more seats, or a database restore
bringing one back. Order, by the signed fields only:

- the same bytes (equal SHA-256): the same licence, nothing to do;
- an earlier `issued_at`: older, refused;
- a later `issued_at`: newer, accepted;
- the same `issued_at`: accepted only when the new licence names the current one in its signed
  `supersedes` field (only Extravis can write it). Licence IDs aren't an order
  ("LIC-POC-2026-001" against "LIC-2027-00418" sorts by letters, not by time).

The accepted licence's stamp is kept in the seal Secret (outside the database, next to
last_seen), so a database restore to an older licence is found too (`licence_rolled_back`).
"""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum


class Order(StrEnum):
    """The new licence against the current one."""

    NEWER = "newer"  # accept
    SAME = "same"  # the same licence: a no-op success
    OLDER = "licence_older"  # refused: an earlier licence
    SAME_DATE = "licence_same_date"  # refused: same day, not marked as superseding


@dataclass(frozen=True)
class LicenceStamp:
    """What orders a licence: its signed issue date and ID, its bytes' hash, what it replaces."""

    issued: date
    licence_id: str
    sha256: str
    supersedes: str | None = None

    def text(self) -> str:
        """The stamp as kept in the seal Secret: `<issued>|<licence_id>|<sha256>`."""
        return f"{self.issued.isoformat()}|{self.licence_id}|{self.sha256}"

    @classmethod
    def parse(cls, text: str) -> "LicenceStamp | None":
        """A stamp read back from the seal Secret, or None when it isn't one."""
        parts = text.split("|")
        if len(parts) != 3:  # noqa: PLR2004 - issued, licence_id, sha256
            return None
        try:
            issued = date.fromisoformat(parts[0])
        except ValueError:
            return None
        if not parts[1] or len(parts[2]) != 64:  # noqa: PLR2004 - a SHA-256 in hex
            return None
        return cls(issued, parts[1], parts[2])


def compare(current: LicenceStamp | None, new: LicenceStamp) -> Order:
    """Where `new` stands against `current` (no current licence: newer)."""
    if current is None:
        return Order.NEWER
    if new.sha256 == current.sha256:
        return Order.SAME
    if new.issued < current.issued:
        return Order.OLDER
    if new.issued > current.issued:
        return Order.NEWER
    return Order.NEWER if new.supersedes == current.licence_id else Order.SAME_DATE


def rolled_back(kept: LicenceStamp | None, loaded: LicenceStamp) -> bool:
    """The loaded licence is older than the one the seal Secret says was accepted."""
    return compare(kept, loaded) in {Order.OLDER, Order.SAME_DATE}
