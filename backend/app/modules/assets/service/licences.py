"""Software licence types and licences (WP-065 L2; REQ-SAM-009..011; migration 0254).

- **Types** (REQ-SAM-009): the 11 built-in ones of Appendix A are seeded the first time a tenant
  needs them (`ensure_licence_types`), by an insert that does nothing when the row is there.
  Admins add their own (`software.configure`). A type in use, and a built-in one, is never
  deleted (AC3).
- **Licences** (REQ-SAM-010): LIC-n, standard or upgrade; written with `software.manage`.
  The purchase cost is money (D-164): read and set only with `assets.view_financials`.
- **Keys** (REQ-SAM-011): sealed with the tenant's data keys (the shared field cipher, ADR-050),
  bound to the licence. Nothing returns them but `reveal_keys`, which needs
  `software.reveal_keys` and is audited by its route. They never reach an event, a history
  value, a log, realtime or a report: history records only how many there are.
- **Links to other modules** carry no foreign key (rule 5e). Each is checked on save through its
  module's port: vendor (procurement), purchase order line and contract (procurement; a line
  must be a software line for this licence's title), site and department (organisation), and
  the owner (identity). A linked line also fills the licence's purchase order.

Every write reads its row afresh under FOR UPDATE and checks the version sent (rule 5g; lane
B's #985 review), and reads what it points at FOR SHARE, so nothing it names is deleted under
it in the same instant.
"""

import json
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from sqlalchemy import Select, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import SESSION_SETTINGS_KEY
from app.core.errors import Conflict, NotFound
from app.modules import procurement
from app.modules.assets.domain import licences as rules
from app.modules.assets.domain.catalogue import Problem
from app.modules.assets.events import SoftwareLicenceChanged, SoftwareLicenceTypeChanged
from app.modules.assets.infra.models import (
    SoftwareAllocation,
    SoftwareLicence,
    SoftwareLicenceType,
    SoftwareManufacturer,
    SoftwareTitle,
)
from app.modules.assets.service.assets import VIEW_FINANCIALS, _refuse, _require, _tenant
from app.modules.assets.service.software import CONFIGURE, MANAGE, VIEW
from app.modules.identity_access import Subject, active_user_ids, user_names
from app.modules.organization import cost_centre_problem, existing_departments, existing_unit_ids
from app.shared.api.filters import FieldType, FilterField, ResourceFields
from app.shared.clock import system_clock
from app.shared.db.display_ids import next_display_id
from app.shared.events import record_event
from app.shared.fields import Binding, field_cipher_for, purpose
from app.shared.history import Change, Source, record_changes
from app.shared.history.conflicts import stale_version
from app.shared.ids import new_id

REVEAL = "software.reveal_keys"  # see the keys in clear (audited); never the support role
# Procurement's right to see vendors (a permission key, not an import of its internals; rule 5e):
# a list row names a licence's vendor only to a reader who may see vendors.
VENDORS_VIEW = "vendors.view"
RECORD_TYPE = "software_licence"
PREFIX = "LIC"
KEYS = purpose(module="assets", what="licence_keys")
MONEY_FIELDS = frozenset({"purchase_cost"})
CURRENCY_LEN = 3  # ISO 4217
SOFTWARE_LINE = "software"  # a purchase order line's kind for software (lane B's B1)
EXPIRING_MAX_DAYS = 3650
LICENCE_FIELDS = (
    "title_id",
    "licence_type_id",
    "kind",
    "upgrades_id",
    "name",
    "option",
    "quantity",
    "org_wide",
    "site_id",
    "renewal",
    "renewal_months",
    "acquired_on",
    "expires_on",
    "purchase_cost",
    "currency",
    "vendor_id",
    "department_id",
    "owner_id",
    "purchase_order_line_id",
    "contract_id",
    "cost_centre_id",  # D-231: the bid's reports by cost centre include licences
    "description",
)
# Follow-up: defaulting `cost_centre_id` from the PO line waits for lane B's 0271 (a PO's cost
# centre as an ID); until then the person picks it, checked through organisation's port.
_IDS = frozenset(
    {
        "title_id",
        "licence_type_id",
        "upgrades_id",
        "site_id",
        "vendor_id",
        "department_id",
        "owner_id",
        "purchase_order_line_id",
        "contract_id",
        "cost_centre_id",
        "manufacturer_id",
    }
)
_TEXTS = {"name": 200, "option": 100, "description": 4000}
LicenceChange = Literal["created", "updated", "deleted", "restored"]

