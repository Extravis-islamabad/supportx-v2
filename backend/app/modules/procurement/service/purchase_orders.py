"""Purchase orders (WP-065 B1; parity 07 PUR-005..008).

Tenant-wide rights in V1, kept apart from contracts and (B3) receiving:
- `purchase_orders.view` reads them; `.create` raises one; `.edit` changes a draft and its lines,
  submits, withdraws, marks it ordered and closes it; `.cancel` cancels it (with a reason);
  `.delete` moves a draft or canceled order to the trash and restores it.
- D-164: `purchase_orders.view_costs` is the one right for money on an order: unit costs, line
  totals, subtotal, tax and total. Without it they are withheld on read (absent, never 0),
  refused on write (403) and never filtered or sorted on. The history never holds an amount.
- An order names a live, active vendor, a requester (the creator by default), and optionally the
  contract it buys under (a live one with the same vendor), a delivery site and a needed-by date.
  Money is in the row's `currency`, the tenant's base currency (one until REQ-PUR-019).
- PO-PRODUCT-CHECK: a line's new or changed product is checked when it is saved, by the check
  its kind registered (receivers.py; assets'), so a wrong one is refused before ordering, not
  only at receiving (`purchase_order_product_unknown`); a service line names no product.
- Only a draft changes. Submitting asks for approval; with no approval stages for the order
  (B2 adds them through the approval port, ADR-060) it is approved at once, as a system step.

Every save keeps field history and writes its event to the outbox in the same transaction;
changes need the version read (If-Match). Other modules read lines and contracts through the
ports at the end (`purchase_order_lines`, `contract_refs`; rule e).
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from sqlalchemy import Select, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.core.errors import Conflict, FieldError, NotFound, PermissionDenied, ValidationFailed
from app.modules.identity_access import Subject, user_names
from app.modules.organization import (
    base_currency,
    cost_centre_problem,
    cost_centre_refs,
    existing_unit_ids,
    find_cost_centre,
    site_names,
)
from app.modules.procurement.domain import purchase_orders as rules
from app.modules.procurement.domain.purchase_orders import (
    Line,
    LineProduct,
    PoAction,
    PoLineKind,
    PoStatus,
)
from app.modules.procurement.events import PurchaseOrderChange, PurchaseOrderChanged
from app.modules.procurement.infra.models import (
    Contract,
    PurchaseOrder,
    PurchaseOrderLine,
    Vendor,
)
from app.modules.procurement.service import contracts as contract_service
from app.modules.procurement.service import po_approvals, po_settings
from app.modules.procurement.service.receivers import ProductKind, product_check
from app.modules.procurement.service.vendors import vendor_problem
from app.shared.api.filters import FieldType, FilterField, ResourceFields
from app.shared.domain import InvalidTransition
from app.shared.events import record_event
from app.shared.history import Change, ChangeKind, Source, record_changes
from app.shared.history.conflicts import stale_version
from app.shared.ids import new_id

VIEW = "purchase_orders.view"
CREATE = "purchase_orders.create"
EDIT = "purchase_orders.edit"
CANCEL = "purchase_orders.cancel"
DELETE = "purchase_orders.delete"
VIEW_COSTS = "purchase_orders.view_costs"
MONEY_FIELDS = frozenset({"total"})  # the list's money filter and sort
LINE_MONEY = frozenset({"unit_cost"})
RECORD_TYPE = "purchase_order"
PORT_BATCH = 1_000  # the ports read this many IDs per query; any number is answered
SITES_VIEW = "sites.view"
ACTION_RIGHT = {
    PoAction.SUBMIT: EDIT,
    PoAction.WITHDRAW: EDIT,
    PoAction.REOPEN: EDIT,
    PoAction.MARK_ORDERED: EDIT,
    PoAction.CLOSE: EDIT,
    PoAction.CANCEL: CANCEL,
}
# A draft or a canceled order may go to the trash; one that was approved is a financial record.
TRASHABLE = frozenset({PoStatus.DRAFT, PoStatus.CANCELED})

PO_FIELDS = ResourceFields(
    name="purchase_orders",
    fields={
        "title": FilterField(PurchaseOrder.title, FieldType.STRING, sortable=True),
        "display_id": FilterField(PurchaseOrder.display_id, FieldType.STRING, sortable=True),
        "status": FilterField(PurchaseOrder.status, FieldType.STRING),
        "vendor_id": FilterField(PurchaseOrder.vendor_id, FieldType.UUID),
        "contract_id": FilterField(PurchaseOrder.contract_id, FieldType.UUID),
        "requester_id": FilterField(PurchaseOrder.requester_id, FieldType.UUID),
        "deliver_site_id": FilterField(PurchaseOrder.deliver_site_id, FieldType.UUID),
        "cost_centre": FilterField(PurchaseOrder.cost_centre, FieldType.STRING, sortable=True),
        "cost_centre_id": FilterField(PurchaseOrder.cost_centre_id, FieldType.UUID),  # 0271
        "needed_by": FilterField(PurchaseOrder.needed_by, FieldType.DATE, sortable=True),
        "total": FilterField(PurchaseOrder.total, FieldType.DECIMAL, sortable=True),
        "updated_at": FilterField(PurchaseOrder.updated_at, FieldType.DATETIME, sortable=True),
        "created_at": FilterField(PurchaseOrder.created_at, FieldType.DATETIME, sortable=True),
    },
    id_column=PurchaseOrder.id,
    default_sort=("-updated_at",),
)


class PoView(StrEnum):
    """The built-in views: `all` leaves out the trash."""

    ALL = "all"
    MINE = "mine"  # raised by me
    OPEN = "open"  # not closed or canceled
    WAITING_FOR_APPROVAL = "waiting_for_approval"
    TO_RECEIVE = "to_receive"  # ordered, not all in
    CLOSED = "closed"
    TRASH = "trash"


# --- helpers -----------------------------------------------------------------------------------


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


def _require(subject: Subject, permission: str) -> None:
    if not subject.holds(permission):
        raise PermissionDenied(params={"permission": permission})


def may_see_cost(subject: Subject) -> bool:
    """Whether the reader may see and set an order's money (D-164)."""
    return subject.holds(VIEW_COSTS)


