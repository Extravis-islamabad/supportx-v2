"""Procurement module (architecture.md §2.11, §6.1; parity 07 §29-32): vendors and contracts.

WP-049a session 2 brought vendors as first-class records (REQ-PUR-001). WP-054 S1 adds contracts
(REQ-CON-001..005, 011, 012, 015), with no ADR (the approved WP-049 and WP-054 plans). WP-065 B1
adds purchase orders (PUR-005..008). Licensed with the `procurement` feature.

Public interface for other modules:
- vendors: `vendor_problem` (may a record name this vendor), `vendor_names` (display),
  `register_vendor_usage` (a module whose records name vendors says how many do, so a vendor in
  use cannot be deleted); the import calls `create_vendor`, `update_vendor`, `find_vendor`,
  `find_vendor_id`, `find_vendors`, and the permissions `VENDORS_CREATE`, `VENDORS_MANAGE`;
- contracts: `register_item_resolver(kind, resolver)` (assets and cmdb resolve the IDs a
  contract covers, rule e) and `CoveredItem`, the shape a resolver returns;
- purchase orders: `purchase_order_lines(session, subject, ids)` → {id: PoLineRef} (a line's
  order, item, quantities, unit cost for view_costs holders only, status, vendor; restricted or
  gone) and `contract_refs(session, subject, ids)` → {id: ContractRef} (display ID, name,
  vendor, dates, status; never the cost), for assets' licences and receiving (lane A);
- vendor scorecards (WP-065 B8): `register_incident_counts` (work_items' incident counts by
  group, with `IncidentTally`, the shape procurement reads) and `register_vendor_assets` (assets'
  live assets per vendor), registered at those modules' import.
"""

from fastapi import FastAPI

from app.core.authorization import PermissionSpec
from app.core.modules import ModuleSpec
from app.modules.organization import register_cost_centre_usage
from app.modules.procurement.api.approval_limit_routes import router as approval_limit_router
from app.modules.procurement.api.contract_line_routes import router as contract_line_router
from app.modules.procurement.api.contract_routes import router as contract_router
from app.modules.procurement.api.invoice_routes import router as invoice_router
from app.modules.procurement.api.po_routes import router as po_router
from app.modules.procurement.api.receipt_routes import router as receipt_router
from app.modules.procurement.api.routes import router
from app.modules.procurement.api.scorecard_routes import router as scorecard_router
from app.modules.procurement.api.settings_routes import router as settings_router
from app.modules.procurement.events import EVENTS
from app.modules.procurement.service import contract_lines as contract_line_service
from app.modules.procurement.service import contracts as contract_service
from app.modules.procurement.service import (
    invoice_notifications,
    person_data,
    po_approvals,
    po_settings,
)
from app.modules.procurement.service import invoices as invoice_service
from app.modules.procurement.service import notifications as contract_notifications
from app.modules.procurement.service import purchase_orders as po_service
from app.modules.procurement.service import receiving as receiving_service
from app.modules.procurement.service import scorecards as scorecard_service
from app.modules.procurement.service.approvals_port import (
    ApprovalEngine,
    ApprovalRequestSubject,
    ApprovalRound,
    ApprovalRoundRow,
    ApprovalStagePlan,
    ApprovalSummaryOut,
    SummariesPort,
    SummaryLineOut,
    register_approval_engine,
)
from app.modules.procurement.service.contract_files import CONTRACT_DOCUMENTS
from app.modules.procurement.service.contracts import WHEN_READ_ONLY as EXPIRY_READ_ONLY
from app.modules.procurement.service.contracts import (
    CoveredItem,
    contract_count_of,
    expiry_sweep,
    register_item_resolver,
    unregister_item_resolver,
)
from app.modules.procurement.service.invoice_files import INVOICE_FILES
from app.modules.procurement.service.purchase_orders import (
    ContractRef,
    PoLineRef,
    contract_refs,
    cost_centre_order_count,
    order_count_of,
    purchase_order_lines,
)
from app.modules.procurement.service.realtime import CHANNELS, ROUTES
from app.modules.procurement.service.receivers import (
    AssetReceipt,
    AssetReceiver,
    AssetRef,
    ConsumableReceipt,
    ConsumableReceiver,
    ConsumableRef,
    LicenceReceipt,
    LicenceReceiver,
    LicenceRef,
    asset_receiver,
    consumable_receiver,
    licence_receiver,
    register_asset_receiver,
    register_consumable_receiver,
    register_licence_receiver,
)
from app.modules.procurement.service.scorecard_ports import (
    IncidentTally,
    register_incident_counts,
    register_vendor_assets,
)
from app.modules.procurement.service.ticket_times_port import (
    TicketTimes,
    TicketTimesForContracts,
    register_ticket_times,
)
from app.modules.procurement.service.vendors import (
    CREATE,
    MANAGE,
    VIEW,
    VendorRef,
    create_vendor,
    find_vendor,
    find_vendor_id,
    find_vendors,
    register_vendor_usage,
    update_vendor,
    vendor_names,
    vendor_problem,
    vendor_refs,
    vendor_report_names,
)
from app.modules.procurement.service.work_port import register_contract_work
from app.shared.events import ConsumerSpec
from app.shared.files.ports import register_owner_access, unregister_owner_access
from app.shared.reporting import register_names
from app.shared.schedules import ScheduleSpec
from app.shared.tenants import Keep, PausedCategory, Skip