# The licence list: filter and sort on these; never on the cost (D-164: money is no filter or
# sort key for anyone) and never on the keys.
LICENCE_LIST_FIELDS = ResourceFields(
    name="software_licences",
    fields={
        "display_id": FilterField(SoftwareLicence.display_id, FieldType.STRING, sortable=True),
        "title_id": FilterField(SoftwareLicence.title_id, FieldType.UUID),
        "licence_type_id": FilterField(SoftwareLicence.licence_type_id, FieldType.UUID),
        "kind": FilterField(SoftwareLicence.kind, FieldType.STRING),
        "vendor_id": FilterField(SoftwareLicence.vendor_id, FieldType.UUID),
        "site_id": FilterField(SoftwareLicence.site_id, FieldType.UUID),
        "purchase_order_id": FilterField(SoftwareLicence.purchase_order_id, FieldType.UUID),
        "contract_id": FilterField(SoftwareLicence.contract_id, FieldType.UUID),
        "cost_centre_id": FilterField(SoftwareLicence.cost_centre_id, FieldType.UUID),
        "expires_on": FilterField(SoftwareLicence.expires_on, FieldType.DATE, sortable=True),
        "updated_at": FilterField(SoftwareLicence.updated_at, FieldType.DATETIME, sortable=True),
        "created_at": FilterField(SoftwareLicence.created_at, FieldType.DATETIME, sortable=True),
    },
    id_column=SoftwareLicence.id,
    default_sort=("-created_at",),
)


def sees_money(subject: Subject) -> bool:
    """Whether the reader may see and set a licence's purchase cost (D-164)."""
    return subject.holds(VIEW_FINANCIALS)


def _settings(session: AsyncSession, settings: Settings | None) -> Settings:
    """The running app's settings (the route passes them), else the session's, else the global."""
    if settings is not None:
        return settings
    found = session.info.get(SESSION_SETTINGS_KEY)
    return found if isinstance(found, Settings) else get_settings()


def _binding(licence_id: uuid.UUID) -> Binding:
    return Binding(table="software_licences", record_id=licence_id, field="keys")


def _uuid(value: Any) -> uuid.UUID | None:  # noqa: ANN401 - the request's JSON
    if value is None or isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def _json(value: Any) -> Any:  # noqa: ANN401 - a column value, as history keeps it
    if isinstance(value, uuid.UUID | date):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    return value


async def _live(
    session: AsyncSession, model: type[Any], row_id: uuid.UUID | None, *, lock: str | None = None
) -> Any:  # noqa: ANN401 - a row of one of the software tables
    """The live row, or None. `lock`: "update" for the row being written, "share" for one it names.

    Read afresh under the lock, so a write sees the version another write just committed.
    """
    if row_id is None:
        return None
    query = select(model).where(model.id == row_id, model.deleted_at.is_(None))
    if lock == "update":
        query = query.with_for_update()
    elif lock == "share":
        query = query.with_for_update(read=True)
    if lock is not None:
        query = query.execution_options(populate_existing=True)
    return await session.scalar(query)


def _stale(row: Any, expected: int) -> bool:  # noqa: ANN401 - a versioned row
    return bool(row.version != expected)


async def _flush_unique(session: AsyncSession, code: str) -> None:
    """Flush; a unique clash is a 409 with `code`, never a 500."""
    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError as error:
        if "uq_software_licence" in str(error.orig):
            raise Conflict(code=code) from error
        raise


# --- licence types -----------------------------------------------------------------------------


async def ensure_licence_types(session: AsyncSession) -> None:
    """The 11 built-in types of Appendix A (REQ-SAM-009), inserted once per tenant (idempotent)."""
    tenant = _tenant(session)
    for kind in rules.BUILT_IN_TYPES:
        await session.execute(
            insert(SoftwareLicenceType)
            .values(
                id=new_id(),
                tenant_id=tenant,
                code=kind.code,
                name=None,
                tracked_by=kind.tracked_by.value,
                allowance=kind.allowance.value,
                perpetual=kind.perpetual,
                free=kind.free,
                options=[],
                system=True,
            )
            .on_conflict_do_nothing(
                index_elements=[SoftwareLicenceType.tenant_id, SoftwareLicenceType.code],
                index_where=text("system"),  # the partial unique index's own predicate
            )
        )


async def licence_types(session: AsyncSession, subject: Subject) -> list[SoftwareLicenceType]:
    """Every live licence type: the built-in ones first (in Appendix A's order), then by name."""
    _require(subject, VIEW)
    await ensure_licence_types(session)
    found = list(
        await session.scalars(
            select(SoftwareLicenceType).where(SoftwareLicenceType.deleted_at.is_(None))
        )
    )
    order = {t.code: i for i, t in enumerate(rules.BUILT_IN_TYPES)}
    return sorted(
        found,
        key=lambda t: (
            not t.system,
            order.get(t.code or "", 0),
            (t.name or "").lower(),
        ),
    )


