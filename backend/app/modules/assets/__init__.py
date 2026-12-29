"""Assets module (WP-049; architecture.md §2.11, §6.1; parity 07; D-141): IT and non-IT assets.

- Session 1, the catalogue: product types in a tree (IT or non-IT, D-141), products with price
  and tax apart, states with a fixed category, life cycles and their moves, and the asset
  settings. Each tenant gets the Appendix A defaults the first time its catalogue is used.
- Session 2, the asset record: tags from patterns, unique tag and serial, custom fields,
  search, history, live lists, the trash. Only IT assets that are not disposed count toward the
  plan's asset limit (D-141).
- Sessions 3-5 add the life cycle in use, ownership and loans.
- WP-049b session 1: consumable stock with batches, allocations and the ledger, minimum-stock
  rules, bookings ahead (handed over as loans, from the portal when allowed), and the loan's
  display ID, department, site and register filters.
- WP-049b session 2: cost lines and total cost of ownership, depreciation and book value
  (`assets.view_financials`), cost centre and GL code, notes and attachments on the asset,
  history with filters.
- WP-049b session 3: labels (QR codes and Code 128, one PDF per job in the worker, label
  history), asset audits (plan, run, self-audits, discrepancies settled through the asset
  service), scan history with its retention clean-up, and the overdue-scan rule.
- WP-049b session 4a: the asset list's built-in views and product type tree with counts, saved
  views and favourites (the shared list-settings store), the paged asset picker, the linked
  records port (REQ-AST-044) and the "raised from this asset" history line (045).
- WP-049b session 4b: bulk edit, move, assign and delete as background jobs (REQ-AST-051),
  merging duplicates with a field-by-field choice and an alias (052), and importing assets,
  consumables and vendors with a dry run (053). The linked-records port also moves a merged
  asset's work-item links (lane A's `repoint_asset_links`).

Licensed with the `assets` feature. Public interface for other modules: `can_see`, `asset_refs`
and `assets_of` (REQ-AST-025, for work items), the disposal guard port, `record_scan` with
its codes (`ScanSource`, `ScanType`, `ScanResult`, `ScanFailure`): the port discovery calls for
each scan (REQ-AST-054); (D-157) the port work items register "the requesters of my tickets
that link this asset" with; and `LinkedRecords` with `register_linked_records` (REQ-AST-044),
the port work items register for the asset's linked records panel; (WP-053 S4a) what the CMDB's
sync rules may read: `syncable_fields`, `check_sync_filter`, `sync_page`, `sync_count` and
`sync_assets` (service/sync_source.py).
"""

from fastapi import FastAPI

