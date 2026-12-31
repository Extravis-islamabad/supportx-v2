"""Contracts (WP-054 S1; REQ-CON-001..005, 011, 012, 015; parity 07 §32).

Tenant-wide rights in V1 (a contract's sites are information, not a scope):
- `contracts.view` reads them; `.create` adds one; `.edit` changes it, activates a draft and
  changes what it covers; `.cancel` cancels it (with a reason); `.delete` moves it to the trash
  and restores it. (Keeping the contract types comes with its screens, and with a right of its own
  then.) Every check is here, on the
  server; a role with view only can't cancel, and the API refuses it (REQ-CON-015 AC1).
- A contract names a live, active vendor (an inactive one stays on the contracts that have it:
  REQ-PUR-001 AC2), a type, an owner who can read contracts (the creator by default), and a term:
  fixed (an end after its start) or open ended (REQ-CON-001 AC1). Its cost is in the row's
  `currency`, the tenant's base currency (one currency until REQ-PUR-019; the coordinator, Q2).
- Statuses move only by actions or the daily expiry (`expire_due`: an active fixed-term contract
  becomes expired the day after its end date, at midnight in the tenant's time zone, with a
  history entry marked automatic: REQ-CON-003 AC1).
- What a contract covers (assets and CIs; licences with WP-052) is kept by ID only (rule e). The
  modules that own them resolve each ID through `register_item_resolver`: only items the person
  may see are added, and a gone or hidden item is shown as such, never named.

Every save keeps field history and writes its event to the outbox in the same transaction;
changes need the version read (If-Match).
"""

import re
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, tzinfo
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any, Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import Select, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import SESSION_TENANT_KEY, Database
from app.core.errors import Conflict, FieldError, NotFound, PermissionDenied, ValidationFailed
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules.identity_access import Subject, user_names
from app.modules.organization import base_currency, existing_unit_ids, regional_defaults
from app.modules.procurement.domain import contract_sla as sla_rules
from app.modules.procurement.domain import contracts as rules
from app.modules.procurement.domain.contracts import (
    ContractAction,
    ContractItemKind,
    ContractStatus,
    ContractTerm,
    Period,
)
from app.modules.procurement.events import (
    ContractChange,
    ContractChanged,
    ContractRenewalDue,
    ContractTypeChange,
    ContractTypeChanged,
)
from app.modules.procurement.infra.models import (
    Contract,
    ContractItem,
    ContractReminder,
    ContractType,
)
from app.modules.procurement.service.vendors import vendor_problem
from app.shared.api.filters import FieldType, FilterField, ResourceFields
from app.shared.db.display_ids import next_display_id
from app.shared.domain import InvalidTransition
from app.shared.erasure import ERASED_ON_REQUEST
from app.shared.events import record_event
from app.shared.history import Change, ChangeKind, Source, record_changes
from app.shared.history.conflicts import stale_version
from app.shared.ids import new_id
from app.shared.richtext import is_blank, sanitize_html
from app.shared.tenants import PausedCategory, Skip, each_tenant

log = get_logger(__name__)

VIEW = "contracts.view"
CREATE = "contracts.create"
EDIT = "contracts.edit"
CANCEL = "contracts.cancel"
DELETE = "contracts.delete"
# REQ-CON-002: admins keep the contract types (add, rename, colour, order, retire, remove).
CONFIGURE = "contracts.configure"
# D-164 item 1: a contract's cost is money on a record, so it has its own right (admin side by
# default); without it the cost is withheld on read, refused on write and never filtered on.
VIEW_COSTS = "contracts.view_costs"
MONEY_FIELDS = frozenset({"cost"})
RECORD_TYPE = "contract"
SWEEP_BATCH = 500  # the hourly sweeps read this many contracts at a time, until none are left
ITEMS_PER_CALL = 1_000  # bulk ≤ 1,000 (§10); a larger set arrives in batches
PAGE_DEFAULT, PAGE_MAX = 25, 100
# Each tenant's built-in types, made the first time its contracts are used (labels by code).
BUILT_IN_TYPES = ("warranty", "maintenance", "support", "lease", "rental", "software", "other")
ACTION_RIGHT = {ContractAction.ACTIVATE: EDIT, ContractAction.CANCEL: CANCEL}

CONTRACT_FIELDS = ResourceFields(
    name="contracts",
    fields={
        "name": FilterField(Contract.name, FieldType.STRING, sortable=True),
        "display_id": FilterField(Contract.display_id, FieldType.STRING, sortable=True),
        "status": FilterField(Contract.status, FieldType.STRING),
        "term": FilterField(Contract.term, FieldType.STRING),
        "type_id": FilterField(Contract.type_id, FieldType.UUID),
        "vendor_id": FilterField(Contract.vendor_id, FieldType.UUID),
        "owner_id": FilterField(Contract.owner_id, FieldType.UUID),
        "parent_id": FilterField(Contract.parent_id, FieldType.UUID),
        "starts_on": FilterField(Contract.starts_on, FieldType.DATE, sortable=True),
        "ends_on": FilterField(Contract.ends_on, FieldType.DATE, sortable=True),
        "cost": FilterField(Contract.cost, FieldType.DECIMAL, sortable=True),
        "updated_at": FilterField(Contract.updated_at, FieldType.DATETIME, sortable=True),
        "created_at": FilterField(Contract.created_at, FieldType.DATETIME, sortable=True),
    },
    id_column=Contract.id,
    default_sort=("-updated_at",),
)


class ContractView(StrEnum):
    """The built-in views (REQ-CON-003): `all` leaves out renewed periods and the trash."""

    ALL = "all"
    ACTIVE = "active"
    EXPIRING_SOON = "expiring_soon"
    EXPIRED = "expired"
    EXPIRED_RECENTLY = "expired_recently"  # expired in the last 7 days
    WITH_RENEWED = "with_renewed"
    TRASH = "trash"


# --- covered items: the owning modules resolve their own IDs (rule e) --------------------------


@dataclass(frozen=True, slots=True)
class CoveredItem:
    """An asset or CI as the contract shows it: never more (both None when gone or hidden)."""

    id: uuid.UUID
    label: str | None  # the asset's tag, the CI's display ID
    name: str | None
    gone: bool = False
    hidden: bool = False


ItemResolver = Callable[
    [AsyncSession, Subject, Sequence[uuid.UUID]], Awaitable[Mapping[uuid.UUID, CoveredItem]]
]
_RESOLVERS: dict[str, ItemResolver] = {}


