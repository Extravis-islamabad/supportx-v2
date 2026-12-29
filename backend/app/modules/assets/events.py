"""Event contracts published by the assets module (WP-049a; docs/architecture/events.md).

Payloads carry IDs, codes and changed field *names* only, never names, prices or descriptions
(architecture.md §8.2). Consumers that need more read it through the module's service.
"""

import uuid
from typing import ClassVar, Literal

from pydantic import Field

from app.shared.events import DomainEvent

CatalogueKind = Literal["product_type", "state", "life_cycle", "settings"]
CatalogueAction = Literal["created", "updated", "deleted"]


class CatalogueChanged(DomainEvent):
    """A product type, state, life cycle or the asset settings changed (admin set-up)."""

    event_type: ClassVar[str] = "assets.catalogue.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_catalogue"

    kind: CatalogueKind
    item_id: uuid.UUID | None = None  # None for the settings
    action: CatalogueAction
    changed_fields: list[str]


class ProductChanged(DomainEvent):
    """A product was created, changed or moved to the trash (REQ-AST-005)."""

    event_type: ClassVar[str] = "assets.product.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_product"

    product_id: uuid.UUID
    product_type_id: uuid.UUID
    action: CatalogueAction
    changed_fields: list[str]


AssetAction = Literal["created", "updated", "deleted", "restored"]


class AssetChanged(DomainEvent):
    """An asset was added, changed, moved to the trash or restored (REQ-AST-007).

    `site_id` is the asset's site after the change, so live lists at that site hear of it.
    """

    event_type: ClassVar[str] = "assets.asset.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset"

    asset_id: uuid.UUID
    action: AssetAction
    changed_fields: list[str]
    site_id: uuid.UUID | None = None


class AssetHolderChanged(DomainEvent):
    """An asset changed hands (WP-049a s4; REQ-AST-024 AC3): the people before and after.

    IDs only: their "My assets" lists refresh live; staff screens follow `asset.changed`.
    """

    event_type: ClassVar[str] = "assets.holder.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset"

    asset_id: uuid.UUID
    people: list[uuid.UUID]


class AcknowledgementChanged(DomainEvent):
    """An acknowledgement was asked for, accepted or disputed (REQ-AST-023)."""

    event_type: ClassVar[str] = "assets.acknowledgement.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_acknowledgement"

    acknowledgement_id: uuid.UUID
    asset_id: uuid.UUID
    user_id: uuid.UUID
    status: Literal["pending", "accepted", "disputed"]


class AssetGroupChanged(DomainEvent):
    """A group was added, changed, removed, or gained or lost members (REQ-AST-028)."""

    event_type: ClassVar[str] = "assets.group.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_group"

    group_id: uuid.UUID
    change: Literal["created", "updated", "deleted", "members"]


LoanChange = Literal["created", "returned", "closed", "due", "overdue"]


class AssetLoanChanged(DomainEvent):
    """A loan was made, partly returned, closed, or came due or overdue (REQ-AST-030, 031, 059)."""

    event_type: ClassVar[str] = "assets.loan.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_loan"

    loan_id: uuid.UUID
    borrower_id: uuid.UUID
    created_by: uuid.UUID | None
    change: LoanChange
    # WP-049b (0130): lent to a department (the borrower collects it for them), and its site.
    department_id: uuid.UUID | None = None
    site_id: uuid.UUID | None = None


class AssetLoanMoved(DomainEvent):
    """A merge moved an open loan's asset to the asset kept (REQ-AST-052, R1). IDs only.

    A new event type, not a new `change` of `assets.loan.changed`: a value added to that Literal
    would change a published schema (tooling/event_schemas.py). The same screens refresh.
    """

    event_type: ClassVar[str] = "assets.loan.moved"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_loan"

    loan_id: uuid.UUID
    borrower_id: uuid.UUID
    from_asset_id: uuid.UUID
    to_asset_id: uuid.UUID
    merge_id: uuid.UUID
    department_id: uuid.UUID | None = None
    site_id: uuid.UUID | None = None


class WarrantyEnding(DomainEvent):
    """An asset's warranty ends within the tenant's notice days (REQ-AST-059 AC2), once per date."""

    event_type: ClassVar[str] = "assets.warranty.ending"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset"

    asset_id: uuid.UUID


class ErasedHolderItems(DomainEvent):
    """A person being erased still holds assets (ADR-052; the coordinator, 2026-11-16).

    Their open assignments and loans stay open (ending them would invent a fact); the asset team
    hears once which assets to recover. IDs and counts only: never the person's old name.
    """

    event_type: ClassVar[str] = "assets.erased_holder.items"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "user"

    person_id: uuid.UUID
    asset_ids: list[uuid.UUID]  # held now (assignments) and on loan, at most HELD_LIST
    assets_held: int  # distinct assets they still hold (assigned or on loan)
    loans_open: int