def money_withheld(subject: Subject) -> frozenset[str]:
    """The fields a reader may not filter or sort on (the list's `exclude_for`)."""
    return frozenset() if may_see_cost(subject) else MONEY_FIELDS


def _require_cost_right(subject: Subject, values: Mapping[str, Any]) -> None:
    """A unit cost sent (even null) without the right is refused (403), never dropped (D-164)."""
    if LINE_MONEY & set(values):
        _require(subject, VIEW_COSTS)


def _error(field_name: str, code: str, **params: Any) -> FieldError:  # noqa: ANN401 - label params
    return FieldError(
        field=f"body.{field_name}", code=code, message_key=f"errors.field.{code}", params=params
    )


def _refuse(errors: list[FieldError]) -> None:
    if errors:
        raise ValidationFailed(errors=errors)


def _history(value: Any) -> Any:  # noqa: ANN401 - a JSON-ready value for the history
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


# --- reading -----------------------------------------------------------------------------------


def rows(subject: Subject, view: PoView) -> Select[PurchaseOrder]:
    """The orders of one built-in view."""
    _require(subject, DELETE if view == PoView.TRASH else VIEW)
    live = PurchaseOrder.deleted_at.is_(None)
    if view == PoView.TRASH:
        return select(PurchaseOrder).where(PurchaseOrder.deleted_at.is_not(None))
    statement = select(PurchaseOrder).where(live)
    match view:
        case PoView.MINE:
            statement = statement.where(PurchaseOrder.requester_id == subject.user_id)
        case PoView.OPEN:
            statement = statement.where(
                PurchaseOrder.status.not_in([PoStatus.CLOSED, PoStatus.CANCELED])
            )
        case PoView.WAITING_FOR_APPROVAL:
            statement = statement.where(PurchaseOrder.status == PoStatus.PENDING_APPROVAL)
        case PoView.TO_RECEIVE:
            statement = statement.where(PurchaseOrder.status.in_(list(rules.RECEIVABLE)))
        case PoView.CLOSED:
            statement = statement.where(
                PurchaseOrder.status.in_([PoStatus.CLOSED, PoStatus.CANCELED])
            )
        case PoView.ALL:
            pass
    return statement


async def get_order(
    session: AsyncSession, subject: Subject, order_id: uuid.UUID, *, trashed: bool = False
) -> PurchaseOrder:
    """One order (404 when it is not there, or in the trash unless asked for)."""
    _require(subject, DELETE if trashed else VIEW)
    deleted = (
        PurchaseOrder.deleted_at.is_not(None) if trashed else PurchaseOrder.deleted_at.is_(None)
    )
    row = await session.scalar(select(PurchaseOrder).where(PurchaseOrder.id == order_id, deleted))
    if row is None:
        raise NotFound(code="purchase_order_not_found")
    return row


async def lines_of(session: AsyncSession, order_id: uuid.UUID) -> list[PurchaseOrderLine]:
    """An order's lines in their order (at most LINES_MAX, so never paged)."""
    found = await session.scalars(
        select(PurchaseOrderLine)
        .where(PurchaseOrderLine.purchase_order_id == order_id)
        .order_by(PurchaseOrderLine.position, PurchaseOrderLine.id)
    )
    return list(found)


def _domain_lines(lines: Sequence[PurchaseOrderLine]) -> list[Line]:
    return [Line(ln.quantity, ln.unit_cost, ln.received_quantity) for ln in lines]


@dataclass(frozen=True)
class ActionState:
    """One action as the screen shows it: allowed, or why not (a code the UI labels)."""

    action: str
    allowed: bool
    reason: str | None = None