from app.core.authorization import ALL_SCOPES, PermissionSpec, Scope
from app.core.modules import ModuleSpec
from app.modules.assets.api.audits import router as audits_router
from app.modules.assets.api.batch import router as batch_router
from app.modules.assets.api.compliance import router as compliance_router
from app.modules.assets.api.disposal_requests import router as disposal_requests_router
from app.modules.assets.api.disposal_wipes import router as disposal_wipes_router
from app.modules.assets.api.financials import router as financials_router
from app.modules.assets.api.installations import router as installations_router
from app.modules.assets.api.labels import router as labels_router
from app.modules.assets.api.licences import router as licences_router
from app.modules.assets.api.records import router as records_router
from app.modules.assets.api.routes import router
from app.modules.assets.api.software import router as software_router
from app.modules.assets.api.stock import router as stock_router
from app.modules.assets.domain.scans import ScanFailure, ScanResult, ScanSource, ScanType
from app.modules.assets.events import EVENTS
from app.modules.assets.service import (
    access_criteria,
    disposal_requests,
    disposal_wipes,
    erasure_mentions,
    goods_receiving,
    import_target,
    licence_notifications,
    licence_receiving,
    licences,
    notifications,
    person_data,
    projection,
    reporting,
    software,
    stock_reporting,
    type_tree,
)
from app.modules.assets.service.approver_owners import owners_of
from app.modules.assets.service.assets import (
    EDIT_DISPOSED,
    VIEW_FINANCIALS,
    assets_naming_vendor,
    count_managed_assets,
)
from app.modules.assets.service.assets import cost_centre_count_of as asset_cost_centre_count
from app.modules.assets.service.bulk_jobs import WHEN_READ_ONLY as BULK_JOBS_READ_ONLY
from app.modules.assets.service.bulk_jobs import run_asset_bulk_jobs
from app.modules.assets.service.catalogue import (
    CONFIGURE,
    DELETE,
    MANAGE,
    REINSTATE,
    VIEW,
    type_holds_data,
)
from app.modules.assets.service.consumables import (
    DraftPurchaseRequests,
    register_draft_purchase_requests,
    unregister_draft_purchase_requests,
)
from app.modules.assets.service.disposals import register_disposal_guard, unregister_disposal_guard
from app.modules.assets.service.file_access import FILE_ACCESS
from app.modules.assets.service.handover import HANDED_OVER, AssetHandover, handover_asset
from app.modules.assets.service.imports import WHEN_READ_ONLY as IMPORTS_READ_ONLY
from app.modules.assets.service.imports import run_asset_imports
from app.modules.assets.service.labels import on_label_requested
from app.modules.assets.service.licence_expiry import WHEN_READ_ONLY as LICENCE_EXPIRY_READ_ONLY
from app.modules.assets.service.licence_expiry import expiry_sweep as licence_expiry_sweep
from app.modules.assets.service.licence_files import LICENCE_DOCUMENTS
from app.modules.assets.service.licence_receiving import (
    PoLicences,
    ReceivedLicence,
    licences_for_po,
    receive_licences,
)
from app.modules.assets.service.linked import (
    VISIBLE_IDS_MAX,
    LinkedRecord,
    LinkedRecords,
    on_asset_link_changed,
    register_linked_records,
    unregister_linked_records,
)
from app.modules.assets.service.loans import WHEN_READ_ONLY as NOTICES_READ_ONLY
from app.modules.assets.service.loans import loan_sweep, on_loan_guard
from app.modules.assets.service.ownership import OWNER_SITE_CHANGED
from app.modules.assets.service.realtime import CHANNELS, ROUTES
from app.modules.assets.service.refs import (
    AssetRef,
    asset_refs,
    assets_of,
    can_see,
    contract_items,
    email_includes_assets,
)
from app.modules.assets.service.scans import CLEANUP_WHEN_READ_ONLY as SCAN_CLEANUP_READ_ONLY
from app.modules.assets.service.scans import OVERDUE_WHEN_READ_ONLY as OVERDUE_SCANS_READ_ONLY
from app.modules.assets.service.scans import overdue_sweep, record_scan, scan_cleanup_sweep
from app.modules.assets.service.software import SoftwareTitleRef, software_title_refs
from app.modules.assets.service.sync_source import (
    SyncedAsset,
    SyncFieldKind,
    sync_assets,
    sync_count,
    sync_page,
    syncable_fields,
)
from app.modules.assets.service.sync_source import (
    check_filter as check_sync_filter,
)
from app.modules.assets.service.sync_source import (
    filter_fields as sync_filter_fields,
)
from app.modules.assets.service.ticket_access import (
    TicketRequesters,
    register_ticket_requesters,
    unregister_ticket_requesters,
)
from app.modules.assets.service.valuations import WHEN_READ_ONLY as VALUATIONS_READ_ONLY
from app.modules.assets.service.valuations import valuation_sweep
from app.modules.assets.service.views import LIST_SPECS
from app.modules.organization import register_cost_centre_usage
from app.modules.procurement import (
    register_asset_receiver,
    register_consumable_receiver,
    register_item_resolver,
    register_licence_receiver,
    register_vendor_usage,
)
from app.shared.events import ConsumerSpec
from app.shared.files.ports import register_owner_access, unregister_owner_access
from app.shared.list_settings import register_list
from app.shared.schedules import ScheduleSpec
from app.shared.tenants import Keep

FEATURE = "assets"
_NOT_OWN: tuple[Scope, ...] = ("all", "site", "group")

# Moved here from identity_access's reserved list (WP-049a). The system roles' grants of
# assets.view and assets.manage stay where they are (identity_access/domain/permissions.py).
# Reinstating a retired asset (Appendix A: "retired → in stock (permission)") and the catalogue
# are for admins and custom roles until the product owner says otherwise.
PERMISSIONS = (
    PermissionSpec(VIEW, FEATURE, ALL_SCOPES),
    PermissionSpec(MANAGE, FEATURE, _NOT_OWN),
    # D-185: the trash is its own right, the asset manager's by default (0202 copies it to every
    # role that held assets.manage, so nobody lost it); never vendor support.
    PermissionSpec(DELETE, FEATURE, _NOT_OWN, defaults=(("asset_manager", "all"),)),
    PermissionSpec(REINSTATE, FEATURE, _NOT_OWN),
    # Changing a disposed asset (REQ-AST-017 AC3): admins only by default (coordinator, 2026-11-06).
    PermissionSpec(EDIT_DISPOSED, FEATURE, _NOT_OWN),
    PermissionSpec(CONFIGURE, FEATURE),
    # Costs, depreciation and book value (WP-049b s2, REQ-AST-036/037): the asset manager's and
    # the administrators' (coordinator, 2026-11-11); custom roles may add it. One scope: it
    # shows the money of the assets its holder may see anyway (assets.view's scope decides).
    PermissionSpec(VIEW_FINANCIALS, FEATURE, defaults=(("asset_manager", "all"),)),
    # The software catalogue (WP-065 L1; REQ-SAM-001..004): technicians read it; asset managers
    # keep titles and suites; manufacturers, categories and types are the admins' (and any role
    # they give it to). Vendor support never holds any of them (support_access.py).
    PermissionSpec(
        software.VIEW,
        FEATURE,
        defaults=(("technician", "all"), ("asset_manager", "all")),
    ),
    PermissionSpec(software.MANAGE, FEATURE, defaults=(("asset_manager", "all"),)),
    PermissionSpec(software.CONFIGURE, FEATURE),
    # WP-065 L2 (REQ-SAM-011): seeing licence keys in clear, audited each time. The asset
    # manager's and the administrators'; never vendor support (support_access.py).
    PermissionSpec(licences.REVEAL, FEATURE, defaults=(("asset_manager", "all"),)),
)