def _type_values(values: Mapping[str, Any]) -> tuple[dict[str, Any], list[Problem]]:  # noqa: C901, PLR0912 - one check per field
    """A type's fields as stored, and what is wrong with them."""
    cleaned: dict[str, Any] = {}
    problems: list[Problem] = []
    if "name" in values:
        name = values["name"]
        if not isinstance(name, str) or not name.strip():
            problems.append(Problem("name", "required"))
        elif len(name.strip()) > _TEXTS["name"]:
            problems.append(Problem("name", "too_long", (("max", _TEXTS["name"]),)))
        else:
            cleaned["name"] = name.strip()
    for field, choices in (("tracked_by", rules.TrackedBy), ("allowance", rules.Allowance)):
        if field in values:
            if values[field] not in {c.value for c in choices}:
                problems.append(Problem(field, "invalid_choice"))
            else:
                cleaned[field] = values[field]
    for field in ("perpetual", "free"):
        if field in values:
            if not isinstance(values[field], bool):
                problems.append(Problem(field, "invalid_type"))
            else:
                cleaned[field] = values[field]
    if "options" in values:
        options, found = rules.clean_options(values["options"])
        problems += [Problem(f, c) for f, c in found]
        cleaned["options"] = options
    if "manufacturer_id" in values:
        cleaned["manufacturer_id"] = _uuid(values["manufacturer_id"])
        if values["manufacturer_id"] is not None and cleaned["manufacturer_id"] is None:
            problems.append(Problem("manufacturer_id", "invalid_type"))
    return cleaned, problems


async def create_licence_type(
    session: AsyncSession, subject: Subject, values: Mapping[str, Any]
) -> SoftwareLicenceType:
    """An admin's own licence type (REQ-SAM-009), for one manufacturer or all."""
    _require(subject, CONFIGURE)
    cleaned, problems = _type_values(values)
    for field in ("name", "tracked_by", "allowance"):
        if field not in values:
            problems.append(Problem(field, "required"))
    maker = cleaned.get("manufacturer_id")
    if (
        maker is not None
        and await _live(session, SoftwareManufacturer, maker, lock="share") is None
    ):
        problems.append(Problem("manufacturer_id", "not_found"))
    _refuse(problems)
    row = SoftwareLicenceType(
        id=new_id(),
        tenant_id=_tenant(session),
        created_by=subject.user_id,
        code=None,
        system=False,
        name=cleaned["name"],
        manufacturer_id=maker,
        tracked_by=cleaned["tracked_by"],
        allowance=cleaned["allowance"],
        perpetual=cleaned.get("perpetual", True),
        free=cleaned.get("free", False),
        options=cleaned.get("options", []),
    )
    session.add(row)
    await _flush_unique(session, "software_licence_type_exists")
    await _catalogue_changed(session, row.id)
    return row


async def update_licence_type(
    session: AsyncSession,
    subject: Subject,
    type_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    expected_version: int,
) -> SoftwareLicenceType:
    """Change an admin's own type (If-Match); a built-in one changes only its options."""
    _require(subject, CONFIGURE)
    row: SoftwareLicenceType | None = await _live(
        session, SoftwareLicenceType, type_id, lock="update"
    )
    if row is None:
        raise NotFound(code="software_licence_type_not_found")
    if _stale(row, expected_version):
        raise await stale_version(
            session, row, expected_version=expected_version,
            record_type="software_licence_type", record_id=row.id,
        )  # fmt: skip
    if row.system and set(values) - {"options"}:
        raise Conflict(code="software_licence_type_built_in")
    cleaned, problems = _type_values(values)
    maker = cleaned.get("manufacturer_id")
    if (
        maker is not None
        and await _live(session, SoftwareManufacturer, maker, lock="share") is None
    ):
        problems.append(Problem("manufacturer_id", "not_found"))
    _refuse(problems)
    changed = [f for f, v in cleaned.items() if getattr(row, f) != v]
    if not changed:
        return row
    for field in changed:
        setattr(row, field, cleaned[field])
    row.version += 1
    row.updated_by = subject.user_id
    await _flush_unique(session, "software_licence_type_exists")
    await _catalogue_changed(session, row.id)
    return row