async def action_states(
    session: AsyncSession, subject: Subject, row: PurchaseOrder
) -> list[ActionState]:
    """Every action in its fixed order, allowed or with the reason it is not."""
    lines = _domain_lines(await lines_of(session, row.id))
    states: list[ActionState] = []
    for action in rules.MACHINE.actions:
        problems: list[str] = []
        if action == PoAction.SUBMIT:
            vendor_active = await vendor_problem(session, row.vendor_id) is None
            problems = rules.submit_problems(lines, vendor_active=vendor_active)
        elif action == PoAction.CANCEL:
            problems = rules.cancel_problems(row.status, lines)
        if not subject.holds(ACTION_RIGHT[PoAction(action)]):
            states.append(ActionState(action, allowed=False, reason="no_permission"))
        elif action not in rules.MACHINE.actions_from(row.status):
            states.append(ActionState(action, allowed=False, reason="not_from_status"))
        elif problems:
            states.append(ActionState(action, allowed=False, reason=problems[0]))
        else:
            states.append(ActionState(action, allowed=True))
    return states


@dataclass(frozen=True)
class RefName:
    """How one reference reads: its label, or why it has none (never an ID)."""

    label: str | None = None
    restricted: bool = False
    gone: bool = False


async def names_for(
    session: AsyncSession, subject: Subject, rows_: Sequence[PurchaseOrder]
) -> dict[str, RefName]:
    """{referenced id: how it reads}: requesters, vendors, contracts and sites, one query each.

    A contract is named only for a reader holding contracts.view, a site only for one holding
    sites.view; otherwise `restricted`.
    """
    out: dict[str, RefName] = {}
    people = {str(r.requester_id) for r in rows_}
    vendors = {r.vendor_id for r in rows_}
    contracts = {r.contract_id for r in rows_ if r.contract_id is not None}
    sites = {r.deliver_site_id for r in rows_ if r.deliver_site_id is not None}
    if people:
        named = await user_names(session, sorted(people))
        out |= {p: RefName(label=named[p]) if p in named else RefName(gone=True) for p in people}
    if vendors:
        found = dict(
            (await session.execute(select(Vendor.id, Vendor.name).where(Vendor.id.in_(vendors))))
            .tuples()
            .all()
        )
        out |= {
            str(v): RefName(label=found[v]) if v in found else RefName(gone=True) for v in vendors
        }
    if contracts:
        if not subject.holds(contract_service.VIEW):
            out |= {str(c): RefName(restricted=True) for c in contracts}
        else:
            found_c = {
                cid: f"{display} {name}"
                for cid, display, name in (
                    await session.execute(
                        select(Contract.id, Contract.display_id, Contract.name).where(
                            Contract.id.in_(contracts), Contract.deleted_at.is_(None)
                        )
                    )
                )
                .tuples()
                .all()
            }
            out |= {
                str(c): RefName(label=found_c[c]) if c in found_c else RefName(gone=True)
                for c in contracts
            }
    if sites:
        if not subject.holds(SITES_VIEW):
            out |= {str(s): RefName(restricted=True) for s in sites}
        else:
            named_sites = await site_names(session, sorted(sites))
            out |= {
                str(s): RefName(label=named_sites[s]) if s in named_sites else RefName(gone=True)
                for s in sites
            }
    return out


# --- writing -----------------------------------------------------------------------------------

_IDS = ("vendor_id", "contract_id", "requester_id", "deliver_site_id", "cost_centre_id")
# WP-065 B7 (0271): the cost centre's ID never reaches history; its code beside it says which
# (rule d, as assets' UNRECORDED).
UNRECORDED = frozenset({"cost_centre_id"})
_REQUIRED = ("title", "vendor_id", "requester_id")


@dataclass
class _Cleaned:
    values: dict[str, Any] = field(default_factory=dict)
    errors: list[FieldError] = field(default_factory=list)


def _text(out: _Cleaned, key: str, value: Any, limit: int) -> None:  # noqa: ANN401 - any JSON
    text = " ".join(str(value).split()) if value is not None else ""
    if len(text) > limit:
        out.errors.append(_error(key, "value_too_long", max=limit))
    else:
        out.values[key] = text or None


def _clean(values: Mapping[str, Any]) -> _Cleaned:  # noqa: C901, PLR0912 - one check per field
    """Types and lengths of the order's fields sent (the database checks the same again)."""
    out = _Cleaned()
    for key, value in values.items():
        if key == "title":
            _text(out, "title", value, rules.TITLE_MAX)
            if out.values.get("title") is None and not out.errors:
                out.errors.append(_error("title", "required"))
        elif key == "cost_centre":
            _text(out, key, value, rules.COST_CENTRE_MAX)
        elif key == "deliver_note":
            _text(out, key, value, rules.DELIVER_NOTE_MAX)
        elif key == "notes":
            text = (value or "").strip() or None
            if text is not None and len(text) > rules.TEXT_MAX:
                out.errors.append(_error(key, "value_too_long", max=rules.TEXT_MAX))
            else:
                out.values[key] = text
        elif key == "needed_by":
            out.values[key] = value
        elif key == "tax_rate":
            if value is None:
                out.values[key] = None
                continue
            try:
                rate = Decimal(str(value)).quantize(rules.CENT)
            except InvalidOperation:
                out.errors.append(_error(key, "invalid_number"))
                continue
            if not Decimal(0) <= rate <= rules.TAX_RATE_MAX:
                out.errors.append(_error(key, "out_of_range"))
            else:
                out.values[key] = rate
        elif key in _IDS:
            out.values[key] = value
    return out