FEATURE = "procurement"

# Technicians see vendors and contracts (asset forms show and pick them, the asset and CI pages
# show their contracts); adding and changing them is for admins and the roles they make, until
# the product owner says otherwise.
PERMISSIONS = (
    PermissionSpec(VIEW, FEATURE, defaults=(("technician", "all"),)),
    PermissionSpec(CREATE, FEATURE),
    PermissionSpec(MANAGE, FEATURE),
    PermissionSpec(contract_service.VIEW, FEATURE, defaults=(("technician", "all"),)),
    PermissionSpec(contract_service.CREATE, FEATURE),
    PermissionSpec(contract_service.EDIT, FEATURE),
    PermissionSpec(contract_service.CANCEL, FEATURE),
    PermissionSpec(contract_service.DELETE, FEATURE),
    # REQ-CON-002: the contract types (add, rename, colour, retire, remove).
    PermissionSpec(contract_service.CONFIGURE, FEATURE),
    # D-164: a contract's cost (admins and the roles they make; no built-in role holds it).
    PermissionSpec(contract_service.VIEW_COSTS, FEATURE),
    # WP-065 B1: purchasing, apart from contracts and (B3) receiving. Admins and the roles they
    # make, until the product owner says otherwise; the money right (D-164) on no built-in role.
    PermissionSpec(po_service.VIEW, FEATURE),
    PermissionSpec(po_service.CREATE, FEATURE),
    PermissionSpec(po_service.EDIT, FEATURE),
    PermissionSpec(po_service.CANCEL, FEATURE),
    PermissionSpec(po_service.DELETE, FEATURE),
    PermissionSpec(po_service.VIEW_COSTS, FEATURE),
    # D-234: the purchase order number format (admins, and any role they give it to).
    PermissionSpec(po_settings.CONFIGURE, FEATURE),
    # WP-065 B3: receiving goods, apart from buying (a store-keeper may hold it alone). Admins
    # and the roles they make; who approved an order may not receive it (receive_separation).
    PermissionSpec(receiving_service.RECEIVE, FEATURE),
    # WP-065 B5: accepting or disputing a flagged invoice (finance; interim until Haider's 24 Dec
    # answer). Admins and the roles they make; never the one who entered the invoice.
    PermissionSpec(invoice_service.MATCH, FEATURE),
)

# B2: purchase orders are a money kind of the approvals engine (never self-approved), with their
# inbox summary; registered with the engine whenever work_items registers it.
po_approvals.register()
# Vendor names in report files (assets group by vendor): at import, for the consumers worker too.
register_names("vendor", vendor_report_names)
# A vendor named on a live contract cannot be deleted (vendors.delete counts every module's).
register_vendor_usage(contract_count_of)
register_vendor_usage(order_count_of)
# WP-065 B7 (0271): a cost centre a live order names cannot be deleted (only retired).
register_cost_centre_usage(cost_centre_order_count)
# ADR-052 §4: an erased person's contracts pass to their successor.
person_data.register()
# WP-065 B4: renewal reminders and renewals through the notification engine (at import, for the
# workers too).
contract_notifications.register()
# WP-065 item 44: a contract's documents, through the files service. At import, for the workers
# too; startup registers again after a shutdown (tests start and stop the app), as assets does.
register_owner_access(CONTRACT_DOCUMENTS)
# WP-065 B5: payment reminders through the same engine (never a second sender).
invoice_notifications.register()
# WP-065 B5: an invoice's files through the shared files service (at import, for the workers;
# again at startup, after any test that unregistered it).
register_owner_access(INVOICE_FILES)


