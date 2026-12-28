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


InvoiceChange = Literal["added", "updated", "removed", "accepted", "disputed"]


class PoInvoiceChanged(DomainEvent):
    """A purchase order's invoice was entered, changed, removed, accepted or disputed (B5).

    IDs, the match state and its reason codes only: never an amount, a number or a vendor's
    contact (D-164; the coordinator's B5 condition 4). The order itself also sends
    `purchase_order.changed`, which screens follow; this one is for consumers of the match
    (a flagged invoice to look at; B8's spend reads invoices through the service).
    """

    event_type: ClassVar[str] = "procurement.invoice.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "po_invoice"

    invoice_id: uuid.UUID
    purchase_order_id: uuid.UUID
    action: InvoiceChange
    match_state: str
    match_reasons: list[str]


class PoInvoicePaymentDue(DomainEvent):
    """An invoice with its reminder on is due within 3 days (B5; PUR-011 AC2). Sent once.

    The order's requester is told through the notification engine. IDs and the days left only.
    """

    event_type: ClassVar[str] = "procurement.invoice.payment_due"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "po_invoice"

    invoice_id: uuid.UUID
    purchase_order_id: uuid.UUID
    days: int


class ApprovalLimitsChanged(DomainEvent):
    """An approval band was added, changed or removed (WP-065 B2). IDs and field names only."""

    event_type: ClassVar[str] = "procurement.approval_limit.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "po_approval_limit"

    limit_id: uuid.UUID
    changed_fields: list[str]


# Item 34 (VMQA-84 S1): a vendor's categories and contacts. A vendor's own category list
# changing is `procurement.vendor.changed` ("updated", changed_fields ["categories"]): v1's
# actions stay as published.
VendorCategoryChange = Literal["created", "updated", "deleted"]


class VendorCategoryChanged(DomainEvent):
    """A vendor category was added, renamed, recoloured, reordered, retired or removed.

    IDs and changed field names only: the category pickers and admin list follow live.
    """

    event_type: ClassVar[str] = "procurement.vendor_category.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "vendor_category"

    category_id: uuid.UUID
    action: VendorCategoryChange
    changed_fields: list[str]


VendorContactChange = Literal["added", "changed", "removed", "erased"]


class VendorContactChanged(DomainEvent):
    """A vendor's contact was added, changed, removed or erased (Haider Q4).

    IDs and changed field *names* only, never a name, address or phone (personal data).
    """

    event_type: ClassVar[str] = "procurement.vendor_contact.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "vendor"

    vendor_id: uuid.UUID
    contact_id: uuid.UUID
    action: VendorContactChange
    changed_fields: list[str]


VendorDocumentChange = Literal["added", "changed", "removed"]


class VendorDocumentChanged(DomainEvent):
    """A vendor's document was added, changed or removed (item 34 S2). IDs and field names only."""

    event_type: ClassVar[str] = "procurement.vendor_document.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "vendor"

    vendor_id: uuid.UUID
    document_id: uuid.UUID
    action: VendorDocumentChange
    changed_fields: list[str]


class VendorDocumentExpiring(DomainEvent):
    """A vendor document's expiry reminder was reached (item 34 S2; once per lead time)."""

    event_type: ClassVar[str] = "procurement.vendor_document.expiring"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "vendor"

    vendor_id: uuid.UUID
    document_id: uuid.UUID
    days: int


EVENTS: tuple[type[DomainEvent], ...] = (
    VendorChanged,
    VendorDocumentChanged,
    VendorDocumentExpiring,
    VendorCategoryChanged,
    VendorContactChanged,
    ContractChanged,
    ContractTypeChanged,
    ContractRenewalDue,
    ContractEntitlementLow,
    PurchaseOrderChanged,
    ProcurementSettingsChanged,
    PoReceiptRecorded,
    ApprovalLimitsChanged,
    PoInvoiceChanged,
    PoInvoicePaymentDue,
)