def _clean_line(values: Mapping[str, Any], prefix: str) -> _Cleaned:  # noqa: C901, PLR0912 - one per field
    """A line's fields; errors name the line (`lines.2.quantity`)."""
    out = _Cleaned()
    for key, value in values.items():
        name = f"{prefix}{key}"
        if key == "kind":
            if value not in {k.value for k in PoLineKind}:
                out.errors.append(_error(name, "unknown_value"))
            else:
                out.values[key] = value
        elif key == "item_text":
            text = " ".join(str(value or "").split())
            if not 1 <= len(text) <= rules.ITEM_TEXT_MAX:
                out.errors.append(_error(name, "value_too_long", max=rules.ITEM_TEXT_MAX))
            else:
                out.values[key] = text
        elif key == "quantity":
            if not isinstance(value, int) or not 1 <= value <= rules.QUANTITY_MAX:
                out.errors.append(_error(name, "out_of_range"))
            else:
                out.values[key] = value
        elif key == "unit_cost":
            if value is None:
                out.values[key] = None
                continue
            try:
                cost = Decimal(str(value)).quantize(rules.CENT)
            except InvalidOperation:
                out.errors.append(_error(name, "invalid_number"))
                continue
            if cost < 0 or cost >= rules.COST_MAX:
                out.errors.append(_error(name, "out_of_range"))
            else:
                out.values[key] = cost
        elif key == "product_id":
            out.values[key] = value
    return out


async def _cost_centre_errors(  # noqa: PLR0911 - one answer per way a cost centre is named
    session: AsyncSession, values: dict[str, Any], current: PurchaseOrder | None
) -> list[FieldError]:
    """The cost centre (organization's, D-231), checked, with its ID and code both kept.

    By ID from the picker, or by code or name from an older client or the API; an unknown text
    is refused, never made into a cost centre on the fly. The order's current centre may stay
    even when retired; a new one must be active.
    """
    kept = None if current is None else current.cost_centre_id
    if "cost_centre_id" in values:
        chosen = values["cost_centre_id"]
        if chosen is None:
            values["cost_centre"] = None
            return []
        problem = await cost_centre_problem(session, chosen, current=kept)
        if problem is not None:
            return [_error("cost_centre_id", problem)]
        values["cost_centre"] = (await cost_centre_refs(session, [chosen]))[chosen].code
        return []
    if "cost_centre" not in values:
        return []
    if values["cost_centre"] is None:
        values["cost_centre_id"] = None
        return []
    found = await find_cost_centre(session, values["cost_centre"])
    if found is None:
        return [_error("cost_centre", "cost_centre_unknown")]
    if not found.is_active and found.id != kept:
        return [_error("cost_centre", "cost_centre_inactive")]
    values["cost_centre_id"], values["cost_centre"] = found.id, found.code
    return []


async def _check_refs(
    session: AsyncSession, values: dict[str, Any], current: PurchaseOrder | None
) -> list[FieldError]:
    """What the fields point at exists and may be used; a contract is the vendor's own."""
    errors: list[FieldError] = await _cost_centre_errors(session, values, current)
    if "vendor_id" in values:
        problem = await vendor_problem(
            session, values["vendor_id"], current=None if current is None else current.vendor_id
        )
        if problem is not None:
            errors.append(_error("vendor_id", problem))
    if "requester_id" in values and (
        current is None or values["requester_id"] != current.requester_id
    ):
        person = str(values["requester_id"])
        if person not in await user_names(session, [person]):
            errors.append(_error("requester_id", "unknown_value"))
    vendor = values.get("vendor_id", None if current is None else current.vendor_id)
    contract_id = values.get("contract_id", None if current is None else current.contract_id)
    if contract_id is not None and ("contract_id" in values or "vendor_id" in values):
        found = (
            await session.execute(
                select(Contract.vendor_id, Contract.status).where(
                    Contract.id == contract_id, Contract.deleted_at.is_(None)
                )
            )
        ).one_or_none()
        if found is None or found.status == "canceled":
            errors.append(_error("contract_id", "unknown_value"))
        elif found.vendor_id != vendor:
            errors.append(_error("contract_id", "purchase_order_contract_vendor"))
    site = values.get("deliver_site_id")
    if site is not None and site not in await existing_unit_ids(session, "site", [site]):
        errors.append(_error("deliver_site_id", "unknown_value"))
    return errors


_KIND: dict[str, ChangeKind] = {
    "created": "created",
    "updated": "updated",
    "status_changed": "status",
    "deleted": "deleted",
    "restored": "restored",
    "lines_changed": "child_changed",
}


async def _saved(  # noqa: PLR0913 - one save: what, who, the changes, how, why, where from
    session: AsyncSession,
    subject: Subject | None,
    row: PurchaseOrder,
    changes: list[Change],
    *,
    action: PurchaseOrderChange,
    source: Source,
    reason: str | None = None,
) -> None:
    if action != "created":
        row.version += 1
    row.updated_by = None if subject is None else subject.user_id
    await session.flush()
    await session.refresh(row)  # the database's timestamps
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=row.id,
        version=row.version,
        kind=_KIND[action],
        changes=[c for c in changes if c.field not in UNRECORDED],
        source=source,
        reason=reason,
    )
    await record_event(
        session,
        PurchaseOrderChanged(
            purchase_order_id=row.id,
            action=action,
            status=row.status,
            changed_fields=sorted({c.field for c in changes}),
        ),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )


async def _locked(
    session: AsyncSession, order_id: uuid.UUID, *, trashed: bool = False
) -> PurchaseOrder:
    deleted = (
        PurchaseOrder.deleted_at.is_not(None) if trashed else PurchaseOrder.deleted_at.is_(None)
    )
    row = await session.scalar(
        select(PurchaseOrder).where(PurchaseOrder.id == order_id, deleted).with_for_update()
    )
    if row is None:
        raise NotFound(code="purchase_order_not_found")
    return row


async def _fresh(session: AsyncSession, row: PurchaseOrder, expected_version: int) -> None:
    if row.version != expected_version:
        raise await stale_version(
            session,
            row,
            expected_version=expected_version,
            record_type=RECORD_TYPE,
            record_id=row.id,
        )


def _editable(row: PurchaseOrder) -> None:
    if row.status not in rules.EDITABLE:
        raise Conflict(code="purchase_order_not_editable", params={"status": row.status})


async def _retotal(session: AsyncSession, row: PurchaseOrder) -> None:
    """Keep the order's stored totals in step with its lines and tax rate."""
    found = rules.totals(_domain_lines(await lines_of(session, row.id)), row.tax_rate)
    row.subtotal, row.tax_amount, row.total = found.subtotal, found.tax, found.total


def _line_errors(cleaned: _Cleaned, prefix: str, *, creating: bool) -> list[FieldError]:
    errors = list(cleaned.errors)
    if creating:
        for required in ("kind", "item_text", "quantity"):
            if cleaned.values.get(required) is None and not any(
                e.field == f"body.{prefix}{required}" for e in errors
            ):
                errors.append(_error(f"{prefix}{required}", "required"))
    return errors


_PRODUCT_KINDS: dict[PoLineKind, ProductKind] = {
    PoLineKind.ASSET: "asset",
    PoLineKind.CONSUMABLE: "consumable",
    PoLineKind.SOFTWARE: "software",
}


def _line_product(values: Mapping[str, Any], line: PurchaseOrderLine | None) -> LineProduct:
    """The line's kind and product after the save: what was sent, else what the line has."""
    kind = values.get("kind", None if line is None else line.kind)
    product = values.get("product_id", None if line is None else line.product_id)
    return LineProduct(PoLineKind(kind), product)


def _saved_product(line: PurchaseOrderLine) -> LineProduct:
    return LineProduct(PoLineKind(line.kind), line.product_id)


async def _product_errors(
    session: AsyncSession,
    subject: Subject,
    lines: Sequence[tuple[str, LineProduct, LineProduct | None]],
) -> list[FieldError]:
    """PO-PRODUCT-CHECK: each new or changed product may be ordered on its line's kind.

    `lines` holds (field prefix, the line after the save, the line as saved or None). Each
    kind's registered check (receivers.py) runs once per save with every product to check,
    PORT_BATCH IDs per call; a kind with none registered is not checked (receiving still is).
    An unchanged product stays, even if since hidden or retired (vendor_problem's `current`).
    """
    errors: list[FieldError] = []
    picks: list[tuple[str, LineProduct]] = []
    for prefix, after, current in lines:
        if rules.service_names_product(after, current):
            errors.append(_error(f"{prefix}product_id", "purchase_order_service_no_product"))
        pick = rules.product_to_check(after, current)
        if pick is not None:
            picks.append((prefix, pick))
    usable: dict[PoLineKind, set[uuid.UUID]] = {}
    for kind, ids in rules.products_by_kind(p for _, p in picks).items():
        check = product_check(_PRODUCT_KINDS[kind])
        if check is None:
            continue
        found = usable.setdefault(kind, set())
        for batch in _batches(ids):
            found |= await check(session, subject, batch)
    errors += [
        _error(f"{prefix}product_id", "purchase_order_product_unknown")
        for prefix, pick in picks
        if pick.kind in usable and pick.product_id not in usable[pick.kind]
    ]
    return errors


async def create_order(
    session: AsyncSession,
    subject: Subject,
    values: Mapping[str, Any],
    *,
    lines: Sequence[Mapping[str, Any]] = (),
    source: Source,
) -> PurchaseOrder:
    """A new draft order (purchase_orders.create), with its first lines if sent."""
    _require(subject, CREATE)
    for line in lines:
        _require_cost_right(subject, line)
    if len(lines) > rules.LINES_MAX:
        _refuse([_error("lines", "too_many", max=rules.LINES_MAX)])
    cleaned = _clean(values)
    data = {"requester_id": subject.user_id, **cleaned.values}
    errors = cleaned.errors
    for required in _REQUIRED:
        if data.get(required) is None and not any(e.field == f"body.{required}" for e in errors):
            errors.append(_error(required, "required"))
    line_values: list[dict[str, Any]] = []
    for index, line in enumerate(lines):
        cleaned_line = _clean_line(line, f"lines.{index}.")
        errors += _line_errors(cleaned_line, f"lines.{index}.", creating=True)
        line_values.append(cleaned_line.values)
    if not errors:
        errors += await _check_refs(session, data, None)
        errors += await _product_errors(
            session,
            subject,
            [(f"lines.{i}.", _line_product(v, None), None) for i, v in enumerate(line_values)],
        )
    _refuse(errors)
    row = PurchaseOrder(
        id=new_id(),
        tenant_id=_tenant(session),
        display_id=await po_settings.next_po_number(session),  # the tenant's format (D-234)
        status=PoStatus.DRAFT,
        currency=await base_currency(session),
        created_by=subject.user_id,
        **data,
    )
    session.add(row)
    await session.flush()
    for position, line in enumerate(line_values):
        session.add(_new_line(session, row, position, line))
    await session.flush()
    await _retotal(session, row)
    changes = [Change(k, None, _history(v)) for k, v in data.items() if v is not None]
    changes += [Change("lines", None, len(line_values))] if line_values else []
    await _saved(session, subject, row, changes, action="created", source=source)
    return row