# Assets name vendors: a vendor they still name cannot be deleted (procurement asks).
register_vendor_usage(assets_naming_vendor)
# D-257: a data-wipe record by a vendor's service names it too.
register_vendor_usage(disposal_wipes.wipes_naming_vendor)
# WP-065 L3: procurement's receiving makes licences here (it can't import assets: a cycle).
register_licence_receiver(licence_receiving.receive_from_po)
# WP-065 (0277): received asset lines make assets; consumable lines raise the stock.
register_asset_receiver(goods_receiving.receive_assets)
register_consumable_receiver(goods_receiving.receive_stock)
# WP-065 B7 (D-231): a cost centre an asset names can't be removed (organization asks here).
register_cost_centre_usage(asset_cost_centre_count)
# WP-065 L2: a cost centre a software licence names can't be removed either.
register_cost_centre_usage(licences.cost_centre_count_of)
# The assets a contract covers, resolved here (WP-054; procurement never reads asset tables).
register_item_resolver("asset", contract_items)
# Assets in the reports library, with their states, product types and products named (lane C's
# P6 review): at import, so the consumers worker that runs report exports has them too.
reporting.register()
stock_reporting.register()  # VMQA-87: consumable stock levels in the reports library
projection.register()  # assets joinable in other modules' reports (ADR-056)
access_criteria.register()  # what fine-grained access rules may narrow assets to (ADR-053)
# Assets, consumables and vendors on the shared import core (ADR-061 §9, target-first).
import_target.register()


async def _startup(app: FastAPI) -> None:
    del app
    register_owner_access(FILE_ACCESS)
    register_owner_access(LICENCE_DOCUMENTS)


async def _shutdown(app: FastAPI) -> None:
    del app
    unregister_owner_access(FILE_ACCESS.owner_types)
    unregister_owner_access(LICENCE_DOCUMENTS.owner_types)