async def delete_licence_type(
    session: AsyncSession, subject: Subject, type_id: uuid.UUID, *, expected_version: int
) -> None:
    """Remove an admin's own type; refused for a built-in one or one in use (REQ-SAM-009 AC3)."""
    _require(subject, CONFIGURE)
    row: SoftwareLicenceType | None = await _live(
        session, SoftwareLicenceType, type_id, lock="update"
    )
    if row is None:
        raise NotFound(code="software_licence_type_not_found")
    if _stale(row, expected_version):
        raise await stale_version(
            session, row, expected_version=expected_version,
            record_type="software_licence_type", record_id=row.id,
        )  # fmt: skip
    if row.system:
        raise Conflict(code="software_licence_type_built_in")
    used = await session.scalar(
        select(func.count())
        .select_from(SoftwareLicence)
        .where(SoftwareLicence.licence_type_id == row.id, SoftwareLicence.deleted_at.is_(None))
    )
    if used:
        raise Conflict(code="software_licence_type_in_use", params={"count": int(used)})
    row.deleted_at = system_clock.now()
    row.version += 1
    row.updated_by = subject.user_id
    await session.flush()
    await _catalogue_changed(session, row.id)


async def _catalogue_changed(session: AsyncSession, row_id: uuid.UUID) -> None:
    await record_event(
        session, SoftwareLicenceTypeChanged(licence_type_id=row_id), aggregate_id=row_id
    )


# --- licences ----------------------------------------------------------------------------------


def licence_rows(
    subject: Subject,
    *,
    title_id: uuid.UUID | None = None,
    purchase_order_id: uuid.UUID | None = None,
    expiring_within: int | None = None,
    trash: bool = False,
) -> Select[Any]:
    """The live licences, newest first: of one title, from one order, or ending within n days.

    `trash` (BID-046): the trashed ones instead, for those who may restore them (software.manage).
    """
    _require(subject, VIEW)
    if trash:
        _require(subject, MANAGE)
    query = select(SoftwareLicence).where(
        SoftwareLicence.deleted_at.is_not(None) if trash else SoftwareLicence.deleted_at.is_(None)
    )
    if title_id is not None:
        query = query.where(SoftwareLicence.title_id == title_id)
    if purchase_order_id is not None:
        query = query.where(SoftwareLicence.purchase_order_id == purchase_order_id)
    if expiring_within is not None:
        today = system_clock.now().date()
        days = max(0, min(expiring_within, EXPIRING_MAX_DAYS))
        query = query.where(
            SoftwareLicence.expires_on.is_not(None),
            SoftwareLicence.expires_on >= today,
            SoftwareLicence.expires_on <= today + timedelta(days=days),
        )
    return query


async def licence(
    session: AsyncSession, subject: Subject, licence_id: uuid.UUID, *, lock: bool = False
) -> SoftwareLicence:
    """A live licence the reader may see (`software.view`)."""
    _require(subject, VIEW)
    row = await _live(session, SoftwareLicence, licence_id, lock="update" if lock else None)
    if row is None:
        raise NotFound(code="software_licence_not_found")
    found: SoftwareLicence = row
    return found


def _licence_values(values: Mapping[str, Any]) -> tuple[dict[str, Any], list[Problem]]:  # noqa: C901, PLR0912 - one parse per field kind
    """The licence's own fields as stored (IDs parsed, texts trimmed, money read), and problems."""
    cleaned: dict[str, Any] = {}
    problems: list[Problem] = []
    for field in LICENCE_FIELDS:
        if field not in values:
            continue
        value = values[field]
        if field in _IDS:
            cleaned[field] = _uuid(value)
            if value is not None and cleaned[field] is None:
                problems.append(Problem(field, "invalid_type"))
        elif field in _TEXTS:
            text_value = value.strip() if isinstance(value, str) else value
            if text_value is not None and not isinstance(text_value, str):
                problems.append(Problem(field, "invalid_type"))
            elif text_value is not None and len(text_value) > _TEXTS[field]:
                problems.append(Problem(field, "too_long", (("max", _TEXTS[field]),)))
            else:
                cleaned[field] = text_value or None
        elif field == "purchase_cost":
            cleaned[field] = _money(value, problems)
        elif field == "currency":
            if value is not None and not (isinstance(value, str) and len(value) == CURRENCY_LEN):
                problems.append(Problem(field, "invalid_value"))
            else:
                cleaned[field] = value.upper() if isinstance(value, str) else None
        elif field in ("acquired_on", "expires_on"):
            cleaned[field] = _day(field, value, problems)
        elif field == "org_wide":
            if not isinstance(value, bool):
                problems.append(Problem(field, "invalid_type"))
            else:
                cleaned[field] = value
        else:
            cleaned[field] = value
    return cleaned, problems