def _new_line(
    session: AsyncSession, row: PurchaseOrder, position: int, values: Mapping[str, Any]
) -> PurchaseOrderLine:
    return PurchaseOrderLine(
        tenant_id=_tenant(session),
        id=new_id(),
        purchase_order_id=row.id,
        position=position,
        received_quantity=0,
        **values,
    )


async def update_order(  # noqa: PLR0913 - the If-Match and the source
    session: AsyncSession,
    subject: Subject,
    order_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    expected_version: int,
    source: Source,
) -> PurchaseOrder:
    """Change a draft's fields sent (purchase_orders.edit)."""
    _require(subject, EDIT)
    row = await _locked(session, order_id)
    await _fresh(session, row, expected_version)
    _editable(row)
    cleaned = _clean(values)
    errors = cleaned.errors
    for required in _REQUIRED:
        if required in cleaned.values and cleaned.values[required] is None:
            errors.append(_error(required, "required"))
    if not errors:
        errors += await _check_refs(session, cleaned.values, row)
    _refuse(errors)
    changes: list[Change] = []
    for name, value in cleaned.values.items():
        if getattr(row, name) != value:
            changes.append(Change(name, _history(getattr(row, name)), _history(value)))
            setattr(row, name, value)
    if changes:
        await _retotal(session, row)
        await _saved(session, subject, row, changes, action="updated", source=source)
    return row


async def _line_locked(
    session: AsyncSession, row: PurchaseOrder, line_id: uuid.UUID
) -> PurchaseOrderLine:
    line = await session.scalar(
        select(PurchaseOrderLine).where(
            PurchaseOrderLine.id == line_id, PurchaseOrderLine.purchase_order_id == row.id
        )
    )
    if line is None:
        raise NotFound(code="purchase_order_line_not_found")
    return line


async def add_line(  # noqa: PLR0913 - the order, the line, the If-Match and the source
    session: AsyncSession,
    subject: Subject,
    order_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    expected_version: int,
    source: Source,
) -> PurchaseOrder:
    """A line on a draft (purchase_orders.edit; a unit cost needs view_costs)."""
    _require(subject, EDIT)
    _require_cost_right(subject, values)
    row = await _locked(session, order_id)
    await _fresh(session, row, expected_version)
    _editable(row)
    cleaned = _clean_line(values, "")
    _refuse(_line_errors(cleaned, "", creating=True))
    _refuse(
        await _product_errors(session, subject, [("", _line_product(cleaned.values, None), None)])
    )
    count = int(
        await session.scalar(
            select(func.count()).where(PurchaseOrderLine.purchase_order_id == row.id)
        )
        or 0
    )
    if count >= rules.LINES_MAX:
        _refuse([_error("lines", "too_many", max=rules.LINES_MAX)])
    last = await session.scalar(
        select(func.max(PurchaseOrderLine.position)).where(
            PurchaseOrderLine.purchase_order_id == row.id
        )
    )
    session.add(_new_line(session, row, 0 if last is None else last + 1, cleaned.values))
    await session.flush()
    await _retotal(session, row)
    added = cleaned.values["item_text"]
    changes = [Change("lines", count, count + 1), Change("line_added", None, added)]
    await _saved(session, subject, row, changes, action="lines_changed", source=source)
    return row


async def update_line(  # noqa: PLR0913 - the order, the line, the If-Match and the source
    session: AsyncSession,
    subject: Subject,
    order_id: uuid.UUID,
    line_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    expected_version: int,
    source: Source,
) -> PurchaseOrder:
    """Change a draft's line (purchase_orders.edit). Amounts never reach the history."""
    _require(subject, EDIT)
    _require_cost_right(subject, values)
    row = await _locked(session, order_id)
    await _fresh(session, row, expected_version)
    _editable(row)
    line = await _line_locked(session, row, line_id)
    cleaned = _clean_line(values, "")
    errors = _line_errors(cleaned, "", creating=False)
    for required in ("kind", "item_text", "quantity"):
        if required in values and values[required] is None:
            errors.append(_error(required, "required"))
    _refuse(errors)
    after = _line_product(cleaned.values, line)
    _refuse(await _product_errors(session, subject, [("", after, _saved_product(line))]))
    changes: list[Change] = []
    for name, value in cleaned.values.items():
        if getattr(line, name) == value:
            continue
        if name in LINE_MONEY:
            # D-164: that it changed, never what it was or is.
            changes.append(Change(f"line.{name}", line.item_text, line.item_text))
        else:
            changes.append(Change(f"line.{name}", _history(getattr(line, name)), _history(value)))
        setattr(line, name, value)
    if changes:
        await session.flush()
        await _retotal(session, row)
        await _saved(session, subject, row, changes, action="lines_changed", source=source)
    return row


