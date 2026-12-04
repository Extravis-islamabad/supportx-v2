"""Event contracts published by licensing (WP-009; docs/architecture/events.md).

Payloads carry codes only (architecture.md §8.2): no customer name, licence ID or signature.
"""

import uuid
from datetime import datetime
from typing import ClassVar, Literal

from app.shared.events import DomainEvent

ChangeSource = Literal["subscription", "licence"]


class EntitlementChanged(DomainEvent):
    """The tenant's entitlement changed (plan, add-ons, limits, term or status).

    Consumers: the entitlement cache invalidation (this module); later the realtime fan-out
    (WP-011) so open consoles re-read GET /api/v1/entitlements and show or hide menus live.
    """

    event_type: ClassVar[str] = "licensing.entitlement.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "entitlement"

    source: ChangeSource
    changed_fields: list[str]


class LicenceLimitWarning(DomainEvent):
    """A counted limit reached 90 % use (REQ-ADM-110 AC1): tenant admins are told once.

    Counts only. `claim_id` is the once-only key (domain.warnings.limit_claim_key).
    """

    event_type: ClassVar[str] = "licensing.limit_warning.raised"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "licence_warning"

    claim_id: uuid.UUID
    limit_key: str
    used: int
    limit: int


class LicenceExpiryWarning(DomainEvent):
    """The licence ends within 30, 7 or 1 days (REQ-ADM-110): tenant admins are told once.

    The day count and the end date only. `claim_id`: domain.warnings.expiry_claim_key.
    """

    event_type: ClassVar[str] = "licensing.expiry_warning.raised"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "licence_warning"

    claim_id: uuid.UUID
    days_left: int
    expires_at: datetime


EVENTS: tuple[type[DomainEvent], ...] = (
    EntitlementChanged,
    LicenceLimitWarning,
    LicenceExpiryWarning,
)