def register_item_resolver(kind: str, resolver: ItemResolver) -> None:
    """Called once at import by the module that owns a kind of covered item (assets, cmdb)."""
    if kind not in {k.value for k in ContractItemKind}:
        msg = f"unknown contract item kind {kind!r}"
        raise ValueError(msg)
    _RESOLVERS[kind] = resolver


def unregister_item_resolver(kind: str) -> None:
    """Tests only."""
    _RESOLVERS.pop(kind, None)


class PermissionHolders(Protocol):
    """Who holds a permission (identity_access's policy service): the owner must read contracts."""

    async def user_holds(
        self, session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, permission: str
    ) -> bool:
        """Whether one user holds the permission."""
        ...


# --- helpers -----------------------------------------------------------------------------------


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


def _require(subject: Subject, permission: str) -> None:
    if not subject.holds(permission):
        raise PermissionDenied(params={"permission": permission})


def may_see_cost(subject: Subject) -> bool:
    """Whether the reader may see and set a contract's cost (D-164)."""
    return subject.holds(VIEW_COSTS)


def money_withheld(subject: Subject) -> frozenset[str]:
    """The fields a reader may not filter or sort on (the list's `exclude_for`)."""
    return frozenset() if may_see_cost(subject) else MONEY_FIELDS


def _require_cost_right(subject: Subject, values: Mapping[str, Any]) -> None:
    """A cost sent without the right is refused (403), never silently dropped (D-164)."""
    if MONEY_FIELDS & set(values):
        _require(subject, VIEW_COSTS)


def _error(field_name: str, code: str, **params: Any) -> FieldError:  # noqa: ANN401 - label params
    return FieldError(
        field=f"body.{field_name}", code=code, message_key=f"errors.field.{code}", params=params
    )


def _refuse(errors: list[FieldError]) -> None:
    if errors:
        raise ValidationFailed(errors=errors)


async def tenant_zone(session: AsyncSession) -> tzinfo:
    """The tenant's time zone (UTC when it set none, or an unknown one)."""
    name = (await regional_defaults(session, None)).time_zone
    if name:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):  # checked when saved; never fail a read
            return UTC
    return UTC


async def tenant_today(session: AsyncSession) -> date:
    """Today in the tenant's time zone (UTC when it set none)."""
    return datetime.now(await tenant_zone(session)).date()


async def ensure_types(session: AsyncSession) -> None:
    """The tenant's built-in types, once (a concurrent first use inserts nothing twice)."""
    if await session.scalar(select(ContractType.id).where(ContractType.built_in).limit(1)):
        return
    tenant = _tenant(session)
    for position, code in enumerate(BUILT_IN_TYPES):
        await session.execute(
            insert(ContractType)
            .values(
                id=new_id(),
                tenant_id=tenant,
                api_name=code,
                built_in=True,
                names={},
                position=position,
                colour=rules.BUILT_IN_COLOURS.get(code, "grey"),
            )
            .on_conflict_do_nothing(
                index_elements=["tenant_id", "api_name"],
                index_where=ContractType.deleted_at.is_(None),
            )
        )


# --- reading -----------------------------------------------------------------------------------


def rows(
    subject: Subject,
    view: ContractView,
    today: date,
    *,
    covers: tuple[str, uuid.UUID] | None = None,
) -> Select[Contract]:
    """The contracts of one built-in view (REQ-CON-003); `covers`: only those covering an item."""
    _require(subject, DELETE if view == ContractView.TRASH else VIEW)
    if view == ContractView.TRASH:
        statement = select(Contract).where(Contract.deleted_at.is_not(None))
    else:
        statement = select(Contract).where(Contract.deleted_at.is_(None))
    soon = today.toordinal() + rules.EXPIRING_SOON_DAYS
    match view:
        case ContractView.ALL:
            statement = statement.where(Contract.status != ContractStatus.RENEWED)
        case ContractView.ACTIVE:
            statement = statement.where(Contract.status == ContractStatus.ACTIVE)
        case ContractView.EXPIRING_SOON:
            statement = statement.where(
                Contract.status == ContractStatus.ACTIVE,
                Contract.term == ContractTerm.FIXED,
                Contract.ends_on >= today,
                Contract.ends_on <= date.fromordinal(soon),
            )
        case ContractView.EXPIRED:
            statement = statement.where(Contract.status == ContractStatus.EXPIRED)
        case ContractView.EXPIRED_RECENTLY:
            statement = statement.where(
                Contract.status == ContractStatus.EXPIRED,
                Contract.ends_on >= date.fromordinal(today.toordinal() - 8),
            )
        case ContractView.WITH_RENEWED | ContractView.TRASH:
            pass
    if covers is not None:
        kind, item_id = covers
        statement = statement.where(
            Contract.id.in_(
                select(ContractItem.contract_id).where(
                    ContractItem.kind == kind, ContractItem.item_id == item_id
                )
            )
        )
    return statement


async def get_contract(
    session: AsyncSession, subject: Subject, contract_id: uuid.UUID, *, trashed: bool = False
) -> Contract:
    """One contract (404 when it is not there, or in the trash unless asked for)."""
    _require(subject, DELETE if trashed else VIEW)
    deleted = Contract.deleted_at.is_not(None) if trashed else Contract.deleted_at.is_(None)
    row = await session.scalar(select(Contract).where(Contract.id == contract_id, deleted))
    if row is None:
        raise NotFound(code="contract_not_found")
    return row


async def list_types(session: AsyncSession, subject: Subject) -> list[ContractType]:
    """The live contract types, built-ins first, in their order."""
    _require(subject, VIEW)
    await ensure_types(session)
    found = await session.scalars(
        select(ContractType)
        .where(ContractType.deleted_at.is_(None))
        .order_by(ContractType.position, ContractType.api_name)
    )
    return list(found)


_API_NAME = re.compile(r"^[a-z][a-z0-9_]{1,62}$")


# --- types (REQ-CON-002) ---------------------------------------------------------------------

TYPE_FIELDS = ("names", "colour", "position", "is_active")


