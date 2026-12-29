"""Vendors (REQ-PUR-001; WP-049a s2, the minimal procurement module; WP-054 adds the rest).

Anyone with `vendors.view` reads them (asset and, later, contract and purchase forms pick one).
`vendors.create` adds one, also inline from another form (AC3); `vendors.manage` changes and
deletes them. An inactive vendor stays on the records that name it but cannot be picked on new
ones (AC2). A vendor that records still name cannot be deleted: the modules that point at
vendors say how many rows use one (`register_vendor_usage`). Every save keeps field history and
writes its event to the outbox in the same transaction; changes need the version read.
"""

import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import SESSION_TENANT_KEY
from app.core.errors import Conflict, FieldError, NotFound, PermissionDenied, ValidationFailed
from app.modules.identity_access import Subject, user_names
from app.modules.procurement.domain.vendor_finance import clean_vendor_details
from app.modules.procurement.domain.vendors import Problem, clean_vendor
from app.modules.procurement.events import VendorAction, VendorChanged
from app.modules.procurement.infra.models import Vendor, VendorCategoryLink
from app.modules.procurement.service import vendor_bank
from app.modules.procurement.service import vendor_categories as categories
from app.modules.procurement.service import vendor_contacts as contacts
from app.shared.api.filters import FieldType, FilterField, ResourceFields
from app.shared.erasure import ERASED_ON_REQUEST
from app.shared.events import record_event
from app.shared.history import Change, Source, record_changes
from app.shared.history.conflicts import stale_version
from app.shared.ids import new_id

VIEW = "vendors.view"
CREATE = "vendors.create"
MANAGE = "vendors.manage"
RECORD_TYPE = "vendor"

VENDOR_FIELDS = ResourceFields(
    name="vendors",
    fields={
        "name": FilterField(Vendor.name, FieldType.STRING, sortable=True),
        "currency": FilterField(Vendor.currency, FieldType.STRING),
        "is_active": FilterField(Vendor.is_active, FieldType.BOOLEAN),
        # Item 34 (VMQA-84): in-house or outside, the vendor manager, and a category (any of a
        # vendor's several).
        "kind": FilterField(Vendor.kind, FieldType.STRING),
        "owner_id": FilterField(Vendor.owner_id, FieldType.UUID),
        "category_id": FilterField(
            select(VendorCategoryLink.category_id)
            .where(VendorCategoryLink.vendor_id == Vendor.id)
            .limit(1)
            .scalar_subquery(),
            FieldType.UUID,
        ),
        "updated_at": FilterField(Vendor.updated_at, FieldType.DATETIME, sortable=True),
        "created_at": FilterField(Vendor.created_at, FieldType.DATETIME, sortable=True),
    },
    id_column=Vendor.id,
    default_sort=("name",),
)

# How many rows of another module name a vendor (assets now; contracts and orders in WP-054).
VendorUsage = Callable[[AsyncSession, uuid.UUID], Awaitable[int]]
_USAGE: list[VendorUsage] = []


class PermissionHolders(Protocol):
    """Who holds a permission (identity_access's policy service): the manager reads vendors."""

    async def user_holds(
        self, session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID, permission: str
    ) -> bool:
        """Whether one user holds the permission."""
        ...


def register_vendor_usage(counter: VendorUsage) -> None:
    """Called once at import by a module whose records name vendors."""
    if counter not in _USAGE:
        _USAGE.append(counter)


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


def _require(subject: Subject, permission: str) -> None:
    if not subject.holds(permission):
        raise PermissionDenied(params={"permission": permission})


async def _name_taken(session: AsyncSession, name: str, other_than: uuid.UUID | None) -> bool:
    statement = select(Vendor.id).where(
        func.lower(Vendor.name) == name.lower(), Vendor.deleted_at.is_(None)
    )
    if other_than is not None:
        statement = statement.where(Vendor.id != other_than)
    return await session.scalar(statement.limit(1)) is not None