async def _startup(app: FastAPI) -> None:
    del app
    register_owner_access(CONTRACT_DOCUMENTS)
    register_owner_access(INVOICE_FILES)


async def _shutdown(app: FastAPI) -> None:
    del app
    unregister_owner_access(CONTRACT_DOCUMENTS.owner_types)
    unregister_owner_access(INVOICE_FILES.owner_types)


module = ModuleSpec(
    name="procurement",
    # receipt_router and invoice_router before po_router: their fixed paths (".../receipts",
    # ".../invoices") must win over the orders' generic POST ".../{action}" (first match wins).
    routers=[
        router,
        contract_line_router,  # before contract_router: ".../lines" over its POST ".../{action}"
        contract_router,
        receipt_router,
        invoice_router,
        po_router,
        settings_router,
        approval_limit_router,
        scorecard_router,
    ],
    events=EVENTS,
    feature=FEATURE,
    permissions=PERMISSIONS,
    channels=CHANNELS,
    realtime=ROUTES,
    # B2 (ADR-060 §3): the approvers' decision comes back as work_items' event, by its type
    # string (procurement never imports work_items), and moves the order, once per round.
    consumers=[
        # WP-065 B6 (REQ-CON-009 AC2): a worklog on linked work may bring a contract line to its
        # alert; work_items' event by its type string (procurement never imports its events).
        ConsumerSpec(
            name="procurement__contract_entitlements",
            event_types=(contract_line_service.PART_CHANGED,),
            handler=contract_line_service.on_part_changed,
            when_read_only=Skip(PausedCategory.AUTOMATIONS),
        ),
        ConsumerSpec(
            name="procurement__po_approvals",
            event_types=(po_approvals.DECIDED,),
            handler=po_approvals.on_decided,
            when_read_only=Keep("D-201: consistency, the order follows an approver's decision"),
        ),
    ],
    on_startup=[_startup],
    on_shutdown=[_shutdown],
    schedules=[
        # REQ-CON-003 AC1: hourly, so each tenant's midnight is caught in its own time zone.
        ScheduleSpec(
            "procurement__contract_expiry", 3600, expiry_sweep, when_read_only=EXPIRY_READ_ONLY
        ),
        # WP-065 B5 (PUR-011 AC2): payment reminders, hourly so each tenant's day is caught.
        ScheduleSpec(
            "procurement__invoice_reminders",
            3600,
            invoice_service.reminder_sweep,
            when_read_only=invoice_service.WHEN_READ_ONLY,
        ),
        # WP-065 B8 (D-229): vendor scorecards, hourly so each tenant's first run after its own
        # midnight recomputes them (once a day; the handler decides whether it is due).
        ScheduleSpec(
            "procurement__vendor_scorecards",
            3600,
            scorecard_service.scorecard_sweep,
            when_read_only=scorecard_service.WHEN_READ_ONLY,
        ),
    ],
)

VENDORS_CREATE = CREATE
VENDORS_MANAGE = MANAGE

__all__ = [
    "VENDORS_CREATE",
    "VENDORS_MANAGE",
    "ApprovalEngine",
    "ApprovalRequestSubject",
    "ApprovalRound",
    "ApprovalRoundRow",
    "ApprovalStagePlan",
    "ApprovalSummaryOut",
    "AssetReceipt",
    "AssetReceiver",
    "AssetRef",
    "ConsumableReceipt",
    "ConsumableReceiver",
    "ConsumableRef",
    "ContractRef",
    "CoveredItem",
    "IncidentTally",
    # WP-065 L3: a received software line becomes licences in assets (registered there).
    "LicenceReceipt",
    "LicenceReceiver",
    "LicenceRef",
    "PoLineRef",
    "SummariesPort",
    "SummaryLineOut",
    "TicketTimes",
    "TicketTimesForContracts",
    "VendorRef",
    "asset_receiver",
    "consumable_receiver",
    "contract_refs",
    "create_vendor",
    "find_vendor",
    "find_vendor_id",
    "find_vendors",
    "licence_receiver",
    "module",
    "purchase_order_lines",
    "register_approval_engine",
    "register_asset_receiver",
    "register_consumable_receiver",
    "register_contract_work",
    "register_incident_counts",
    "register_item_resolver",
    "register_licence_receiver",
    "register_ticket_times",
    "register_vendor_assets",
    "register_vendor_usage",
    "unregister_item_resolver",
    "update_vendor",
    "vendor_names",
    "vendor_problem",
    "vendor_refs",
]