def _type_problems(
    values: Mapping[str, Any], *, creating: bool, built_in: bool
) -> list[FieldError]:
    """A type's fields: a code once, en/ar/ur names, a palette colour.

    English is needed for a tenant's own type; a built-in keeps its label, so its names never
    change.
    """
    errors: list[FieldError] = []
    if creating and not _API_NAME.fullmatch(str(values.get("api_name") or "")):
        errors.append(_error("api_name", "invalid_value"))
    if "names" in values:
        names = values["names"] or {}
        if built_in:
            errors.append(_error("names", "contract_type_built_in"))
        elif not isinstance(names, Mapping) or set(names) - set(rules.TYPE_LANGUAGES):
            errors.append(_error("names", "invalid_value"))
        elif not str(names.get("en") or "").strip():
            errors.append(_error("names", "required"))
        elif any(len(str(v)) > rules.NAME_MAX for v in names.values()):
            errors.append(_error("names", "contract_type_name_too_long", max=rules.NAME_MAX))
    elif creating:
        errors.append(_error("names", "required"))
    if "colour" in values and values["colour"] not in rules.TYPE_COLOURS:
        errors.append(_error("colour", "invalid_value"))
    return errors


async def _type_saved(
    session: AsyncSession, row: ContractType, action: ContractTypeChange, fields: list[str]
) -> None:
    await session.flush()
    await record_event(
        session,
        ContractTypeChanged(type_id=row.id, action=action, changed_fields=sorted(fields)),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )


async def create_type(
    session: AsyncSession, subject: Subject, values: Mapping[str, Any]
) -> ContractType:
    """A tenant's own contract type (contracts.configure)."""
    _require(subject, CONFIGURE)
    await ensure_types(session)
    _refuse(_type_problems(values, creating=True, built_in=False))
    api_name = str(values["api_name"])
    taken = await session.scalar(
        select(ContractType.id).where(
            ContractType.api_name == api_name, ContractType.deleted_at.is_(None)
        )
    )
    if taken is not None:
        raise Conflict(code="contract_type_exists", params={"api_name": api_name})
    names = {k: str(v).strip() for k, v in dict(values["names"]).items() if str(v).strip()}
    row = ContractType(
        id=new_id(),
        tenant_id=_tenant(session),
        api_name=api_name,
        built_in=False,
        names=names,
        colour=str(values.get("colour") or "grey"),
        position=int(values.get("position") or 100),
        is_active=True,
        created_by=subject.user_id,
        updated_by=subject.user_id,
    )
    session.add(row)
    await _type_saved(session, row, "created", ["api_name", "names", "colour", "position"])
    return row


async def _type_row(session: AsyncSession, type_id: uuid.UUID) -> ContractType:
    row = await session.scalar(
        select(ContractType)
        .where(ContractType.id == type_id, ContractType.deleted_at.is_(None))
        .with_for_update()
    )
    if row is None:
        raise NotFound(code="contract_type_not_found")
    return row


async def update_type(
    session: AsyncSession,
    subject: Subject,
    type_id: uuid.UUID,
    *,
    expected_version: int,
    changes: Mapping[str, Any],
) -> ContractType:
    """Rename (a tenant's own), recolour, reorder or retire a type (If-Match).

    A retired type stays on the contracts that have it and is refused for new ones (and for a
    change of type); bringing it back is the same switch.
    """
    _require(subject, CONFIGURE)
    row = await _type_row(session, type_id)
    if row.version != expected_version:
        raise Conflict(code="version_conflict", params={"current_version": row.version})
    wanted = {k: v for k, v in changes.items() if k in TYPE_FIELDS}
    if "names" in wanted and not row.built_in and wanted["names"] is not None:
        wanted["names"] = {
            k: str(v).strip() for k, v in dict(wanted["names"]).items() if str(v).strip()
        }
    _refuse(_type_problems(wanted, creating=False, built_in=row.built_in))
    changed = [k for k, v in wanted.items() if getattr(row, k) != v]
    if not changed:
        return row
    for name in changed:
        setattr(row, name, wanted[name])
    row.version += 1
    row.updated_by = subject.user_id
    await _type_saved(session, row, "updated", changed)
    return row


async def delete_type(
    session: AsyncSession, subject: Subject, type_id: uuid.UUID, *, expected_version: int
) -> None:
    """Remove a tenant's own type that no contract uses (REQ-CON-002 AC2), the trash's too."""
    _require(subject, CONFIGURE)
    row = await _type_row(session, type_id)
    if row.version != expected_version:
        raise Conflict(code="version_conflict", params={"current_version": row.version})
    if row.built_in:
        raise Conflict(code="contract_type_built_in", params={})
    used = await session.scalar(
        select(func.count()).select_from(Contract).where(Contract.type_id == row.id)
    )
    if used:
        raise Conflict(code="contract_type_in_use", params={"count": int(used)})
    row.deleted_at = datetime.now(UTC)
    row.version += 1
    row.updated_by = subject.user_id
    await _type_saved(session, row, "deleted", ["deleted_at"])


@dataclass(frozen=True)
class ActionState:
    """One action as the screen shows it: allowed, or why not (a code the UI labels)."""

    action: str
    allowed: bool
    reason: str | None = None


async def action_states(
    session: AsyncSession, subject: Subject, row: Contract
) -> list[ActionState]:
    """Every action in its fixed order, allowed or with the reason it is not."""
    states: list[ActionState] = []
    vendor_active = await vendor_problem(session, row.vendor_id) is None
    for action in rules.MACHINE.actions:
        if not subject.holds(ACTION_RIGHT[ContractAction(action)]):
            states.append(ActionState(action, allowed=False, reason="no_permission"))
        elif action not in rules.MACHINE.actions_from(row.status):
            states.append(ActionState(action, allowed=False, reason="not_from_status"))
        elif action == ContractAction.ACTIVATE and (
            problems := rules.activate_problems(_period(row), vendor_active=vendor_active)
        ):
            states.append(ActionState(action, allowed=False, reason=problems[0]))
        else:
            states.append(ActionState(action, allowed=True))
    return states


def _period(row: Contract) -> Period:
    return Period(term=row.term, starts_on=row.starts_on, ends_on=row.ends_on)


# --- writing -----------------------------------------------------------------------------------

_TEXT = {"support_details": rules.TEXT_MAX, "comments": rules.TEXT_MAX}
# Item 44 (0280): rich text, cleaned on the server before it is stored (never the raw HTML).
_RICH = ("terms", "clauses")
_IDS = ("type_id", "vendor_id", "owner_id", "parent_id")


@dataclass
class _Cleaned:
    values: dict[str, Any] = field(default_factory=dict)
    errors: list[FieldError] = field(default_factory=list)