async def _saved(  # noqa: PLR0913 - one save: what, who, the changes, how, where from, why
    session: AsyncSession,
    subject: Subject | None,
    row: Vendor,
    changes: list[Change],
    *,
    action: VendorAction,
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
        kind=action,
        changes=changes,
        source=source,
        reason=reason,
    )
    await record_event(
        session,
        VendorChanged(
            vendor_id=row.id, action=action, changed_fields=sorted({c.field for c in changes})
        ),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )


async def _locked(session: AsyncSession, vendor_id: uuid.UUID) -> Vendor:
    row = await session.scalar(
        select(Vendor).where(Vendor.id == vendor_id, Vendor.deleted_at.is_(None)).with_for_update()
    )
    if row is None:
        raise NotFound(code="vendor_not_found")
    return row


def rows(subject: Subject) -> Select[Vendor]:
    """The live vendors the subject may list (all of the tenant's, with vendors.view)."""
    _require(subject, VIEW)
    return select(Vendor).where(Vendor.deleted_at.is_(None))


async def get_vendor(session: AsyncSession, subject: Subject, vendor_id: uuid.UUID) -> Vendor:
    """One live vendor."""
    _require(subject, VIEW)
    row = await session.scalar(
        select(Vendor).where(Vendor.id == vendor_id, Vendor.deleted_at.is_(None))
    )
    if row is None:
        raise NotFound(code="vendor_not_found")
    return row


async def _owner_problem(
    session: AsyncSession, subject: Subject, owner: uuid.UUID | None, holders: PermissionHolders
) -> FieldError | None:
    """Item 34: the vendor manager must be a person of the tenant who may read vendors."""
    if owner is None:
        return None
    if str(owner) not in await user_names(session, [str(owner)]):
        return _field_error("owner_id", "unknown_value")
    if not await holders.user_holds(session, subject.tenant_id, owner, VIEW):
        return _field_error("owner_id", "vendor_owner_not_allowed")
    return None


def _field_error(field: str, code: str, **params: Any) -> FieldError:  # noqa: ANN401 - params
    return FieldError(
        field=f"body.{field}", code=code, message_key=f"errors.field.{code}", params=params
    )


async def _extra_problems(  # noqa: PLR0913 - the save's parts, explicit
    session: AsyncSession,
    subject: Subject,
    cleaned: Mapping[str, Any],
    *,
    category_ids: Sequence[uuid.UUID] | None,
    current: Vendor | None,
    holders: PermissionHolders | None,
) -> list[FieldError]:
    """The manager and the categories, which need the database (item 34)."""
    errors: list[FieldError] = []
    owner_changes = "owner_id" in cleaned and (
        current is None or cleaned["owner_id"] != current.owner_id
    )
    if owner_changes and holders is not None:
        found = await _owner_problem(session, subject, cleaned["owner_id"], holders)
        if found is not None:
            errors.append(found)
    if category_ids is not None:
        had = (
            []
            if current is None
            else (await categories.categories_of(session, [current.id]))[current.id]
        )
        errors += await categories.category_problems(session, category_ids, had)
    return errors


def _all_problems(problems: list[Problem], extra: list[FieldError]) -> None:
    errors = [_field_error(p.field, p.code, **dict(p.params)) for p in problems] + extra
    if errors:
        raise ValidationFailed(errors=errors)


def _cleaned(
    subject: Subject, values: Mapping[str, Any]
) -> tuple[dict[str, Any], dict[str, Any], list[Problem]]:
    """The vendor's plain fields, its bank fields (403 without the bank right), and problems.

    Item 34 S3: tax numbers, terms and the structured address are plain columns; the bank
    fields go through `vendor_bank` (sealed IBAN, redacted history).
    """
    cleaned, problems = clean_vendor(values)
    details, found = clean_vendor_details(values)
    bank, bank_found = vendor_bank.check_bank_details(subject, values)
    return {**cleaned, **details}, bank, [*problems, *found, *bank_found]


def _contact_columns(cleaned: dict[str, Any]) -> dict[str, str | None]:
    """The old contact columns sent, taken out of the vendor's own values.

    They go to the primary contact, never to the vendor's columns or history (a contact is a
    person: item 34, Haider's option a).
    """
    return {c: cleaned.pop(c) for c in contacts.VENDOR_COLUMNS if c in cleaned}