module = ModuleSpec(
    name="assets",
    # The catalogue first: its fixed paths (/assets/states ...) must match before /assets/{id}.
    # Stock and bookings (WP-049b) before the record too: /assets/consumables is not an ID.
    # WP-049b s3's fixed paths (/assets/audits, /assets/labels, /assets/overdue-rule) too, and
    # S4b's (/assets/bulk-jobs, /assets/merges, /assets/imports).
    routers=[
        router,
        stock_router,
        audits_router,
        labels_router,
        financials_router,
        batch_router,
        # WP-065 B9: /assets/settings/disposal-approval is not an asset ID (before the record).
        disposal_requests_router,
        disposal_wipes_router,  # D-257: /assets/{id}/disposal-wipe
        records_router,
        software_router,  # /software/... (WP-065 L1): its own prefix
        licences_router,  # /software/licences, /software/licence-types (WP-065 L2)
        installations_router,  # installations and allocations (WP-065 L4)
        compliance_router,  # compliance and downgrade rights (WP-065 L5)
    ],
    events=EVENTS,
    feature=FEATURE,
    permissions=PERMISSIONS,
    channels=CHANNELS,
    realtime=ROUTES,
    # Only IT assets that are not disposed use a slot of the plan's limit (D-141).
    usage_counters={"assets": count_managed_assets},
    # A person's site changed: assets that follow their owner move too (REQ-AST-018 AC2).
    # Label PDFs are built here, never in the request (REQ-AST-039; the worker image renders).
    consumers=[
        OWNER_SITE_CHANGED,
        ConsumerSpec(
            name="assets__labels",
            event_types=("assets.label.requested",),
            handler=on_label_requested,
            ack_wait_seconds=600,
            when_read_only=Keep("D-201: output someone asked for, like exports"),
        ),
        # WP-065 B9 (D-232): the approvers' decision comes back as work_items' event, by its
        # type string (assets never import work_items), and moves the disposal request, once
        # per round.
        ConsumerSpec(
            name="assets__disposal_approvals",
            event_types=(disposal_requests.DECIDED,),
            handler=disposal_requests.on_decided,
            when_read_only=Keep("D-201: consistency, the request follows an approver's decision"),
        ),
        # REQ-AST-045: a work item raised with an asset adds a line to the asset's history.
        ConsumerSpec(
            name="assets__raised_from",
            event_types=("work_items.asset_link.changed",),
            handler=on_asset_link_changed,
            when_read_only=Keep("D-201: consistency, the asset's history"),
        ),
    ],
    # Loan due and overdue, and warranty notices (REQ-AST-059), claimed once per tenant.
    schedules=[
        ScheduleSpec("assets__notices", 60, loan_sweep, when_read_only=NOTICES_READ_ONLY),
        # Book values move with time (REQ-AST-037): each asset is valued once a day for reports;
        # hourly, so a day is never missed (each run values only what is not valued today).
        ScheduleSpec(
            "assets__valuations", 3600, valuation_sweep, when_read_only=VALUATIONS_READ_ONLY
        ),
        # Scan history past its retention, once a day (REQ-AST-054 AC2): the only hard delete.
        ScheduleSpec(
            "assets__scan_cleanup", 86400, scan_cleanup_sweep, when_read_only=SCAN_CLEANUP_READ_ONLY
        ),
        # The overdue-scan rule (REQ-AST-056), hourly: each run acts only on what is newly due.
        ScheduleSpec(
            "assets__overdue_scans", 3600, overdue_sweep, when_read_only=OVERDUE_SCANS_READ_ONLY
        ),
        # WP-049b S4b: bulk jobs (REQ-AST-051) and imports (053), as work items' and people's.
        ScheduleSpec(
            "assets__bulk_jobs", 5, run_asset_bulk_jobs, when_read_only=BULK_JOBS_READ_ONLY
        ),
        ScheduleSpec("assets__imports", 5, run_asset_imports, when_read_only=IMPORTS_READ_ONLY),
        # WP-065 L6 (REQ-SAM-019): licence expiry reminders, hourly so each tenant's midnight
        # is caught in its own time zone (as contract renewals).
        ScheduleSpec(
            "assets__licence_expiry",
            3600,
            licence_expiry_sweep,
            when_read_only=LICENCE_EXPIRY_READ_ONLY,
        ),
    ],
    on_startup=[_startup],
    on_shutdown=[_shutdown],
)

# GDPR erasure (ADR-052 S1b): asset notes in the mentions report, at import, for the workers too.
erasure_mentions.register()
# GDPR erasure (ADR-052 §4): assets' two ports and what a person still holds, at import too.
person_data.register()
type_tree.register()  # custom fields scoped to a product type subtree (0175)
# WP-065 L6: licence expiry reminders through the notification engine (at import, workers too).
licence_notifications.register()
# Disposal certificates (REQ-AST-017): at import, for the workers too; startup registers again
# after a shutdown (tests start and stop the app), as knowledge does.
register_owner_access(FILE_ACCESS)
# WP-065 item 24: a software licence's agreement and terms, likewise.
register_owner_access(LICENCE_DOCUMENTS)
# An asset on loan is not disposed of (REQ-AST-017 AC1).
register_disposal_guard(on_loan_guard)
# WP-065 B9 (D-232): disposal requests are a money kind of the approvals engine (never
# self-approved), with their inbox summary; registered with the engine whenever work_items
# registers it (procurement's port, as for purchase orders).
disposal_requests.register()
# Acknowledgements notify through the engine (REQ-AST-023): at import, for the workers too.
notifications.register()
# Each person's columns, saved views and favourites of the asset list (WP-049b s4a,
# REQ-AST-047) live in the shared list-settings store.
for _list in LIST_SPECS:
    register_list(_list)

__all__ = [
    "HANDED_OVER",
    "VISIBLE_IDS_MAX",
    "AssetHandover",
    "AssetRef",
    "DraftPurchaseRequests",
    "LinkedRecord",
    "LinkedRecords",
    # WP-065 L3: procurement's receiving makes licences; its order page lists them.
    "PoLicences",
    "ReceivedLicence",
    "ScanFailure",
    "ScanResult",
    "ScanSource",
    "ScanType",
    "SoftwareTitleRef",
    "SyncFieldKind",
    "SyncedAsset",
    "TicketRequesters",
    "asset_refs",
    "assets_of",
    "can_see",
    "check_sync_filter",
    "email_includes_assets",
    "handover_asset",
    "licences_for_po",
    "module",
    "owners_of",
    "receive_licences",
    "record_scan",
    "register_disposal_guard",
    "register_draft_purchase_requests",
    "register_linked_records",
    "register_ticket_requesters",
    "software_title_refs",
    "sync_assets",
    "sync_count",
    "sync_filter_fields",
    "sync_page",
    "syncable_fields",
    "type_holds_data",
    "unregister_disposal_guard",
    "unregister_draft_purchase_requests",
    "unregister_linked_records",
    "unregister_ticket_requesters",
]