def _money(value: Any, problems: list[Problem]) -> Decimal | None:  # noqa: ANN401 - JSON
    if value is None:
        return None
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        problems.append(Problem("purchase_cost", "invalid_value"))
        return None
    if not amount.is_finite() or amount < 0 or amount >= Decimal("1e12"):
        problems.append(Problem("purchase_cost", "invalid_value"))
        return None
    return amount.quantize(Decimal("0.01"))


def _day(field: str, value: Any, problems: list[Problem]) -> date | None:  # noqa: ANN401 - JSON
    if value is None or isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        problems.append(Problem(field, "invalid_date"))
        return None


async def _link_problems(  # noqa: C901, PLR0912, PLR0915 - one owner's check per reference
    session: AsyncSession,
    subject: Subject,
    merged: Mapping[str, Any],
    given: Mapping[str, Any],
    current: SoftwareLicence | None,
) -> tuple[list[Problem], uuid.UUID | None]:
    """The licence's references, each checked by its owner; and the order its PO line is on.

    Only the references being set are checked (`given`), so a licence whose vendor was later
    made inactive can still be edited (procurement's rule: the current vendor may stay).
    """
    problems: list[Problem] = []
    title = merged.get("title_id")
    if "title_id" in given and await _live(session, SoftwareTitle, title, lock="share") is None:
        problems.append(Problem("title_id", "not_found"))
    upgrades = merged.get("upgrades_id")
    if "upgrades_id" in given and upgrades is not None:
        target = await _live(session, SoftwareLicence, upgrades, lock="share")
        if target is None or (current is not None and target.id == current.id):
            problems.append(Problem("upgrades_id", "not_found"))
    vendor = given.get("vendor_id")
    if vendor is not None:
        code = await procurement.vendor_problem(
            session, vendor, current=None if current is None else current.vendor_id
        )
        if code is not None:
            problems.append(Problem("vendor_id", code))
    site = given.get("site_id")
    if site is not None and site not in await existing_unit_ids(session, "site", [site]):
        problems.append(Problem("site_id", "site_not_found"))
    department = given.get("department_id")
    if department is not None and department not in await existing_departments(
        session, [department]
    ):
        problems.append(Problem("department_id", "not_found"))
    owner = given.get("owner_id")
    if owner is not None and owner not in await active_user_ids(session, [owner]):
        problems.append(Problem("owner_id", "user_not_found"))
    order: uuid.UUID | None = None if current is None else current.purchase_order_id
    # The line to check: a new one, or the one kept when the title changes (lane B's #993 review:
    # a licence never drifts onto another title's line).
    if "purchase_order_line_id" in given:
        line_id: uuid.UUID | None = given["purchase_order_line_id"]
        order = None
    elif "title_id" in given and current is not None:
        line_id = current.purchase_order_line_id
    else:
        line_id = None
    if line_id is not None:
        line = (await procurement.purchase_order_lines(session, subject, [line_id]))[line_id]
        if line.gone or line.restricted:
            problems.append(Problem("purchase_order_line_id", "not_found"))
        elif line.kind != SOFTWARE_LINE:
            problems.append(Problem("purchase_order_line_id", "software_licence_line_not_software"))
        elif line.product_id is None:
            # A software line that names no title can't say what it licensed (lane B's B3 refuses
            # to receive one too), so it is never linked.
            problems.append(Problem("purchase_order_line_id", "software_licence_line_no_title"))
        elif line.product_id != title:
            problems.append(Problem("purchase_order_line_id", "software_licence_line_other_title"))
        else:
            order = line.purchase_order_id
    centre = given.get("cost_centre_id")
    if centre is not None:  # the current one may stay even when retired (organisation's rule)
        code = await cost_centre_problem(
            session, centre, current=None if current is None else current.cost_centre_id
        )
        if code is not None:
            problems.append(Problem("cost_centre_id", code))
    contract = given.get("contract_id")
    if contract is not None:
        found = (await procurement.contract_refs(session, subject, [contract]))[contract]
        if found.gone or found.restricted:
            problems.append(Problem("contract_id", "not_found"))
    return problems, order


async def _type_of(session: AsyncSession, type_id: uuid.UUID | None) -> SoftwareLicenceType | None:
    found: SoftwareLicenceType | None = await _live(
        session, SoftwareLicenceType, type_id, lock="share"
    )
    return found


async def _seal(
    session: AsyncSession, settings: Settings | None, licence_id: uuid.UUID, keys: Sequence[str]
) -> str | None:
    if not keys:
        return None
    cipher = field_cipher_for(session, _settings(session, settings))
    return await cipher.seal(KEYS, _binding(licence_id), json.dumps(list(keys)))