async def create_vendor(  # noqa: PLR0913 - the values, the categories, the holders port, source
    session: AsyncSession,
    subject: Subject,
    values: Mapping[str, Any],
    *,
    source: Source,
    category_ids: Sequence[uuid.UUID] | None = None,
    holders: PermissionHolders | None = None,
    settings: Settings | None = None,
) -> Vendor:
    """A new, active vendor (vendors.create, also inline from another form: AC3).

    Item 34: its kind, manager and categories may come with it; an inline add from another form
    sends none of them.
    """
    _require(subject, CREATE)
    cleaned, bank, problems = _cleaned(subject, values)
    if "name" not in cleaned and not any(p.field == "name" for p in problems):
        problems.append(Problem("name", "required"))
    if "name" in cleaned and await _name_taken(session, cleaned["name"], None):
        problems.append(Problem("name", "vendor_name_taken"))
    extra = await _extra_problems(
        session, subject, cleaned, category_ids=category_ids, current=None, holders=holders
    )
    _all_problems(problems, extra)
    contact = _contact_columns(cleaned)
    row = Vendor(
        id=new_id(),
        tenant_id=_tenant(session),
        created_by=subject.user_id,
        **{"is_active": True, **cleaned},
    )
    session.add(row)
    await session.flush()
    changes = [
        Change(k, None, str(v) if isinstance(v, uuid.UUID) else v)
        for k, v in cleaned.items()
        if v is not None
    ]
    if category_ids:
        _, after = await categories.set_categories(session, subject, row.id, category_ids)
        changes.append(Change("categories", None, [str(c) for c in after]))
    changes += await vendor_bank.apply_bank_details(session, row, bank, settings=settings)
    await _saved(session, subject, row, changes, action="created", source=source)
    if contact:  # still version 1: one save
        await contacts.primary_from_vendor_columns(
            session, subject, row, contact, source=source, bump=False
        )
    return row


async def update_vendor(  # noqa: PLR0913 - the If-Match, the source, categories and holders
    session: AsyncSession,
    subject: Subject,
    vendor_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    expected_version: int,
    source: Source,
    category_ids: Sequence[uuid.UUID] | None = None,
    holders: PermissionHolders | None = None,
    settings: Settings | None = None,
) -> Vendor:
    """Change the fields sent (vendors.manage). Making a vendor inactive keeps it on records.

    Item 34: `category_ids` replaces the vendor's categories (None: unchanged); a retired
    category it already has may stay, a new one must be active.
    """
    _require(subject, MANAGE)
    row = await _locked(session, vendor_id)
    if row.version != expected_version:
        raise await stale_version(
            session,
            row,
            expected_version=expected_version,
            record_type=RECORD_TYPE,
            record_id=row.id,
        )
    cleaned, bank, problems = _cleaned(subject, values)
    if "name" in cleaned and await _name_taken(session, cleaned["name"], row.id):
        problems.append(Problem("name", "vendor_name_taken"))
    extra = await _extra_problems(
        session, subject, cleaned, category_ids=category_ids, current=row, holders=holders
    )
    _all_problems(problems, extra)
    contact = _contact_columns(cleaned)
    changes: list[Change] = []
    for field, value in cleaned.items():
        if getattr(row, field) != value:
            old = getattr(row, field)
            changes.append(
                Change(
                    field,
                    str(old) if isinstance(old, uuid.UUID) else old,
                    str(value) if isinstance(value, uuid.UUID) else value,
                )
            )
            setattr(row, field, value)
    if category_ids is not None:
        before, after = await categories.set_categories(session, subject, row.id, category_ids)
        if before != after:
            changes.append(Change("categories", [str(c) for c in before], [str(c) for c in after]))
    changes += await vendor_bank.apply_bank_details(session, row, bank, settings=settings)
    if changes:
        await _saved(session, subject, row, changes, action="updated", source=source)
    if contact:
        await contacts.primary_from_vendor_columns(
            session, subject, row, contact, source=source, bump=not changes
        )
    return row