def _clean(values: Mapping[str, Any]) -> _Cleaned:  # noqa: C901, PLR0912, PLR0915 - one check per field
    """Types and lengths of the fields sent (the database checks the same again)."""
    out = _Cleaned()
    for key, value in values.items():
        if key == "name":
            name = " ".join(str(value or "").split())
            if not 1 <= len(name) <= rules.NAME_MAX:
                out.errors.append(_error("name", "value_too_long", max=rules.NAME_MAX))
            else:
                out.values["name"] = name
        elif key == "term":
            if value not in {t.value for t in ContractTerm}:
                out.errors.append(_error("term", "unknown_value"))
            else:
                out.values["term"] = value
        elif key in {"starts_on", "ends_on"}:
            out.values[key] = value  # a date (pydantic) or None (ends_on)
        elif key == "cost":
            if value is None:
                out.values["cost"] = None
            else:
                try:
                    cost = Decimal(str(value)).quantize(Decimal("0.01"))
                except InvalidOperation:
                    out.errors.append(_error("cost", "invalid_number"))
                    continue
                if cost < 0 or cost >= rules.COST_MAX:
                    out.errors.append(_error("cost", "out_of_range"))
                else:
                    out.values["cost"] = cost
        elif key == "site_ids":
            ids = list(dict.fromkeys(value or []))
            if len(ids) > rules.SITES_MAX:
                out.errors.append(_error("site_ids", "too_many", max=rules.SITES_MAX))
            else:
                out.values["site_ids"] = ids
        elif key in _TEXT:
            text = (value or "").strip() or None
            if text is not None and len(text) > _TEXT[key]:
                out.errors.append(_error(key, "value_too_long", max=_TEXT[key]))
            else:
                out.values[key] = text
        elif key in _RICH:
            html = sanitize_html(str(value or ""))
            if is_blank(html):
                out.values[key] = None
            elif len(html) > rules.RICH_MAX:
                out.errors.append(_error(key, "value_too_long", max=rules.RICH_MAX))
            else:
                out.values[key] = html
        elif key in _IDS:
            out.values[key] = value
        elif key == "reminder_days":  # D-230: NULL keeps the default lead times
            if value is None:
                out.values[key] = None
            elif problems := rules.reminder_problems(list(value)):
                out.errors.append(_error(key, problems[0], max=rules.REMINDERS_MAX))
            else:
                out.values[key] = sorted(value, reverse=True)
        elif key == "notify_ids":
            ids = list(dict.fromkeys(value or []))
            if len(ids) > rules.NOTIFY_MAX:
                out.errors.append(_error(key, "too_many", max=rules.NOTIFY_MAX))
            else:
                out.values[key] = ids
        elif key == "auto_renew":
            out.values[key] = bool(value)
        elif key == "renew_months":
            if value is not None and not 1 <= int(value) <= rules.RENEW_MONTHS_MAX:
                out.errors.append(_error(key, "out_of_range"))
            else:
                out.values[key] = value
        elif key in TARGET_FIELDS:  # B8 (9014): calendar hours; None = no target, never 0
            out.values[key] = None if value is None else int(value)
    return out


TARGET_FIELDS = ("response_target_hours", "resolution_target_hours")


def _target_problems(response: int | None, resolution: int | None) -> list[FieldError]:
    """Each target 1 to 8,760 hours when set; the response never after the resolution."""
    return [
        _error(name, code, **params)
        for name, code, params in sla_rules.target_problems(response, resolution)
    ]


async def _check_refs(  # noqa: C901, PLR0912 - one check per reference
    session: AsyncSession,
    subject: Subject,
    holders: PermissionHolders,
    values: Mapping[str, Any],
    current: Contract | None,
) -> list[FieldError]:
    """What the fields point at exists, may be used, and makes no parent loop."""
    errors: list[FieldError] = []
    if "type_id" in values and (current is None or values["type_id"] != current.type_id):
        active = await session.scalar(
            select(ContractType.is_active).where(
                ContractType.id == values["type_id"], ContractType.deleted_at.is_(None)
            )
        )
        if active is None:
            errors.append(_error("type_id", "unknown_value"))
        elif not active:
            errors.append(_error("type_id", "contract_type_inactive"))
    if "vendor_id" in values:
        problem = await vendor_problem(
            session, values["vendor_id"], current=None if current is None else current.vendor_id
        )
        if problem is not None:
            errors.append(_error("vendor_id", problem))
    if "owner_id" in values and (current is None or values["owner_id"] != current.owner_id):
        owner = values["owner_id"]
        if str(owner) not in await user_names(session, [str(owner)]):
            errors.append(_error("owner_id", "unknown_value"))
        elif not await holders.user_holds(session, subject.tenant_id, owner, VIEW):
            errors.append(_error("owner_id", "owner_not_allowed"))
    for person in values.get("notify_ids") or []:  # told about a contract: may read contracts
        if str(person) not in await user_names(session, [str(person)]):
            errors.append(_error("notify_ids", "unknown_value"))
            break
        if not await holders.user_holds(session, subject.tenant_id, person, VIEW):
            errors.append(_error("notify_ids", "owner_not_allowed"))
            break
    if values.get("site_ids"):
        known = await existing_unit_ids(session, "site", values["site_ids"])
        if set(values["site_ids"]) - known:
            errors.append(_error("site_ids", "unknown_value"))
    parent = values.get("parent_id")
    child = None if current is None else current.id
    if parent is not None and (parent == child or not await _parent_ok(session, parent, child)):
        errors.append(_error("parent_id", "contract_parent_loop"))
    return errors


def _auto_renew_problems(auto_renew: bool, months: int | None, term: str) -> list[FieldError]:  # noqa: FBT001 - the merged values
    """Auto-renewal names its period, and only a fixed term ends to renew (REQ-CON-008)."""
    if not auto_renew:
        return []
    if term != ContractTerm.FIXED:
        return [_error("auto_renew", "contract_auto_renew_fixed_only")]
    if months is None:
        return [_error("renew_months", "required")]
    return []


async def _parent_ok(session: AsyncSession, parent: uuid.UUID, child: uuid.UUID | None) -> bool:
    """The parent is a live contract and `child` is not among its ancestors (REQ-CON-005)."""
    seen: set[uuid.UUID] = set()
    at: uuid.UUID | None = parent
    while at is not None:
        if at == child or at in seen or len(seen) > 100:  # noqa: PLR2004 - a depth bound
            return False
        seen.add(at)
        row = (
            await session.execute(
                select(Contract.parent_id, Contract.deleted_at).where(Contract.id == at)
            )
        ).one_or_none()
        if row is None or (at == parent and row.deleted_at is not None):
            return False
        at = row.parent_id
    return True