async def create_licence(
    session: AsyncSession,
    subject: Subject,
    values: Mapping[str, Any],  # Any: the request's JSON
    *,
    source: Source,
    settings: Settings | None = None,
) -> SoftwareLicence:
    """A licence added by hand (REQ-SAM-010); its keys sealed (REQ-SAM-011)."""
    _require(subject, MANAGE)
    if MONEY_FIELDS & set(values):
        _require(subject, VIEW_FINANCIALS)  # D-164: refused, never silently dropped
    cleaned, problems = _licence_values(values)
    for field in ("title_id", "licence_type_id"):
        if cleaned.get(field) is None and not any(p.field == field for p in problems):
            problems.append(Problem(field, "required"))
    kind = await _type_of(session, cleaned.get("licence_type_id"))
    if kind is None and cleaned.get("licence_type_id") is not None:
        problems.append(Problem("licence_type_id", "not_found"))
    keys: list[str] = []
    if "keys" in values:
        keys, found = rules.clean_keys(values["keys"])
        problems += [Problem(f, c) for f, c in found]
    if kind is not None:
        problems += [
            Problem(f, c)
            for f, c in rules.licence_problems(cleaned, rules.Allowance(kind.allowance))
        ]
    links, order = await _link_problems(session, subject, cleaned, cleaned, None)
    problems += links
    _refuse(problems)
    licence_id = new_id()
    row = SoftwareLicence(
        id=licence_id,
        tenant_id=_tenant(session),
        created_by=subject.user_id,
        display_id=await next_display_id(session, PREFIX),
        kind=cleaned.get("kind", rules.LicenceKind.STANDARD.value),
        org_wide=cleaned.get("org_wide", True),
        purchase_order_id=order,
        keys_sealed=await _seal(session, settings, licence_id, keys),
        key_count=len(keys),
        **{f: v for f, v in cleaned.items() if f not in {"kind", "org_wide", "purchase_order_id"}},
    )
    session.add(row)
    await session.flush()
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=row.id,
        version=row.version,
        kind="created",
        changes=[
            *(
                Change(f, None, _json(getattr(row, f)))
                for f in LICENCE_FIELDS
                if getattr(row, f) not in (None, False)
            ),
            *([Change("key_count", None, len(keys))] if keys else []),
        ],
        source=source,
    )
    await _licence_changed(session, row, "created", [*LICENCE_FIELDS, "key_count"])
    return row


async def update_licence(  # noqa: C901, PLR0913 - the change and its context, explicit
    session: AsyncSession,
    subject: Subject,
    licence_id: uuid.UUID,
    values: Mapping[str, Any],  # Any: the request's JSON
    *,
    expected_version: int,
    source: Source,
    settings: Settings | None = None,
) -> SoftwareLicence:
    """Change the fields sent (If-Match). `keys`, when sent, replaces every key."""
    _require(subject, MANAGE)
    if MONEY_FIELDS & set(values):
        _require(subject, VIEW_FINANCIALS)
    row = await licence(session, subject, licence_id, lock=True)
    if _stale(row, expected_version):
        raise await stale_version(
            session, row, expected_version=expected_version, record_type=RECORD_TYPE,
            record_id=row.id,
        )  # fmt: skip
    cleaned, problems = _licence_values(values)
    for field in ("title_id", "licence_type_id"):
        if field in cleaned and cleaned[field] is None:
            problems.append(Problem(field, "required"))
    merged = {f: getattr(row, f) for f in LICENCE_FIELDS} | cleaned
    kind = await _type_of(session, merged["licence_type_id"])
    if kind is None:
        problems.append(Problem("licence_type_id", "not_found"))
    else:
        problems += [
            Problem(f, c)
            for f, c in rules.licence_problems(merged, rules.Allowance(kind.allowance))
        ]
    keys: list[str] | None = None
    if "keys" in values:
        keys, found = rules.clean_keys(values["keys"])
        problems += [Problem(f, c) for f, c in found]
    links, order = await _link_problems(session, subject, merged, cleaned, row)
    problems += links
    _refuse(problems)
    changes = [
        Change(f, _json(getattr(row, f)), _json(v))
        for f, v in cleaned.items()
        if getattr(row, f) != v
    ]
    if order != row.purchase_order_id:
        row.purchase_order_id = order
    if keys is not None:
        # Keys are compared by count only: their values never leave the cipher (REQ-SAM-011).
        changes.append(Change("key_count", row.key_count, len(keys)))
        row.keys_sealed = await _seal(session, settings, row.id, keys)
        row.key_count = len(keys)
    if not changes:
        return row
    for change in changes:
        if change.field != "key_count":
            setattr(row, change.field, cleaned[change.field])
    row.version += 1
    row.updated_by = subject.user_id
    await session.flush()
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=row.id,
        version=row.version,
        kind="updated",
        changes=changes,
        source=source,
    )
    await _licence_changed(session, row, "updated", [c.field for c in changes])
    return row