ConsumableAction = Literal["created", "updated", "deleted"]


class ConsumableChanged(DomainEvent):
    """A consumable was added, changed or removed (REQ-AST-033)."""

    event_type: ClassVar[str] = "assets.consumable.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_consumable"

    consumable_id: uuid.UUID
    action: ConsumableAction
    changed_fields: list[str]


StockMovementKind = Literal["receive", "allocate", "adjust", "return"]


class StockMoved(DomainEvent):
    """Stock of a consumable at a site moved: received, allocated, adjusted or returned.

    `work_item_id`: the request it was allocated from (REQ-AST-034 AC2), an ID only, so the
    request's side can show it too. No quantities (§8.2): readers ask the API.
    """

    event_type: ClassVar[str] = "assets.stock.moved"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_consumable"

    consumable_id: uuid.UUID
    stock_id: uuid.UUID
    movement_id: uuid.UUID
    kind: StockMovementKind
    site_id: uuid.UUID | None = None
    work_item_id: uuid.UUID | None = None


class StockLow(DomainEvent):
    """Stock fell to or below its minimum (REQ-AST-035 AC1): once, until it rises above again."""

    event_type: ClassVar[str] = "assets.stock.low"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_consumable"

    consumable_id: uuid.UUID
    stock_id: uuid.UUID
    rule_id: uuid.UUID
    site_id: uuid.UUID | None = None


class StockRuleChanged(DomainEvent):
    """A minimum-stock rule was added, changed or removed (REQ-AST-035; admin set-up)."""

    event_type: ClassVar[str] = "assets.stock_rule.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_stock_rule"

    rule_id: uuid.UUID
    action: CatalogueAction


BookingChange = Literal["created", "cancelled", "handed_over"]


class AssetBookingChanged(DomainEvent):
    """A booking ahead was made, cancelled or handed over as a loan (REQ-AST-032)."""

    event_type: ClassVar[str] = "assets.booking.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_booking"

    booking_id: uuid.UUID
    asset_id: uuid.UUID
    borrower_id: uuid.UUID
    change: BookingChange
    loan_id: uuid.UUID | None = None


class AssetBookingMoved(DomainEvent):
    """A merge moved a booking to the asset kept (REQ-AST-052, R1). IDs only.

    `asset_id` is the asset it now holds; `from_asset_id` the merged one (see AssetLoanMoved).
    """

    event_type: ClassVar[str] = "assets.booking.moved"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_booking"

    booking_id: uuid.UUID
    asset_id: uuid.UUID
    from_asset_id: uuid.UUID
    borrower_id: uuid.UUID
    merge_id: uuid.UUID


PartAction = Literal["created", "updated", "deleted"]


class AssetCostChanged(DomainEvent):
    """A cost line of an asset was added, changed or removed (REQ-AST-036). No amounts (§8.2)."""

    event_type: ClassVar[str] = "assets.cost.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_cost"

    asset_id: uuid.UUID
    cost_id: uuid.UUID
    action: PartAction


class AssetNoteChanged(DomainEvent):
    """A note on an asset was added, edited or deleted (REQ-AST-050). No text (§8.2).

    `mentioned`: the people newly mentioned who may see the asset; they are told (REQ-INC-063).
    """

    event_type: ClassVar[str] = "assets.note.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_note"

    asset_id: uuid.UUID
    note_id: uuid.UUID
    action: PartAction
    mentioned: list[uuid.UUID] = Field(default_factory=list)


# --- WP-049b s3: labels, audits, scans, the overdue-scan rule -----------------------------------


class LabelRequested(DomainEvent):
    """Labels were asked for (REQ-AST-039): the consumers worker builds the PDF."""

    event_type: ClassVar[str] = "assets.label.requested"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_label_job"

    job_id: uuid.UUID
    requested_by: uuid.UUID


LabelJobStatus = Literal["ready", "failed"]


class LabelPrinted(DomainEvent):
    """A label PDF is ready, or failed with a problem code; its requester hears of it live."""

    event_type: ClassVar[str] = "assets.label.printed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_label_job"

    job_id: uuid.UUID
    requested_by: uuid.UUID
    status: LabelJobStatus
    problem: str | None = None


AuditAction = Literal["created", "updated", "started", "closed", "fixed"]