# Each event action's history kind (a contract's covered items are a part of it: ADR-026).
_KIND: dict[str, ChangeKind] = {
    "created": "created",
    "updated": "updated",
    "status_changed": "status",
    "deleted": "deleted",
    "restored": "restored",
    "items_changed": "child_changed",
}


async def _saved(  # noqa: PLR0913 - one save: what, who, the changes, how, why, where from
    session: AsyncSession,
    subject: Subject | None,
    row: Contract,
    changes: list[Change],
    *,
    action: ContractChange,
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
        changes=changes,
        source=source,
        reason=reason,
    )
    await record_event(
        session,
        ContractChanged(
            contract_id=row.id,
            action=action,
            status=row.status,
            changed_fields=sorted({c.field for c in changes}),
        ),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )


async def hand_over_owner(
    session: AsyncSession, row: Contract, person_id: uuid.UUID, successor_id: uuid.UUID
) -> None:
    """An erased person's contract passes to their successor (ADR-052 §4, D4), as a system change.

    The erasure port's step (`person_data`): field history with reason `erased_on_request` and
    the usual change event, so the list, the record and search follow; trashed ones too.
    """
    row.owner_id = successor_id
    await _saved(
        session,
        None,
        row,
        [Change("owner_id", str(person_id), str(successor_id))],
        action="updated",
        source="system",
        reason=ERASED_ON_REQUEST,
    )


async def _locked(
    session: AsyncSession, contract_id: uuid.UUID, *, trashed: bool = False
) -> Contract:
    deleted = Contract.deleted_at.is_not(None) if trashed else Contract.deleted_at.is_(None)
    row = await session.scalar(
        select(Contract).where(Contract.id == contract_id, deleted).with_for_update()
    )
    if row is None:
        raise NotFound(code="contract_not_found")
    return row


async def _fresh(session: AsyncSession, row: Contract, expected_version: int) -> None:
    if row.version != expected_version:
        raise await stale_version(
            session,
            row,
            expected_version=expected_version,
            record_type=RECORD_TYPE,
            record_id=row.id,
        )


async def create_contract(
    session: AsyncSession,
    subject: Subject,
    values: Mapping[str, Any],
    *,
    holders: PermissionHolders,
    source: Source,
) -> Contract:
    """A new draft contract (contracts.create; REQ-CON-001)."""
    _require(subject, CREATE)
    _require_cost_right(subject, values)
    await ensure_types(session)
    cleaned = _clean(values)
    data = {"owner_id": subject.user_id, **cleaned.values}
    errors = cleaned.errors
    for required in ("name", "type_id", "vendor_id", "term", "starts_on", "owner_id"):
        if data.get(required) is None and not any(e.field == f"body.{required}" for e in errors):
            errors.append(_error(required, "required"))
    if not errors:
        period = Period(data["term"], data["starts_on"], data.get("ends_on"))
        errors += [_error("ends_on", code) for code in period.problems()]
        errors += await _check_refs(session, subject, holders, data, None)
        errors += _auto_renew_problems(
            bool(data.get("auto_renew")), data.get("renew_months"), data["term"]
        )
        errors += _target_problems(
            data.get("response_target_hours"), data.get("resolution_target_hours")
        )
    _refuse(errors)
    row = Contract(
        id=new_id(),
        tenant_id=_tenant(session),
        display_id=await next_display_id(session, rules.DISPLAY_PREFIX),
        status=ContractStatus.DRAFT,
        currency=await base_currency(session),
        created_by=subject.user_id,
        **data,
    )
    session.add(row)
    await session.flush()
    changes = [Change(k, None, _history(v)) for k, v in data.items() if v not in (None, [])]
    await _saved(session, subject, row, changes, action="created", source=source)
    return row


def _history(value: Any) -> Any:  # noqa: ANN401 - a JSON-ready value for the history
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, list):
        return [_history(v) for v in value]
    return value


async def update_contract(  # noqa: PLR0913 - the If-Match, the policy and the source
    session: AsyncSession,
    subject: Subject,
    contract_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    expected_version: int,
    holders: PermissionHolders,
    source: Source,
) -> Contract:
    """Change the fields sent (contracts.edit). A canceled or renewed contract is closed."""
    _require(subject, EDIT)
    _require_cost_right(subject, values)
    row = await _locked(session, contract_id)
    await _fresh(session, row, expected_version)
    if row.status in {ContractStatus.CANCELED, ContractStatus.RENEWED}:
        raise Conflict(code="contract_closed", params={"status": row.status})
    cleaned = _clean(values)
    errors = cleaned.errors
    if not errors:
        merged = Period(
            cleaned.values.get("term", row.term),
            cleaned.values.get("starts_on", row.starts_on),
            cleaned.values.get("ends_on", row.ends_on),
        )
        errors += [_error("ends_on", code) for code in merged.problems()]
        for required in ("name", "type_id", "vendor_id", "owner_id", "term", "starts_on"):
            if required in cleaned.values and cleaned.values[required] is None:
                errors.append(_error(required, "required"))
        errors += await _check_refs(session, subject, holders, cleaned.values, row)
        errors += _auto_renew_problems(
            bool(cleaned.values.get("auto_renew", row.auto_renew)),
            cleaned.values.get("renew_months", row.renew_months),
            cleaned.values.get("term", row.term),
        )
        if any(name in cleaned.values for name in TARGET_FIELDS):
            errors += _target_problems(
                cleaned.values.get("response_target_hours", row.response_target_hours),
                cleaned.values.get("resolution_target_hours", row.resolution_target_hours),
            )
    _refuse(errors)
    changes: list[Change] = []
    for name, value in cleaned.values.items():
        if getattr(row, name) != value:
            changes.append(Change(name, _history(getattr(row, name)), _history(value)))
            setattr(row, name, value)
    if changes:
        await _saved(session, subject, row, changes, action="updated", source=source)
    return row