async def delete_licence(
    session: AsyncSession,
    subject: Subject,
    licence_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> None:
    """Move a licence to the trash (If-Match); refused while an upgrade names it or it holds seats.

    A trashed licence with live allocations would leave installations counted as licensed by
    a licence nobody can see (WP-065 L5, lane B's #1016 review): release the seats first.
    """
    _require(subject, MANAGE)
    row = await licence(session, subject, licence_id, lock=True)
    if _stale(row, expected_version):
        raise await stale_version(
            session, row, expected_version=expected_version, record_type=RECORD_TYPE,
            record_id=row.id,
        )  # fmt: skip
    upgrades = await session.scalar(
        select(func.count())
        .select_from(SoftwareLicence)
        .where(SoftwareLicence.upgrades_id == row.id, SoftwareLicence.deleted_at.is_(None))
    )
    if upgrades:
        raise Conflict(code="software_licence_upgraded", params={"count": int(upgrades)})
    allocated = await session.scalar(
        select(func.count())
        .select_from(SoftwareAllocation)
        .where(
            SoftwareAllocation.licence_id == row.id,
            SoftwareAllocation.released_at.is_(None),
            SoftwareAllocation.deleted_at.is_(None),
        )
    )
    if allocated:
        raise Conflict(code="software_licence_allocated", params={"count": int(allocated)})
    row.deleted_at = system_clock.now()
    row.version += 1
    row.updated_by = subject.user_id
    await session.flush()
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=row.id,
        version=row.version,
        kind="deleted",
        changes=[],
        source=source,
    )
    await _licence_changed(session, row, "deleted", [])


async def restore_licence(
    session: AsyncSession, subject: Subject, licence_id: uuid.UUID, *, source: Source
) -> SoftwareLicence:
    """Back from the trash exactly as it was (BID-046): its seats, keys and number unchanged.

    Its seats come back free: a licence holding seats can't be trashed (delete_licence), so none
    were allocated while it was away. Refused, in words, while its title or licence type is in the
    trash, or the licence it upgrades is. A removed cost centre can't be named: the cost centre
    count includes the trash (D-231), so one a trashed licence names is never removed.
    """
    _require(subject, MANAGE)
    row = await session.scalar(
        select(SoftwareLicence)
        .where(SoftwareLicence.id == licence_id, SoftwareLicence.deleted_at.is_not(None))
        .with_for_update()
    )
    if row is None:
        raise NotFound(code="software_licence_not_found")
    if await _live(session, SoftwareTitle, row.title_id, lock="share") is None:
        raise Conflict(code="software_licence_restore_title_gone")
    if await _live(session, SoftwareLicenceType, row.licence_type_id, lock="share") is None:
        raise Conflict(code="software_licence_restore_type_gone")
    if row.upgrades_id is not None and (
        await _live(session, SoftwareLicence, row.upgrades_id, lock="share") is None
    ):
        raise Conflict(code="software_licence_restore_upgrade_gone")
    row.deleted_at = None
    row.version += 1
    row.updated_by = subject.user_id
    await session.flush()
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=row.id,
        version=row.version,
        kind="restored",
        changes=[],
        source=source,
    )
    await _licence_changed(session, row, "restored", [])
    return row


async def cost_centre_count_of(session: AsyncSession, cost_centre_id: uuid.UUID) -> int:
    """How many licences name a cost centre, the trash's too (D-231, as assets count theirs).

    A trashed licence can come back: it must never come back naming a removed cost centre.
    """
    count = await session.scalar(
        select(func.count()).where(SoftwareLicence.cost_centre_id == cost_centre_id)
    )
    return int(count or 0)


async def reveal_keys(
    session: AsyncSession,
    subject: Subject,
    licence_id: uuid.UUID,
    *,
    settings: Settings | None = None,
) -> list[str] | None:
    """The licence's keys in clear (REQ-SAM-011 AC2): `software.reveal_keys`; the route audits it.

    None when the stored value can't be opened (the cipher logs and counts that, never the value).
    """
    _require(subject, VIEW)
    _require(subject, REVEAL)
    row = await licence(session, subject, licence_id)
    if row.keys_sealed is None:
        return []
    cipher = field_cipher_for(session, _settings(session, settings))
    opened = await cipher.open(KEYS, _binding(row.id), row.keys_sealed)
    if opened is None:
        return None
    found = json.loads(opened)
    return [str(k) for k in found] if isinstance(found, list) else None