class AuditChanged(DomainEvent):
    """An asset audit was planned, changed, started, closed or had fixes applied (042, 043)."""

    event_type: ClassVar[str] = "assets.audit.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_audit"

    audit_id: uuid.UUID
    action: AuditAction
    changed_fields: list[str] = Field(default_factory=list)
    auditors: list[uuid.UUID] = Field(default_factory=list)


AuditItemAction = Literal["marked", "added", "fixed"]


class AuditItemChanged(DomainEvent):
    """An audit item was marked, an unexpected asset added, or a fix applied (REQ-AST-043)."""

    event_type: ClassVar[str] = "assets.audit.item_changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_audit_item"

    audit_id: uuid.UUID
    item_id: uuid.UUID
    asset_id: uuid.UUID
    action: AuditItemAction


ScanOutcome = Literal["ok", "failed"]


class ScanRecorded(DomainEvent):
    """A scan of an asset was recorded (REQ-AST-054). No hardware or software names (§8.2)."""

    event_type: ClassVar[str] = "assets.scan.recorded"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_scan"

    asset_id: uuid.UUID
    scan_id: uuid.UUID
    result: ScanOutcome
    changes: int = 0


OverdueRuleAction = Literal["updated", "ran"]


class OverdueRuleChanged(DomainEvent):
    """The overdue-scan rule was saved, or ran and changed assets (REQ-AST-056)."""

    event_type: ClassVar[str] = "assets.overdue_rule.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_overdue_rule"

    action: OverdueRuleAction
    run_id: uuid.UUID | None = None
    changed_count: int = 0


class OverdueTrashPaused(DomainEvent):
    """The overdue-scan rule's "move to trash" was paused before it trashed anything (D-185).

    The person who last saved it no longer holds `assets.delete` (or never did: a rule saved
    before 0202), so the system never trashes in their name; the rule is switched off and the
    people who may fix it are told. IDs only.
    """

    event_type: ClassVar[str] = "assets.overdue_rule.trash_paused"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_overdue_rule"

    rule_id: uuid.UUID
    saved_by: uuid.UUID | None


BulkJobStatus = Literal["queued", "running", "done", "failed"]


class AssetBulkJobProgressed(DomainEvent):
    """A bulk job on assets moved on (REQ-AST-051): its requester's progress, one list refresh.

    Sent when it is queued, after each batch and when it ends. Counts only.
    """

    event_type: ClassVar[str] = "assets.bulk_job.progressed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_bulk_job"

    job_id: uuid.UUID
    requested_by: uuid.UUID
    status: BulkJobStatus
    processed: int
    total: int


ImportStatus = Literal["queued", "running", "checked", "done", "failed"]


class AssetImportProgressed(DomainEvent):
    """An asset, consumable or vendor import moved on (REQ-AST-053): its requester's progress.

    Sent when it is queued, after each batch and when it ends (a dry run ends `checked`).
    """

    event_type: ClassVar[str] = "assets.import.progressed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_import"

    import_id: uuid.UUID
    requested_by: uuid.UUID
    status: ImportStatus
    processed: int
    total: int


class SoftwareTitleChanged(DomainEvent):
    """A software title was added, changed or removed (WP-065 L1; REQ-SAM-001).

    IDs and changed field names only (rule 5c): the cost never travels in an event.
    """

    event_type: ClassVar[str] = "assets.software_title.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "software_title"

    title_id: uuid.UUID
    change: Literal["created", "updated", "deleted"]
    changed_fields: list[str]


class SoftwareCatalogueChanged(DomainEvent):
    """A software manufacturer, category or type was added, changed, merged or removed."""

    event_type: ClassVar[str] = "assets.software_catalogue.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "software_catalogue"

    kind: Literal["manufacturer", "category", "type"]
    item_id: uuid.UUID


class SoftwareLicenceTypeChanged(DomainEvent):
    """A software licence type was added, changed or removed (WP-065 L2; REQ-SAM-009).

    Its own event, not a new `kind` of SoftwareCatalogueChanged: widening a published v1 enum
    would break its consumers (the event-schema check, #993).
    """

    event_type: ClassVar[str] = "assets.software_licence_type.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "software_licence_type"

    licence_type_id: uuid.UUID


class SoftwareLicenceChanged(DomainEvent):
    """A software licence was added, changed or removed (WP-065 L2; REQ-SAM-010).

    IDs and changed field names only (rule 5c): never a key, never the cost.
    """

    event_type: ClassVar[str] = "assets.software_licence.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "software_licence"

    licence_id: uuid.UUID
    title_id: uuid.UUID
    change: Literal["created", "updated", "deleted"]
    changed_fields: list[str]


