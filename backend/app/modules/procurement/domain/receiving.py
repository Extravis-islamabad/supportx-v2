"""Receiving goods against a purchase order (WP-065 B3): the rules, pure (no I/O).

- Only an order that is ordered or partly received takes deliveries.
- Each order line at most once per receipt, from this order; at least one line.
- A line takes at most what is still open (ordered minus received). Two receipts racing for the
  same line are serialised by the service's row locks, so the second sees the first's count.
- Serial numbers: at most one per unit received, each 1 to 100 characters once trimmed, never
  twice in one receipt (case aside).
- A software line needs its title (the line's product), as licences are made for a title
  (`software_licence_line_no_title`; lane A refuses the same on its side).
- Receiving makes records (assets, stock, licences) only for a line naming a catalogue product;
  a free-text line is counted, its serials kept on the receipt (`makes_records`, VMQA-62), and a
  software line without its title is refused (above).

Problems are (field, code, params) so the API answers RFC 9457 field errors (rule d).
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.modules.procurement.domain.purchase_orders import RECEIVABLE, PoLineKind, PoStatus

SERIAL_MAX = 100


def makes_records(kind: PoLineKind, product_id: uuid.UUID | None) -> bool:
    """Whether receiving this line makes records: a product line, never a service (VMQA-62).

    The screens say so before Receive: a free-text Asset line makes no asset.
    """
    return kind is not PoLineKind.SERVICE and product_id is not None


NOTE_MAX = 2000


@dataclass(frozen=True)
class OrderLine:
    """What the rules need of an order line."""

    kind: PoLineKind
    quantity: int
    received: int
    has_title: bool

    @property
    def open(self) -> int:
        """How many are still to come."""
        return max(self.quantity - self.received, 0)


@dataclass(frozen=True)
class Taken:
    """One line of a delivery: how many came in, and any serials read off the boxes."""

    line_id: uuid.UUID
    quantity: int
    serials: tuple[str, ...] = field(default_factory=tuple)


Problem = tuple[str, str, Mapping[str, Any]]


def receivable(status: PoStatus) -> bool:
    """Whether the order takes deliveries now."""
    return status in RECEIVABLE


def clean_serials(raw: Sequence[str]) -> tuple[str, ...]:
    """Serials as stored: trimmed, inner spaces folded, empty ones dropped."""
    return tuple(text for s in raw if (text := " ".join(s.split())))


def problems(lines: Mapping[uuid.UUID, OrderLine], taken: Sequence[Taken]) -> list[Problem]:
    """Why this delivery can't be taken in as sent (empty when it can)."""
    if not taken:
        return [("lines", "receipt_no_lines", {})]
    found: list[Problem] = []
    seen: set[uuid.UUID] = set()
    serials_seen: set[str] = set()
    for index, item in enumerate(taken):
        where = f"lines.{index}"
        line = lines.get(item.line_id)
        if line is None or item.line_id in seen:
            found.append((f"{where}.line_id", "unknown_value", {}))
            continue
        seen.add(item.line_id)
        if item.quantity < 1:
            found.append((f"{where}.quantity", "out_of_range", {}))
        elif item.quantity > line.open:
            found.append((f"{where}.quantity", "receive_more_than_open", {"open": line.open}))
        if line.kind is PoLineKind.SOFTWARE and not line.has_title:
            found.append((f"{where}.line_id", "software_licence_line_no_title", {}))
        found += _serial_problems(f"{where}.serials", item, serials_seen)
    return found


def _serial_problems(where: str, item: Taken, seen: set[str]) -> list[Problem]:
    """A line's serials: one per unit at most, each short enough, none twice in the receipt."""
    found: list[Problem] = []
    if len(item.serials) > max(item.quantity, 0):
        found.append((where, "receipt_serials_more_than_units", {}))
    for serial in item.serials:
        key = serial.casefold()
        if len(serial) > SERIAL_MAX:
            found.append((where, "value_too_long", {"max": SERIAL_MAX}))
        elif key in seen:
            found.append((where, "receipt_serial_repeated", {}))
        seen.add(key)
    return found