async def delete_vendor(
    session: AsyncSession,
    subject: Subject,
    vendor_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> None:
    """To the trash (vendors.manage); refused while records name it (409 `vendor_in_use`)."""
    _require(subject, MANAGE)
    row = await _locked(session, vendor_id)
    if row.version != expected_version:
        raise await stale_version(
            session,
            row,
            expected_version=expected_version,
            record_type=RECORD_TYPE,
            record_id=row.id,
        )
    used = sum([await count(session, row.id) for count in _USAGE])
    if used:
        raise Conflict(code="vendor_in_use", params={"used": used})
    row.deleted_at = datetime.now(UTC)
    deleted = Change("deleted", old=False, new=True)
    await _saved(session, subject, row, [deleted], action="deleted", source=source)


async def hand_over_manager(
    session: AsyncSession, row: Vendor, person_id: uuid.UUID, successor_id: uuid.UUID
) -> None:
    """An erased person's vendors pass to their successor (ADR-052 §4, D4), as a system change.

    Item 34: the vendor manager receives scorecards and reminders, so the vendor keeps one; the
    erasure port's step (`person_data`), with reason `erased_on_request`, trashed ones too.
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


# --- the public interface for other modules ---------------------------------------------------


async def vendor_problem(
    session: AsyncSession, vendor_id: uuid.UUID, *, current: uuid.UUID | None = None
) -> str | None:
    """Why `vendor_id` cannot be set on a record (a code), or None.

    `current` is the record's vendor now, which may stay even when inactive (AC2). Codes:
    vendor_not_found, vendor_inactive.
    """
    active = await session.scalar(
        select(Vendor.is_active).where(Vendor.id == vendor_id, Vendor.deleted_at.is_(None))
    )
    if active is None:
        return "vendor_not_found"
    if not active and vendor_id != current:
        return "vendor_inactive"
    return None


async def find_vendor(session: AsyncSession, name: str) -> Vendor | None:
    """The live vendor of this name, case and spacing aside (imports match rows by it)."""
    wanted = " ".join(name.split()).lower()
    if not wanted:
        return None
    found: Vendor | None = await session.scalar(
        select(Vendor).where(func.lower(Vendor.name) == wanted, Vendor.deleted_at.is_(None))
    )
    return found


async def find_vendors(session: AsyncSession, names: Sequence[str]) -> dict[str, uuid.UUID]:
    """The live vendors of these names in one query (an import's batch, WP-049b S4c).

    Keyed by `lower(name)` as the database lowers it, so `found.get(wanted)` with `wanted`
    spaced and lowered as `find_vendor` does gives exactly the vendor `find_vendor` would.
    """
    wanted = sorted({" ".join(name.split()).lower() for name in names} - {""})
    if not wanted:
        return {}
    rows = await session.execute(
        select(func.lower(Vendor.name), Vendor.id)
        .where(func.lower(Vendor.name).in_(wanted), Vendor.deleted_at.is_(None))
        .order_by(Vendor.id)
    )
    found: dict[str, uuid.UUID] = {}
    for lowered, vendor_id in rows:
        found.setdefault(lowered, vendor_id)
    return found


async def find_vendor_id(session: AsyncSession, name: str) -> uuid.UUID | None:
    """The ID of the live vendor of this name (an asset import's vendor column)."""
    found = await find_vendor(session, name)
    return None if found is None else found.id


async def vendor_names(session: AsyncSession, vendor_ids: Sequence[uuid.UUID]) -> dict[str, str]:
    """{vendor id: name} for display (deleted vendors too: old records still name them)."""
    if not vendor_ids:
        return {}
    found = await session.execute(
        select(Vendor.id, Vendor.name).where(Vendor.id.in_(set(vendor_ids)))
    )
    return {str(row.id): row.name for row in found}


async def vendor_report_names(
    session: AsyncSession, values: Sequence[str], language: str, field: str
) -> Mapping[str, str]:
    """Vendor names for report files (the reporting port's resolver; one name per vendor)."""
    del language, field
    ids: list[uuid.UUID] = []
    for value in values:
        try:
            ids.append(uuid.UUID(value))
        except ValueError:
            continue
    return await vendor_names(session, ids)