class SoftwareInstallationChanged(DomainEvent):
    """A title was installed on an asset, or uninstalled (WP-065 L4; REQ-SAM-005).

    IDs and changed field names only (rule 5c): never a key or its hint.
    """

    event_type: ClassVar[str] = "assets.software_installation.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "software_installation"

    installation_id: uuid.UUID
    asset_id: uuid.UUID
    title_id: uuid.UUID
    change: Literal["created", "uninstalled"]
    changed_fields: list[str]


class SoftwareAllocationChanged(DomainEvent):
    """A licence was allocated, or the allocation released (WP-065 L4; REQ-SAM-013)."""

    event_type: ClassVar[str] = "assets.software_allocation.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "software_allocation"

    allocation_id: uuid.UUID
    licence_id: uuid.UUID
    installation_id: uuid.UUID | None
    change: Literal["allocated", "released"]


class SoftwareLicenceExpiryDue(DomainEvent):
    """A licence's expiry lead time was reached (WP-065 L6; REQ-SAM-019): 60, 30 or 7 days.

    Once per lead time and expiry date. IDs and the lead time only (rule 5c): never a key or cost.
    """

    event_type: ClassVar[str] = "assets.software_licence.expiry_due"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "software_licence"

    licence_id: uuid.UUID
    days: int


class DisposalRequestEvent(DomainEvent):
    """A disposal request's step (WP-065 B9; D-232). IDs and its status code only (§8.2)."""

    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_disposal_request"

    request_id: uuid.UUID
    asset_id: uuid.UUID
    status: str  # the request's status after the step (pending, approved, rejected, ...)


class DisposalRequestRaised(DisposalRequestEvent):
    """An asset manager asked to dispose of an asset; its approval round opened."""

    event_type: ClassVar[str] = "assets.disposal_request.raised"


class DisposalRequestDecided(DisposalRequestEvent):
    """The approvers approved or rejected the request (the engine's decision, applied)."""

    event_type: ClassVar[str] = "assets.disposal_request.decided"


class DisposalRequestWithdrawn(DisposalRequestEvent):
    """An asset manager withdrew the request (its open approval ended)."""

    event_type: ClassVar[str] = "assets.disposal_request.withdrawn"


class DisposalRequestCompleted(DisposalRequestEvent):
    """The approved request was carried out: the asset is disposed of with its values."""

    event_type: ClassVar[str] = "assets.disposal_request.completed"


class DisposalRequestVoided(DisposalRequestEvent):
    """The request no longer applies: the asset was disposed another way, trashed or restored."""

    event_type: ClassVar[str] = "assets.disposal_request.voided"


DISPOSAL_REQUEST_EVENTS: tuple[type[DisposalRequestEvent], ...] = (
    DisposalRequestRaised,
    DisposalRequestDecided,
    DisposalRequestWithdrawn,
    DisposalRequestCompleted,
    DisposalRequestVoided,
)


class DisposalWipeChanged(DomainEvent):
    """An asset's data-wipe record was recorded, changed, removed or used by its disposal.

    B9 data-wipe (D-257). IDs and changed field names only (rule 5c); the version is the
    envelope's.
    """

    event_type: ClassVar[str] = "assets.disposal_wipe.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "asset_disposal_wipe"

    wipe_id: uuid.UUID
    asset_id: uuid.UUID
    change: Literal["recorded", "changed", "removed", "consumed"]
    changed_fields: list[str]


EVENTS: tuple[type[DomainEvent], ...] = (
    *DISPOSAL_REQUEST_EVENTS,
    DisposalWipeChanged,
    SoftwareAllocationChanged,
    SoftwareInstallationChanged,
    SoftwareLicenceChanged,
    SoftwareLicenceExpiryDue,
    SoftwareLicenceTypeChanged,
    SoftwareTitleChanged,
    SoftwareCatalogueChanged,
    CatalogueChanged,
    ProductChanged,
    AssetChanged,
    AssetHolderChanged,
    AcknowledgementChanged,
    AssetGroupChanged,
    AssetLoanChanged,
    AssetLoanMoved,
    WarrantyEnding,
    ErasedHolderItems,
    ConsumableChanged,
    StockMoved,
    StockLow,
    StockRuleChanged,
    AssetBookingChanged,
    AssetBookingMoved,
    AssetCostChanged,
    AssetNoteChanged,
    LabelRequested,
    LabelPrinted,
    AuditChanged,
    AuditItemChanged,
    ScanRecorded,
    OverdueRuleChanged,
    OverdueTrashPaused,
    AssetBulkJobProgressed,
    AssetImportProgressed,
)