async def remove_line(  # noqa: PLR0913 - the order, the line, the If-Match and the source
    session: AsyncSession,
    subject: Subject,
    order_id: uuid.UUID,
    line_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> PurchaseOrder:
    """Take a line off a draft (purchase_orders.edit)."""
    _require(subject, EDIT)
    row = await _locked(session, order_id)
    await _fresh(session, row, expected_version)
    _editable(row)
    line = await _line_locked(session, row, line_id)
    count = int(
        await session.scalar(
            select(func.count()).where(PurchaseOrderLine.purchase_order_id == row.id)
        )
        or 0
    )
    text = line.item_text
    await session.execute(delete(PurchaseOrderLine).where(PurchaseOrderLine.id == line.id))
    await _retotal(session, row)
    changes = [Change("lines", count, count - 1), Change("line_removed", text, None)]
    await _saved(session, subject, row, changes, action="lines_changed", source=source)
    return row


async def act(  # noqa: PLR0913 - the action, its reason, the If-Match and the source
    session: AsyncSession,
    subject: Subject,
    order_id: uuid.UUID,
    action: PoAction,
    *,
    reason: str | None,
    expected_version: int,
    source: Source,
) -> PurchaseOrder:
    """Submit, withdraw, mark ordered, close (purchase_orders.edit) or cancel (.cancel)."""
    _require(subject, ACTION_RIGHT[action])
    row = await _locked(session, order_id)
    await _fresh(session, row, expected_version)
    reason = (reason or "").strip() or None
    if reason is not None and (
        action not in rules.REASON_ACTIONS or len(reason) > rules.REASON_MAX
    ):
        code = "value_too_long" if action in rules.REASON_ACTIONS else "not_allowed"
        _refuse([_error("reason", code)])
    if reason is None and action in rules.REASON_REQUIRED:
        _refuse([_error("reason", "required")])
    try:
        target = rules.MACHINE.apply(row.status, action)
    except InvalidTransition as exc:
        raise Conflict(
            code="purchase_order_action_not_allowed",
            params={"action": action, "status": row.status},
        ) from exc
    lines = _domain_lines(await lines_of(session, row.id))
    problems: list[str] = []
    if action == PoAction.SUBMIT:
        vendor_active = await vendor_problem(session, row.vendor_id) is None
        problems = rules.submit_problems(lines, vendor_active=vendor_active)
    elif action == PoAction.CANCEL:
        problems = rules.cancel_problems(row.status, lines)
    if problems:
        raise Conflict(code="purchase_order_action_refused", params={"reason": problems[0]})
    # B2: route BEFORE moving, so an order the limits can't route is refused unchanged.
    plan = (
        await po_approvals.plan_for(session, row, subject.user_id)
        if action == PoAction.SUBMIT
        else None
    )
    was_pending = row.status == PoStatus.PENDING_APPROVAL
    await _move(session, subject, row, target, source=source, reason=reason)
    if action == PoAction.SUBMIT:
        if plan is None:
            # No band for this order: approved at once, recorded as the system's step.
            await _move(session, None, row, PoStatus.APPROVED, source="system")
        else:
            await po_approvals.request(session, subject, row, plan)  # a new round each submit
    elif was_pending and action in (PoAction.WITHDRAW, PoAction.CANCEL):
        await po_approvals.cancel(session, subject, row)  # its open approval ends
    return row


async def move_by_system(session: AsyncSession, row: PurchaseOrder, target: str) -> None:
    """The approvers' decision (B2: the engine's event), recorded as the system's step."""
    await _move(session, None, row, target, source="system")


async def _move(  # noqa: PLR0913 - the order, who, where to, how and why
    session: AsyncSession,
    subject: Subject | None,
    row: PurchaseOrder,
    target: str,
    *,
    source: Source,
    reason: str | None = None,
) -> None:
    before = row.status
    row.status = target
    row.status_changed_at = datetime.now(UTC)
    await _saved(
        session,
        subject,
        row,
        [Change("status", before, target)],
        action="status_changed",
        source=source,
        reason=reason,
    )


async def delete_order(
    session: AsyncSession,
    subject: Subject,
    order_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> None:
    """To the trash (purchase_orders.delete): a draft or a canceled order only."""
    _require(subject, DELETE)
    row = await _locked(session, order_id)
    await _fresh(session, row, expected_version)
    if row.status not in TRASHABLE:
        raise Conflict(code="purchase_order_not_deletable", params={"status": row.status})
    row.deleted_at = datetime.now(UTC)
    deleted = Change("deleted", old=False, new=True)
    await _saved(session, subject, row, [deleted], action="deleted", source=source)


async def restore_order(
    session: AsyncSession,
    subject: Subject,
    order_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> PurchaseOrder:
    """Back from the trash (purchase_orders.delete)."""
    _require(subject, DELETE)
    row = await _locked(session, order_id, trashed=True)
    await _fresh(session, row, expected_version)
    row.deleted_at = None
    restored = Change("deleted", old=True, new=False)
    await _saved(session, subject, row, [restored], action="restored", source=source)
    return row


async def order_count_of(session: AsyncSession, vendor_id: uuid.UUID) -> int:
    """How many live orders name a vendor (it can't be deleted while any do)."""
    count = await session.scalar(
        select(func.count()).where(
            PurchaseOrder.vendor_id == vendor_id, PurchaseOrder.deleted_at.is_(None)
        )
    )
    return int(count or 0)


async def cost_centre_order_count(session: AsyncSession, cost_centre_id: uuid.UUID) -> int:
    """How many live orders name a cost centre (organization can't delete it while any do)."""
    count = await session.scalar(
        select(func.count()).where(
            PurchaseOrder.cost_centre_id == cost_centre_id, PurchaseOrder.deleted_at.is_(None)
        )
    )
    return int(count or 0)


# --- ports for other modules (rule e; lane A's assets and licences) -----------------------------


def _batches(ids: list[uuid.UUID]) -> list[list[uuid.UUID]]:
    return [ids[i : i + PORT_BATCH] for i in range(0, len(ids), PORT_BATCH)]


@dataclass(frozen=True, slots=True)
class PoLineRef:
    """A purchase order line as another module may show it.

    `unit_cost` is None without purchase_orders.view_costs (D-164); everything but `id` is None
    when the line is `gone` or `restricted` (the reader may not read orders).
    """

    id: uuid.UUID
    purchase_order_id: uuid.UUID | None = None
    purchase_order_display_id: str | None = None
    item_text: str | None = None
    kind: str | None = None
    # The catalogue product, or for a software line its software title (lane A's L1), by ID.
    product_id: uuid.UUID | None = None
    quantity: int | None = None
    received_quantity: int | None = None
    unit_cost: Decimal | None = None
    currency: str | None = None
    status: str | None = None
    vendor_id: uuid.UUID | None = None
    restricted: bool = False
    gone: bool = False


async def purchase_order_lines(
    session: AsyncSession, subject: Subject, ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, PoLineRef]:
    """{line id: the line}, for every ID asked (unknown or trashed orders' lines are `gone`).

    Any number of IDs, read PORT_BATCH at a time.
    """
    wanted = list(dict.fromkeys(ids))
    if not wanted:
        return {}
    if not subject.holds(VIEW):
        return {i: PoLineRef(i, restricted=True) for i in wanted}
    cost = may_see_cost(subject)
    found: list[tuple[PurchaseOrderLine, PurchaseOrder]] = []
    for batch in _batches(wanted):
        found += (
            (
                await session.execute(
                    select(PurchaseOrderLine, PurchaseOrder)
                    .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.purchase_order_id)
                    .where(PurchaseOrderLine.id.in_(batch), PurchaseOrder.deleted_at.is_(None))
                )
            )
            .tuples()
            .all()
        )
    out = {
        line.id: PoLineRef(
            id=line.id,
            purchase_order_id=order.id,
            purchase_order_display_id=order.display_id,
            item_text=line.item_text,
            kind=line.kind,
            product_id=line.product_id,
            quantity=line.quantity,
            received_quantity=line.received_quantity,
            unit_cost=line.unit_cost if cost else None,
            currency=order.currency,
            status=order.status,
            vendor_id=order.vendor_id,
        )
        for line, order in found
    }
    return {i: out.get(i, PoLineRef(i, gone=True)) for i in wanted}


@dataclass(frozen=True, slots=True)
class ContractRef:
    """A contract as another module may show it (never its cost)."""

    id: uuid.UUID
    display_id: str | None = None
    name: str | None = None
    vendor_id: uuid.UUID | None = None
    starts_on: date | None = None
    ends_on: date | None = None
    status: str | None = None
    restricted: bool = False
    gone: bool = False


async def contract_refs(
    session: AsyncSession, subject: Subject, ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, ContractRef]:
    """{contract id: the contract}, for every ID asked (unknown or trashed ones are `gone`).

    Any number of IDs, read PORT_BATCH at a time.
    """
    wanted = list(dict.fromkeys(ids))
    if not wanted:
        return {}
    if not subject.holds(contract_service.VIEW):
        return {i: ContractRef(i, restricted=True) for i in wanted}
    found: list[Contract] = []
    for batch in _batches(wanted):
        found += await session.scalars(
            select(Contract).where(Contract.id.in_(batch), Contract.deleted_at.is_(None))
        )
    out = {
        c.id: ContractRef(
            id=c.id,
            display_id=c.display_id,
            name=c.name,
            vendor_id=c.vendor_id,
            starts_on=c.starts_on,
            ends_on=c.ends_on,
            status=c.status,
        )
        for c in found
    }
    return {i: out.get(i, ContractRef(i, gone=True)) for i in wanted}
