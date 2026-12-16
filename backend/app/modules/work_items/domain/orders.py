"""Orders of several catalogue items (WP-047b S4b; REQ-SR-013, REQ-CAT-023). Pure.

An order groups the service requests of one submission (a cart, or a bundle's chosen items). It
has no approvals, SLA or fulfilment of its own: its progress is counted from its requests, and
it closes when the last of them ends (AC3: closed, rejected or canceled), opening again when one
reopens.
"""

from collections.abc import Iterable
from enum import StrEnum

from app.modules.work_items.domain.lifecycle import (
    FINAL_CATEGORIES,
    ServiceRequestStatus,
    StatusCategory,
)

# Spec 02 §limits: "items in a cart or a bundle: 20" (REQ-SR-013, REQ-CAT-023).
MAX_ORDER_LINES = 20


class OrderSource(StrEnum):
    """Where an order's items were chosen."""

    CART = "cart"
    BUNDLE = "bundle"


class OrderStatus(StrEnum):
    """An order's own status: open while any of its requests is, closed once all have ended."""

    OPEN = "open"
    CLOSED = "closed"


class OrderPart(StrEnum):
    """How one request counts in its order's progress ("2 of 3 in progress, 1 rejected")."""

    IN_PROGRESS = "in_progress"  # open or paused (approval, waiting on someone)
    FULFILLED = "fulfilled"  # done, not yet closed
    CLOSED = "closed"
    REJECTED = "rejected"
    CANCELED = "canceled"


def part_of(status: str, category: StatusCategory) -> OrderPart:
    """How a request in `status` (of `category`) counts in its order."""
    if status == ServiceRequestStatus.REJECTED:
        return OrderPart.REJECTED
    if category is StatusCategory.CANCELED:
        return OrderPart.CANCELED
    if category is StatusCategory.CLOSED:
        return OrderPart.CLOSED
    if category is StatusCategory.RESOLVED:
        return OrderPart.FULFILLED
    return OrderPart.IN_PROGRESS


def progress(requests: Iterable[tuple[str, StatusCategory]]) -> dict[OrderPart, int]:
    """Each part's count over `requests` (status, category), every part present (0 when none)."""
    counts = dict.fromkeys(OrderPart, 0)
    for status, category in requests:
        counts[part_of(status, category)] += 1
    return counts


def status_for(categories: Iterable[StatusCategory]) -> OrderStatus:
    """Closed once every request has ended (AC3); open while any has not, or with none at all.

    An order always has requests; an empty one (never written) stays open rather than closing on
    nothing.
    """
    seen = list(categories)
    if seen and all(category in FINAL_CATEGORIES for category in seen):
        return OrderStatus.CLOSED
    return OrderStatus.OPEN
