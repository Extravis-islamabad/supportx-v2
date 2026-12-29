"""Vendor categories (item 34, VMQA-84 S1; Haider Q1 and Q3).

Built-ins by label (hardware, software, services, maintenance, telecom, consulting), made the
first time a tenant's categories are read, as contract types are; a tenant's own with en/ar/ur
names. Anyone with `vendors.view` reads them (lane B's scorecards group by them); anyone with
`vendors.manage` manages them (Haider Q3). A vendor holds several (`vendor_category_links`, set
on the vendor's own save, service/vendors.py). A category in use cannot be removed; retiring it
(`is_active` false) keeps it on the vendors that have it and stops it being offered.
"""

import re
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.core.errors import Conflict, FieldError, NotFound, PermissionDenied, ValidationFailed
from app.modules.identity_access import Subject
from app.modules.procurement.domain import vendors as rules
from app.modules.procurement.events import VendorCategoryChange, VendorCategoryChanged
from app.modules.procurement.infra.models import VendorCategory, VendorCategoryLink
from app.shared.events import record_event
from app.shared.ids import new_id

VIEW = "vendors.view"
MANAGE = "vendors.manage"
NAME_MAX = 100
_API_NAME = re.compile(r"^[a-z][a-z0-9_]{1,62}$")
# Each built-in's tag colour (any of the fixed palette; a tenant may recolour it).
_BUILT_IN_COLOURS: Mapping[str, str] = {
    "hardware": "blue",
    "software": "purple",
    "services": "teal",
    "maintenance": "amber",
    "telecom": "green",
    "consulting": "grey",
}


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


def _require(subject: Subject, permission: str) -> None:
    if not subject.holds(permission):
        raise PermissionDenied(params={"permission": permission})


def _error(field: str, code: str, **params: Any) -> FieldError:  # noqa: ANN401 - label params
    return FieldError(
        field=f"body.{field}", code=code, message_key=f"errors.field.{code}", params=params
    )


async def ensure_categories(session: AsyncSession) -> None:
    """The tenant's built-in categories, once (a concurrent first read inserts nothing twice)."""
    if await session.scalar(select(VendorCategory.id).where(VendorCategory.built_in).limit(1)):
        return
    tenant = _tenant(session)
    for position, code in enumerate(rules.BUILT_IN_CATEGORIES):
        await session.execute(
            insert(VendorCategory)
            .values(
                id=new_id(),
                tenant_id=tenant,
                api_name=code,
                built_in=True,
                names={},
                position=position,
                colour=_BUILT_IN_COLOURS.get(code, "grey"),
            )
            .on_conflict_do_nothing(
                index_elements=["tenant_id", "api_name"],
                index_where=VendorCategory.deleted_at.is_(None),
            )
        )


async def list_categories(session: AsyncSession, subject: Subject) -> list[VendorCategory]:
    """The live categories, built-ins first, in their order (vendors.view)."""
    _require(subject, VIEW)
    await ensure_categories(session)
    found = await session.scalars(
        select(VendorCategory)
        .where(VendorCategory.deleted_at.is_(None))
        .order_by(VendorCategory.position, VendorCategory.api_name)
    )
    return list(found)


def _problems(values: Mapping[str, Any], *, creating: bool, built_in: bool) -> list[FieldError]:
    """A category's fields: a code once, en/ar/ur names (English needed), a palette colour."""
    errors: list[FieldError] = []
    if creating and not _API_NAME.fullmatch(str(values.get("api_name") or "")):
        errors.append(_error("api_name", "invalid_value"))
    if "names" in values:
        names = values["names"] or {}
        if built_in:
            errors.append(_error("names", "vendor_category_built_in"))
        elif not isinstance(names, Mapping) or set(names) - set(rules.CATEGORY_LANGUAGES):
            errors.append(_error("names", "invalid_value"))
        elif not str(names.get("en") or "").strip():
            errors.append(_error("names", "required"))
        elif any(len(str(v)) > NAME_MAX for v in names.values()):
            errors.append(_error("names", "value_too_long", max=NAME_MAX))
    elif creating:
        errors.append(_error("names", "required"))
    if "colour" in values and values["colour"] not in rules.CATEGORY_COLOURS:
        errors.append(_error("colour", "invalid_value"))
    return errors


def _refuse(errors: list[FieldError]) -> None:
    if errors:
        raise ValidationFailed(errors=errors)


async def _saved(
    session: AsyncSession,
    row: VendorCategory,
    action: VendorCategoryChange,
    fields: Sequence[str],
) -> None:
    await session.flush()
    await record_event(
        session,
        VendorCategoryChanged(category_id=row.id, action=action, changed_fields=sorted(fields)),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )


async def create_category(
    session: AsyncSession, subject: Subject, values: Mapping[str, Any]
) -> VendorCategory:
    """A tenant's own category (vendors.manage)."""
    _require(subject, MANAGE)
    await ensure_categories(session)
    _refuse(_problems(values, creating=True, built_in=False))
    api_name = str(values["api_name"])
    taken = await session.scalar(
        select(VendorCategory.id).where(
            VendorCategory.api_name == api_name, VendorCategory.deleted_at.is_(None)
        )
    )
    if taken is not None:
        raise Conflict(code="vendor_category_exists", params={"api_name": api_name})
    names = {k: str(v).strip() for k, v in dict(values["names"]).items() if str(v).strip()}
    row = VendorCategory(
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
    await _saved(session, row, "created", ["api_name", "names", "colour", "position"])
    return row


async def _row(session: AsyncSession, category_id: uuid.UUID) -> VendorCategory:
    row = await session.scalar(
        select(VendorCategory)
        .where(VendorCategory.id == category_id, VendorCategory.deleted_at.is_(None))
        .with_for_update()
    )
    if row is None:
        raise NotFound(code="vendor_category_not_found")
    return row


async def update_category(
    session: AsyncSession,
    subject: Subject,
    category_id: uuid.UUID,
    *,
    expected_version: int,
    changes: Mapping[str, Any],
) -> VendorCategory:
    """Rename (a tenant's own), recolour, reorder or retire a category (If-Match)."""
    _require(subject, MANAGE)
    row = await _row(session, category_id)
    if row.version != expected_version:
        raise Conflict(code="version_conflict", params={"current_version": row.version})
    _refuse(_problems(changes, creating=False, built_in=row.built_in))
    changed: list[str] = []
    if "names" in changes:
        names = {k: str(v).strip() for k, v in dict(changes["names"]).items() if str(v).strip()}
        if names != row.names:
            row.names = names
            changed.append("names")
    for field in ("colour", "position", "is_active"):
        if (
            field in changes
            and changes[field] is not None
            and getattr(row, field) != changes[field]
        ):
            setattr(row, field, changes[field])
            changed.append(field)
    if changed:
        row.version += 1
        row.updated_by = subject.user_id
        await _saved(session, row, "updated", changed)
    return row


async def delete_category(
    session: AsyncSession, subject: Subject, category_id: uuid.UUID, *, expected_version: int
) -> None:
    """Remove a tenant's own category no vendor has (a used one is retired instead)."""
    _require(subject, MANAGE)
    row = await _row(session, category_id)
    if row.version != expected_version:
        raise Conflict(code="version_conflict", params={"current_version": row.version})
    if row.built_in:
        raise Conflict(code="vendor_category_built_in", params={})
    used = await session.scalar(
        select(func.count())
        .select_from(VendorCategoryLink)
        .where(VendorCategoryLink.category_id == row.id)
    )
    if used:
        raise Conflict(code="vendor_category_in_use", params={"count": int(used)})
    row.deleted_at = datetime.now(UTC)
    row.version += 1
    row.updated_by = subject.user_id
    await _saved(session, row, "deleted", ["deleted_at"])


async def category_problems(
    session: AsyncSession, wanted: Sequence[uuid.UUID], current: Sequence[uuid.UUID]
) -> list[FieldError]:
    """Why these categories cannot be set on a vendor: unknown, retired (unless kept), too many."""
    if len(set(wanted)) > rules.CATEGORIES_MAX:
        return [_error("category_ids", "vendor_categories_too_many", max=rules.CATEGORIES_MAX)]
    new = set(wanted) - set(current)
    if not new:
        return []
    rows = await session.execute(
        select(VendorCategory.id, VendorCategory.is_active).where(
            VendorCategory.id.in_(new), VendorCategory.deleted_at.is_(None)
        )
    )
    # From a list of rows: a Result has keys(), so dict(result) would read it as a mapping.
    found = dict(list(rows.tuples()))
    if set(found) != new:
        return [_error("category_ids", "unknown_value")]
    if not all(found.values()):
        return [_error("category_ids", "vendor_category_inactive")]
    return []


async def categories_of(
    session: AsyncSession, vendor_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[uuid.UUID]]:
    """Each vendor's category IDs (every asked vendor is a key; ordered for a stable list)."""
    found: dict[uuid.UUID, list[uuid.UUID]] = {v: [] for v in vendor_ids}
    if not vendor_ids:
        return found
    rows = await session.execute(
        select(VendorCategoryLink.vendor_id, VendorCategoryLink.category_id)
        .where(VendorCategoryLink.vendor_id.in_(set(vendor_ids)))
        .order_by(VendorCategoryLink.vendor_id, VendorCategoryLink.category_id)
    )
    for vendor_id, category_id in rows.tuples():
        found[vendor_id].append(category_id)
    return found


async def set_categories(
    session: AsyncSession, subject: Subject, vendor_id: uuid.UUID, wanted: Sequence[uuid.UUID]
) -> tuple[list[uuid.UUID], list[uuid.UUID]]:
    """Make the vendor's categories `wanted`; the old and new lists, sorted, for its history.

    The caller checked them (`category_problems`) and holds the vendor's lock.
    """
    before = (await categories_of(session, [vendor_id]))[vendor_id]
    after = sorted(set(wanted))
    tenant = _tenant(session)
    for category_id in set(before) - set(after):
        await session.execute(
            delete(VendorCategoryLink).where(
                VendorCategoryLink.vendor_id == vendor_id,
                VendorCategoryLink.category_id == category_id,
            )
        )
    for category_id in set(after) - set(before):
        session.add(
            VendorCategoryLink(
                tenant_id=tenant,
                vendor_id=vendor_id,
                category_id=category_id,
                created_by=subject.user_id,
            )
        )
    await session.flush()
    return sorted(before), after