async def act(  # noqa: PLR0913 - the action, its reason, the If-Match and the source
    session: AsyncSession,
    subject: Subject,
    contract_id: uuid.UUID,
    action: ContractAction,
    *,
    reason: str | None,
    expected_version: int,
    source: Source,
) -> Contract:
    """Activate a draft (contracts.edit) or cancel (contracts.cancel, with a reason)."""
    _require(subject, ACTION_RIGHT[action])
    row = await _locked(session, contract_id)
    await _fresh(session, row, expected_version)
    reason = (reason or "").strip() or None
    if reason is not None and (
        action not in rules.REASON_ACTIONS or len(reason) > rules.REASON_MAX
    ):
        _refuse(
            [
                _error(
                    "reason", "value_too_long" if action in rules.REASON_ACTIONS else "not_allowed"
                )
            ]
        )
    try:
        target = rules.MACHINE.apply(row.status, action)
    except InvalidTransition as exc:
        raise Conflict(
            code="contract_action_not_allowed", params={"action": action, "status": row.status}
        ) from exc
    if action == ContractAction.ACTIVATE:
        vendor_active = await vendor_problem(session, row.vendor_id) is None
        problems = rules.activate_problems(_period(row), vendor_active=vendor_active)
        if problems:
            raise Conflict(code="contract_cannot_activate", params={"reason": problems[0]})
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
    return row


