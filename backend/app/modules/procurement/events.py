"""Event contracts published by the procurement module (WP-049a s2: vendors; WP-054: contracts).

Payloads carry IDs and changed field *names* only, never a vendor's name or contact details
(architecture.md §8.2). Consumers that need more read it through the module's service.
"""

import uuid
from typing import ClassVar, Literal

from app.shared.events import DomainEvent

VendorAction = Literal["created", "updated", "deleted"]


class VendorChanged(DomainEvent):
    """A vendor was added, changed or moved to the trash (REQ-PUR-001)."""

    event_type: ClassVar[str] = "procurement.vendor.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "vendor"

    vendor_id: uuid.UUID
    action: VendorAction
    changed_fields: list[str]


ContractTypeChange = Literal["created", "updated", "deleted"]


class ContractTypeChanged(DomainEvent):
    """A contract type was added, changed (names, colour, order, retired) or removed (REQ-CON-002).

    IDs and changed field names only: pickers and lists showing the types follow live.
    """

    event_type: ClassVar[str] = "procurement.contract_type.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "contract_type"

    type_id: uuid.UUID
    action: ContractTypeChange
    changed_fields: list[str]


ContractChange = Literal[
    "created", "updated", "status_changed", "deleted", "restored", "items_changed"
]


class ContractChanged(DomainEvent):
    """A contract was added, changed, moved status, trashed or restored, or its items changed.

    WP-054 S1 (REQ-CON-001, 003, 004, 012): IDs, the status code and changed field names only.
    """

    event_type: ClassVar[str] = "procurement.contract.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "contract"

    contract_id: uuid.UUID
    action: ContractChange
    status: str
    changed_fields: list[str]


EVENTS: tuple[type[DomainEvent], ...] = (VendorChanged, ContractChanged, ContractTypeChanged)
