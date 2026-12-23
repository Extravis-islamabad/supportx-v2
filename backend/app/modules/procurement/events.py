"""Event contracts published by the procurement module.

WP-049a s2: vendors; WP-054: contracts; WP-065 B1: purchase orders.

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


class ProcurementSettingsChanged(DomainEvent):
    """The tenant's procurement settings changed (D-234: purchase order numbers).

    Changed field names only; the settings screens read the values through the API.
    """

    event_type: ClassVar[str] = "procurement.settings.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "procurement_settings"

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


# A renewal is `status_changed` with status `renewed` (WP-065 B4): v1's actions stay as
# published (docs/architecture/events.md, "Versioning": a new value would be breaking).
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


class ContractRenewalDue(DomainEvent):
    """A contract's renewal reminder is due (WP-065 B4; REQ-CON-006, D-230).

    The owner and the people it names are told, through the notification engine. `days`: the
    lead time reached (90, 60, 30, 7 by default). IDs and numbers only.
    """

    event_type: ClassVar[str] = "procurement.contract.renewal_due"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "contract"

    contract_id: uuid.UUID
    days: int


class ContractEntitlementLow(DomainEvent):
    """A contract line's entitlement reached its alert percent this period (B6; REQ-CON-009 AC2).

    Once per line and period. The owner and the people the contract names are told through the
    notification engine. IDs and the percent used only (never a cost).
    """

    event_type: ClassVar[str] = "procurement.contract.entitlement_low"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "contract"

    contract_id: uuid.UUID
    line_id: uuid.UUID
    percent: int


PurchaseOrderChange = Literal[
    "created", "updated", "status_changed", "deleted", "restored", "lines_changed"
]


class PurchaseOrderChanged(DomainEvent):
    """A purchase order was added, changed, moved status, trashed or restored, or its lines changed.

    WP-065 B1: IDs, the status code and changed field names only (never an amount: money is
    for readers holding purchase_orders.view_costs, D-164).
    """

    event_type: ClassVar[str] = "procurement.purchase_order.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "purchase_order"

    purchase_order_id: uuid.UUID
    action: PurchaseOrderChange
    status: str
    changed_fields: list[str]


class PoReceiptRecorded(DomainEvent):
    """Goods were taken in against a purchase order (WP-065 B3): one receipt, append-only.

    IDs and counts only, never an amount (money is for purchase_orders.view_costs, D-164). The
    order itself also emits `purchase_order.changed` (`lines_changed`, and its status when
    receiving moves it), so lists and the record update live from that event.
    """

    event_type: ClassVar[str] = "procurement.receipt.recorded"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "po_receipt"

    receipt_id: uuid.UUID
    purchase_order_id: uuid.UUID
    purchase_order_line_ids: list[uuid.UUID]
    units: int


class ApprovalLimitsChanged(DomainEvent):
    """An approval band was added, changed or removed (WP-065 B2). IDs and field names only."""

    event_type: ClassVar[str] = "procurement.approval_limit.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "po_approval_limit"

    limit_id: uuid.UUID
    changed_fields: list[str]


EVENTS: tuple[type[DomainEvent], ...] = (
    VendorChanged,
    ContractChanged,
    ContractTypeChanged,
    ContractRenewalDue,
    ContractEntitlementLow,
    PurchaseOrderChanged,
    ProcurementSettingsChanged,
    PoReceiptRecorded,
    ApprovalLimitsChanged,
)