@dataclass(frozen=True, slots=True)
class LicenceNames:
    """What a licence list row shows by name (WP-065 L2's table, the design target).

    The purchase order's number comes through lane B's port: `po_restricted` when the reader may
    not see orders, so the screen says so rather than showing an order it can't open.
    """

    title: str | None = None
    version_label: str | None = None
    manufacturer: str | None = None
    vendor: str | None = None
    vendor_restricted: bool = False
    purchase_order_display_id: str | None = None
    po_restricted: bool = False
    # BID-046: the owner's name (identity's own masking, D-180) and the contract's reference
    # through procurement's port: restricted without contracts.view, never its name or ID then.
    owner: str | None = None
    contract: str | None = None
    contract_restricted: bool = False


async def licence_names(
    session: AsyncSession, subject: Subject, rows: Sequence[SoftwareLicence]
) -> dict[uuid.UUID, LicenceNames]:
    """The names a page of licences shows: one read per kind, never one per row."""
    if not rows:
        return {}
    named = await session.execute(
        select(
            SoftwareTitle.id,
            SoftwareTitle.name,
            SoftwareTitle.version_label,
            SoftwareManufacturer.display_name,
            SoftwareManufacturer.name,
        )
        .outerjoin(SoftwareManufacturer, SoftwareManufacturer.id == SoftwareTitle.manufacturer_id)
        .where(SoftwareTitle.id.in_({r.title_id for r in rows}))
    )
    titles = {
        title_id: (name, version, maker_display or maker_name)
        for title_id, name, version, maker_display, maker_name in named
    }
    sees_vendors = subject.holds(VENDORS_VIEW)
    vendors = (
        await procurement.vendor_names(
            session, [r.vendor_id for r in rows if r.vendor_id is not None]
        )
        if sees_vendors
        else {}
    )
    lines = await procurement.purchase_order_lines(
        session,
        subject,
        [r.purchase_order_line_id for r in rows if r.purchase_order_line_id is not None],
    )
    owners = await user_names(session, [str(r.owner_id) for r in rows if r.owner_id is not None])
    contracts = await procurement.contract_refs(
        session, subject, [r.contract_id for r in rows if r.contract_id is not None]
    )
    found: dict[uuid.UUID, LicenceNames] = {}
    for row in rows:
        title = titles.get(row.title_id)
        ref = None if row.contract_id is None else contracts.get(row.contract_id)
        line = None if row.purchase_order_line_id is None else lines.get(row.purchase_order_line_id)
        found[row.id] = LicenceNames(
            title=None if title is None else title[0],
            version_label=None if title is None else title[1],
            manufacturer=None if title is None else title[2],
            vendor=None if row.vendor_id is None else vendors.get(str(row.vendor_id)),
            vendor_restricted=row.vendor_id is not None and not sees_vendors,
            purchase_order_display_id=(
                None if line is None or line.restricted else line.purchase_order_display_id
            ),
            po_restricted=line is not None and line.restricted,
            owner=None if row.owner_id is None else owners.get(str(row.owner_id)),
            contract=None if ref is None or ref.restricted or ref.gone else _contract_text(ref),
            contract_restricted=ref is not None and ref.restricted,
        )
    return found


def _contract_text(ref: procurement.ContractRef) -> str:
    """A contract as a licence shows it: its number and name."""
    return " · ".join(part for part in (ref.display_id, ref.name) if part)


async def _licence_changed(
    session: AsyncSession, row: SoftwareLicence, change: LicenceChange, fields: Sequence[str]
) -> None:
    """The outbox event: the licence and its title's IDs and changed field names only (rule 5c)."""
    await record_event(
        session,
        SoftwareLicenceChanged(
            licence_id=row.id, title_id=row.title_id, change=change, changed_fields=list(fields)
        ),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )


__all__ = [
    "KEYS",
    "LICENCE_LIST_FIELDS",
    "MONEY_FIELDS",
    "RECORD_TYPE",
    "REVEAL",
    "LicenceNames",
    "cost_centre_count_of",
    "create_licence",
    "create_licence_type",
    "delete_licence",
    "delete_licence_type",
    "ensure_licence_types",
    "licence",
    "licence_names",
    "licence_rows",
    "licence_types",
    "restore_licence",
    "reveal_keys",
    "sees_money",
    "update_licence",
    "update_licence_type",
]