async def delete_contract(
    session: AsyncSession,
    subject: Subject,
    contract_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> None:
    """To the trash (contracts.delete; REQ-CON-012); refused while live child contracts name it."""
    _require(subject, DELETE)
    row = await _locked(session, contract_id)
    await _fresh(session, row, expected_version)
    children = await session.scalar(
        select(func.count()).where(Contract.parent_id == row.id, Contract.deleted_at.is_(None))
    )
    if children:
        raise Conflict(code="contract_has_children", params={"children": int(children)})
    row.deleted_at = datetime.now(UTC)
    deleted = Change("deleted", old=False, new=True)
    await _saved(session, subject, row, [deleted], action="deleted", source=source)


async def restore_contract(
    session: AsyncSession,
    subject: Subject,
    contract_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> Contract:
    """Back from the trash (contracts.delete)."""
    _require(subject, DELETE)
    row = await _locked(session, contract_id, trashed=True)
    await _fresh(session, row, expected_version)
    row.deleted_at = None
    restored = Change("deleted", old=True, new=False)
    await _saved(session, subject, row, [restored], action="restored", source=source)
    return row


# --- covered items (REQ-CON-004) ----------------------------------------------------------------


@dataclass(frozen=True)
class ItemRow:
    """One covered item on the contract page."""

    kind: str
    item: CoveredItem
    added_at: datetime


async def items_page(  # noqa: PLR0913 - the contract, the kind and the page
    session: AsyncSession,
    subject: Subject,
    contract_id: uuid.UUID,
    *,
    kind: str | None = None,
    after: tuple[datetime, uuid.UUID] | None = None,
    limit: int = PAGE_DEFAULT,
) -> tuple[list[ItemRow], tuple[datetime, uuid.UUID] | None]:
    """A page of what the contract covers, newest first; never all at once (REQ-CON-004 AC2)."""
    await get_contract(session, subject, contract_id)
    limit = max(1, min(limit, PAGE_MAX))
    statement = select(ContractItem).where(ContractItem.contract_id == contract_id)
    if kind is not None:
        statement = statement.where(ContractItem.kind == kind)
    if after is not None:
        at, last = after
        statement = statement.where(
            (ContractItem.added_at < at)
            | ((ContractItem.added_at == at) & (ContractItem.id < last))
        )
    found = list(
        await session.scalars(
            statement.order_by(ContractItem.added_at.desc(), ContractItem.id.desc()).limit(
                limit + 1
            )
        )
    )
    more = len(found) > limit
    found = found[:limit]
    refs: dict[str, Mapping[uuid.UUID, CoveredItem]] = {}
    for item_kind in {r.kind for r in found}:
        resolver = _RESOLVERS.get(item_kind)
        ids = [r.item_id for r in found if r.kind == item_kind]
        refs[item_kind] = {} if resolver is None else await resolver(session, subject, ids)
    page = [
        ItemRow(
            r.kind,
            refs[r.kind].get(r.item_id, CoveredItem(r.item_id, None, None, gone=True)),
            r.added_at,
        )
        for r in found
    ]
    next_after = (found[-1].added_at, found[-1].id) if more and found else None
    return page, next_after


async def _seen_items(
    session: AsyncSession,
    subject: Subject,
    resolver: ItemResolver,
    add: Sequence[uuid.UUID],
    remove: Sequence[uuid.UUID],
) -> tuple[list[uuid.UUID], list[uuid.UUID]]:
    """The items to add and remove, each through the owning module's resolver (rule e).

    Only items the person may see are added. A removal goes through the resolver too (lane C's
    #934 review): a reader narrowed by ADR-053 can't uncover a hidden item by ID, as the history's
    count would show it existed. A gone item may be removed: the contract already shows it gone.
    Refusals name a count only, never an item.
    """
    adding = list(dict.fromkeys(add))
    if adding:
        refs = await resolver(session, subject, adding)
        unseen = [i for i in adding if (r := refs.get(i)) is None or r.gone or r.hidden]
        if unseen:
            _refuse([_error("add", "record_not_found", count=len(unseen))])
    removing = list(dict.fromkeys(remove))
    if removing:
        refs = await resolver(session, subject, removing)
        # Not answered at all counts as hidden too, so a resolver that drops IDs can't reopen it.
        hidden = [i for i in removing if (r := refs.get(i)) is None or r.hidden]
        if hidden:
            _refuse([_error("remove", "record_not_found", count=len(hidden))])
    return adding, removing


async def change_items(  # noqa: PLR0913 - add or remove, the items, the If-Match and the source
    session: AsyncSession,
    subject: Subject,
    contract_id: uuid.UUID,
    *,
    kind: str,
    add: Sequence[uuid.UUID] = (),
    remove: Sequence[uuid.UUID] = (),
    expected_version: int,
    source: Source,
) -> Contract:
    """Cover more items or fewer (contracts.edit); only items the person may see are added."""
    _require(subject, EDIT)
    if len(add) + len(remove) > ITEMS_PER_CALL:
        _refuse([_error("items", "too_many", max=ITEMS_PER_CALL)])
    resolver = _RESOLVERS.get(kind)
    if resolver is None:
        _refuse([_error("kind", "unknown_value")])
    row = await _locked(session, contract_id)
    await _fresh(session, row, expected_version)
    if row.status in {ContractStatus.CANCELED, ContractStatus.RENEWED}:
        raise Conflict(code="contract_closed", params={"status": row.status})
    adding, removing = await _seen_items(session, subject, resolver, add, remove)  # type: ignore[arg-type]  # checked above
    counted = select(func.count()).where(
        ContractItem.contract_id == row.id, ContractItem.kind == kind
    )
    before = int(await session.scalar(counted) or 0)
    tenant = _tenant(session)
    if adding:
        await session.execute(
            insert(ContractItem)
            .values(
                [
                    {
                        "tenant_id": tenant,
                        "id": new_id(),
                        "contract_id": row.id,
                        "kind": kind,
                        "item_id": item,
                        "added_by": subject.user_id,
                    }
                    for item in adding
                ]
            )
            .on_conflict_do_nothing(constraint="uq_contract_items_item")
        )
    if removing:
        await session.execute(
            delete(ContractItem).where(
                ContractItem.contract_id == row.id,
                ContractItem.kind == kind,
                ContractItem.item_id.in_(removing),
            )
        )
    after = int(await session.scalar(counted) or 0)
    if after != before:
        changes = [Change(f"covered_{kind}s", before, after)]
        await _saved(session, subject, row, changes, action="items_changed", source=source)
    return row


async def contract_count_of(session: AsyncSession, vendor_id: uuid.UUID) -> int:
    """How many live contracts name a vendor (it can't be deleted while any do)."""
    count = await session.scalar(
        select(func.count()).where(Contract.vendor_id == vendor_id, Contract.deleted_at.is_(None))
    )
    return int(count or 0)


# --- renewals (WP-065 B4; REQ-CON-007, 008) ----------------------------------------------------


async def renew(  # noqa: PLR0913 - the new period, its cost, the If-Match and the source
    session: AsyncSession,
    subject: Subject | None,
    contract_id: uuid.UUID,
    *,
    ends_on: date,
    starts_on: date | None = None,
    cost: Decimal | None = None,
    cost_sent: bool = False,
    expected_version: int | None,
    source: Source,
) -> Contract:
    """A new period of a contract (REQ-CON-007): a new contract record, linked to this one.

    It keeps the type, vendor, owner, sites, terms, reminder settings and covered items
    (AC2); this one becomes `renewed` and stays readable in the renewals. `subject` None: the
    automatic renewal (REQ-CON-008), recorded as the system's. A cost needs view_costs.
    """
    if subject is not None:
        _require(subject, EDIT)
        if cost_sent:
            _require(subject, VIEW_COSTS)
    row = await _locked(session, contract_id)
    if expected_version is not None:
        await _fresh(session, row, expected_version)
    if row.status not in rules.RENEWABLE or row.term != ContractTerm.FIXED or row.ends_on is None:
        raise Conflict(code="contract_cannot_renew", params={"status": row.status})
    starts = starts_on or row.ends_on + timedelta(days=1)
    if starts <= row.starts_on:
        _refuse([_error("starts_on", "contract_renewal_starts_early")])
    period = Period(ContractTerm.FIXED, starts, ends_on)
    _refuse([_error("ends_on", code) for code in period.problems()])
    copied = {
        "name": row.name,
        "type_id": row.type_id,
        "vendor_id": row.vendor_id,
        "owner_id": row.owner_id,
        "parent_id": row.parent_id,
        "term": ContractTerm.FIXED.value,
        "starts_on": starts,
        "ends_on": ends_on,
        "cost": cost if cost_sent else row.cost,
        "site_ids": list(row.site_ids or []),
        "support_details": row.support_details,
        "comments": row.comments,
        "terms": row.terms,
        "clauses": row.clauses,
        "reminder_days": row.reminder_days,
        "notify_ids": list(row.notify_ids or []),
        "auto_renew": row.auto_renew,
        "renew_months": row.renew_months,
        # B8 (9014): a renewed contract keeps its service targets.
        "response_target_hours": row.response_target_hours,
        "resolution_target_hours": row.resolution_target_hours,
    }
    who = None if subject is None else subject.user_id
    new = Contract(
        id=new_id(),
        tenant_id=_tenant(session),
        display_id=await next_display_id(session, rules.DISPLAY_PREFIX),
        status=ContractStatus.ACTIVE,
        status_changed_at=datetime.now(UTC),
        currency=row.currency,
        renewed_from_id=row.id,
        created_by=who,
        **copied,
    )
    session.add(new)
    await session.flush()
    items = list(
        await session.scalars(select(ContractItem).where(ContractItem.contract_id == row.id))
    )
    if items:
        await session.execute(
            insert(ContractItem).values(
                [
                    {
                        "tenant_id": new.tenant_id,
                        "id": new_id(),
                        "contract_id": new.id,
                        "kind": i.kind,
                        "item_id": i.item_id,
                        "added_by": who,
                    }
                    for i in items
                ]
            )
        )
    # History names the new period and where it came from, never the cost (D-164).
    created = [
        Change("renewed_from_id", None, str(row.id)),
        Change("starts_on", None, starts.isoformat()),
        Change("ends_on", None, ends_on.isoformat()),
    ]
    await _saved(session, subject, new, created, action="created", source=source)
    before = row.status
    row.status = ContractStatus.RENEWED
    row.status_changed_at = datetime.now(UTC)
    await _saved(
        session,
        subject,
        row,
        [
            Change("status", before, ContractStatus.RENEWED.value),
            Change("renewed_to", None, str(new.id)),
        ],
        action="status_changed",  # status `renewed`: v1's actions stay as published
        source=source,
    )
    return new


async def renewals(
    session: AsyncSession, subject: Subject, contract_id: uuid.UUID
) -> list[Contract]:
    """Every period of a contract's chain, oldest first (REQ-CON-007 AC1: the renewals tab)."""
    row = await get_contract(session, subject, contract_id)
    chain = [row]
    seen = {row.id}
    at = row
    while at.renewed_from_id is not None and len(seen) < 100:  # noqa: PLR2004 - a bound
        earlier = await session.get(Contract, at.renewed_from_id)
        if earlier is None or earlier.id in seen:
            break
        chain.insert(0, earlier)
        seen.add(earlier.id)
        at = earlier
    at = row
    while len(seen) < 100:  # noqa: PLR2004 - a bound
        later = await session.scalar(select(Contract).where(Contract.renewed_from_id == at.id))
        if later is None or later.id in seen:
            break
        chain.append(later)
        seen.add(later.id)
        at = later
    return [c for c in chain if c.deleted_at is None]


async def reminders_of(session: AsyncSession, row: Contract) -> dict[int, bool]:
    """{lead time: sent} recorded for the contract's current period (the screen's chips)."""
    if row.ends_on is None:
        return {}
    found = await session.execute(
        select(ContractReminder.days, ContractReminder.sent).where(
            ContractReminder.contract_id == row.id, ContractReminder.ends_on == row.ends_on
        )
    )
    return {int(d): bool(sent) for d, sent in found.tuples()}


async def remind_due(session: AsyncSession, today: date) -> int:
    """Record and announce the reminders reached today (REQ-CON-006); how many were sent.

    Active fixed-term contracts only: a renewed or cancelled one is told nothing more (AC3).
    Each lead time is written once per period (a unique key), so a rerun sends nothing twice.
    """
    horizon = today + timedelta(days=rules.REMINDER_DAYS_MAX)
    sent = 0
    after: uuid.UUID | None = None
    while True:  # keyset batches: every contract in the horizon, however many (lane A, #970)
        statement = (
            select(Contract)
            .where(
                Contract.deleted_at.is_(None),
                Contract.status == ContractStatus.ACTIVE,
                Contract.term == ContractTerm.FIXED,
                Contract.ends_on >= today,
                Contract.ends_on <= horizon,
            )
            .order_by(Contract.id)
            .limit(SWEEP_BATCH)
        )
        if after is not None:
            statement = statement.where(Contract.id > after)
        rows = list(await session.scalars(statement))
        if not rows:
            return sent
        after = rows[-1].id
        sent += await _remind_rows(session, rows, today)


async def _remind_rows(session: AsyncSession, rows: list[Contract], today: date) -> int:
    """One batch of `remind_due`."""
    sent = 0
    for row in rows:
        assert row.ends_on is not None  # noqa: S101 - a fixed term has an end (a check)
        already = frozenset((await reminders_of(session, row)).keys())
        due = rules.due_reminders(row.reminder_days, row.ends_on, today, already)
        if due.send is None:
            continue
        marks = [(due.send, True), *((d, False) for d in due.passed)]
        statement = (
            insert(ContractReminder)
            .values(
                [
                    {
                        "tenant_id": row.tenant_id,
                        "id": new_id(),
                        "contract_id": row.id,
                        "ends_on": row.ends_on,
                        "days": days,
                        "sent": was_sent,
                    }
                    for days, was_sent in marks
                ]
            )
            .on_conflict_do_nothing(constraint="uq_contract_reminders_due")
            .returning(ContractReminder.days)
        )
        written = set((await session.execute(statement)).scalars().all())
        if due.send not in written:  # another runner wrote it first: it sends, not this one
            continue
        await record_event(
            session,
            ContractRenewalDue(contract_id=row.id, days=due.send),
            aggregate_id=row.id,
            aggregate_version=row.version,
        )
        sent += 1
    return sent


async def auto_renew_due(session: AsyncSession, today: date) -> int:
    """Renew the auto-renewing contracts whose end date has passed (REQ-CON-008 AC1).

    Before the expiry: one switched off before its end is never renewed (AC2), and expires.
    """
    # Every one due, in batches: a renewed one leaves the query (status renewed), so each pass
    # takes the next (lane A, #970); the bound stops a loop on a row that cannot renew.
    due: list[uuid.UUID] = []
    after: uuid.UUID | None = None
    while True:
        statement = (
            select(Contract.id)
            .where(
                Contract.deleted_at.is_(None),
                Contract.status == ContractStatus.ACTIVE,
                Contract.term == ContractTerm.FIXED,
                Contract.auto_renew,
                Contract.ends_on < today,
            )
            .order_by(Contract.id)
            .limit(SWEEP_BATCH)
        )
        if after is not None:
            statement = statement.where(Contract.id > after)
        batch = list(await session.scalars(statement))
        if not batch:
            break
        due += batch
        after = batch[-1]
    renewed = 0
    for contract_id in due:
        row = await session.get(Contract, contract_id)
        if row is None or row.ends_on is None or row.renew_months is None:
            continue
        starts, ends = rules.renewal_period(row.ends_on, row.renew_months)
        await renew(
            session,
            None,
            contract_id,
            starts_on=starts,
            ends_on=ends,
            expected_version=None,
            source="system",
        )
        renewed += 1
    return renewed


# --- the daily expiry (REQ-CON-003 AC1) ---------------------------------------------------------


async def expire_due(session: AsyncSession, today: date) -> int:
    """Expire the tenant's active fixed-term contracts whose end date has passed; how many.

    The sweep's own session (the tenant set), once a day after midnight in the tenant's zone.
    Rows another runner holds are skipped and caught by the next run; each is recorded as
    automatic (`system`), with its own event.
    """
    expired = 0
    after: uuid.UUID | None = None
    while True:  # keyset batches: every one due, however many (lane A, #970)
        statement = (
            select(Contract)
            .where(
                Contract.deleted_at.is_(None),
                Contract.status == ContractStatus.ACTIVE,
                Contract.term == ContractTerm.FIXED,
                Contract.ends_on < today,
            )
            .order_by(Contract.id)
            .limit(SWEEP_BATCH)
            .with_for_update(skip_locked=True)
        )
        if after is not None:
            statement = statement.where(Contract.id > after)
        due = list(await session.scalars(statement))
        if not due:
            return expired
        after = due[-1].id
        for row in due:
            row.status = ContractStatus.EXPIRED
            row.status_changed_at = datetime.now(UTC)
            changes = [Change("status", ContractStatus.ACTIVE.value, ContractStatus.EXPIRED.value)]
            await _saved(session, None, row, changes, action="status_changed", source="system")
        expired += len(due)


# Paused for a read-only tenant (D-212: no writes); the next writable run catches up, as every
# contract past its end date is expired then.
WHEN_READ_ONLY = Skip(PausedCategory.AUTOMATIONS)


async def expiry_sweep(database: Database, settings: Settings) -> None:
    """Hourly, in every tenant with app.tenant_id set (RLS): each tenant's midnight is caught."""
    del settings
    async for tenant in each_tenant(
        database, purpose="procurement__contract_expiry", when_read_only=WHEN_READ_ONLY
    ):
        async with database.tenant_session(TenantContext(tenant)) as session:
            today = await tenant_today(session)
            renewed = await auto_renew_due(session, today)  # first: a renewed one never expires
            count = await expire_due(session, today)
            reminded = await remind_due(session, today)
        if count or renewed or reminded:
            log.info(
                "contracts_swept",
                tenant_id=str(tenant),
                expired=count,
                renewed=renewed,
                reminded=reminded,
            )
