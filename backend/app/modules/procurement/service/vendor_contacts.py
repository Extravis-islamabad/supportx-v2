"""A vendor's contacts (item 34, VMQA-84 S1; Haider Q4).

Several per vendor, at most one live primary. Anyone with `vendors.view` reads them; adding,
changing, removing and erasing need `vendors.manage`. Contacts are people: a support session
gets their e-mail and phone withheld (D-180, `contacts_masked`), names as its grant says, and
they never go into an AI prompt (D-207). The primary contact is mirrored onto the vendor's own
contact_person / email / phone columns, which older readers still use until a contract
migration after 30 Jan.

Erasure (Haider Q4): the personal fields are blanked in place and `erased_at` set; the route
audits `vendor_contact.erased` with IDs only. The contact stays as "Erased contact" so the
vendor's history still reads in order. No contact's personal values are ever written to field
history: a contact's lines carry its ID only, and the mirrored vendor columns are not recorded.
Values sent to the vendor's old contact_person / email / phone (API clients, the asset import) go
to its primary contact the same way (`primary_from_vendor_columns`).

Vendor history from before item 34, when those columns were edited on the vendor itself, still
held the values: Haider's option (a), 12-28, blanks them too when a contact is erased, through
the migrator-owned `procurement_erase_vendor_contact_history` (9001; the app role cannot change
history), bound to that erased contact. The audit log keeps only that the erasure happened.
"""

import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.core.errors import Conflict, FieldError, NotFound, PermissionDenied, ValidationFailed
from app.modules.identity_access import Subject, contacts_masked, names_masked
from app.modules.procurement.domain import vendors as rules
from app.modules.procurement.events import VendorContactChange, VendorContactChanged
from app.modules.procurement.infra.models import Vendor, VendorContact
from app.shared.events import record_event
from app.shared.history import Change, Source, record_changes
from app.shared.history.conflicts import stale_version
from app.shared.ids import new_id

VIEW = "vendors.view"
MANAGE = "vendors.manage"
RECORD_TYPE = "vendor"  # a contact's lines sit on the vendor's history
# The vendor's old contact columns and the primary contact's field each one mirrors.
VENDOR_COLUMNS: Mapping[str, str] = {"contact_person": "name", "email": "email", "phone": "phone"}
_ERASE_HISTORY = text("SELECT procurement_erase_vendor_contact_history(:contact)")


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


def _require(subject: Subject, permission: str) -> None:
    if not subject.holds(permission):
        raise PermissionDenied(params={"permission": permission})


def _refuse(problems: list[rules.Problem]) -> None:
    if problems:
        raise ValidationFailed(
            errors=[
                FieldError(
                    field=f"body.{p.field}",
                    code=p.code,
                    message_key=f"errors.field.{p.code}",
                    params=dict(p.params),
                )
                for p in problems
            ]
        )


async def _vendor(session: AsyncSession, vendor_id: uuid.UUID, *, lock: bool) -> Vendor:
    query = select(Vendor).where(Vendor.id == vendor_id, Vendor.deleted_at.is_(None))
    row = await session.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise NotFound(code="vendor_not_found")
    return row


async def _contact(
    session: AsyncSession, vendor_id: uuid.UUID, contact_id: uuid.UUID
) -> VendorContact:
    row = await session.scalar(
        select(VendorContact)
        .where(
            VendorContact.id == contact_id,
            VendorContact.vendor_id == vendor_id,
            VendorContact.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound(code="vendor_contact_not_found")
    return row


def shown(session: AsyncSession, row: VendorContact) -> dict[str, Any]:
    """A contact as this request may see it: e-mail and phone withheld for support (D-180).

    `masked` lists what was withheld, so the screen says "Hidden" rather than showing a blank.
    """
    masked: list[str] = []
    values: dict[str, Any] = {
        "name": row.name,
        "job_title": row.job_title,
        "email": row.email,
        "phone": row.phone,
        "notes": row.notes,
    }
    if contacts_masked(session):
        for field in ("email", "phone", "notes"):
            if values[field] is not None:
                values[field] = None
                masked.append(field)
    if names_masked(session) and values["name"] is not None:
        values["name"] = None
        masked.append("name")
    return {**values, "masked": masked}


async def list_contacts(
    session: AsyncSession, subject: Subject, vendor_id: uuid.UUID
) -> list[VendorContact]:
    """The vendor's live contacts, the primary first, then by name (vendors.view)."""
    _require(subject, VIEW)
    await _vendor(session, vendor_id, lock=False)
    found = await session.scalars(
        select(VendorContact)
        .where(VendorContact.vendor_id == vendor_id, VendorContact.deleted_at.is_(None))
        .order_by(
            VendorContact.is_primary.desc(),
            VendorContact.erased_at.is_not(None),
            VendorContact.name,
            VendorContact.id,
        )
    )
    return list(found)


async def _mirror_primary(session: AsyncSession, vendor: Vendor) -> None:
    """The vendor's own contact columns from its primary contact (none: cleared).

    Not recorded in field history: the values are a person's, and the contact's own line says
    what changed.
    """
    primary = await session.scalar(
        select(VendorContact).where(
            VendorContact.vendor_id == vendor.id,
            VendorContact.is_primary,
            VendorContact.deleted_at.is_(None),
        )
    )
    wanted = {
        "contact_person": None if primary is None else primary.name,
        "email": None if primary is None else primary.email,
        "phone": None if primary is None else primary.phone,
    }
    for field, value in wanted.items():
        if getattr(vendor, field) != value:
            setattr(vendor, field, value)


async def _saved(  # noqa: PLR0913 - one contact save: who, the vendor, the contact, what, how
    session: AsyncSession,
    subject: Subject,
    vendor: Vendor,
    row: VendorContact,
    fields: list[str],
    *,
    action: VendorContactChange,
    source: Source,
    bump: bool = True,
) -> None:
    """One save: the contact, the vendor's mirrored columns, its history line and two events.

    `bump=False`: the vendor's own save in this request already counted its version.
    """
    row.updated_by = subject.user_id
    await session.flush()
    await _mirror_primary(session, vendor)
    if bump:
        vendor.version += 1
    vendor.updated_by = subject.user_id
    await session.flush()
    # The vendor's history names the contact by ID and what changed, never the values (a
    # contact is a person: an erasure must not leave them in the vendor's history).
    line = Change(f"contact.{action}", None, str(row.id))
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=vendor.id,
        version=vendor.version,
        kind="updated",
        changes=[line],
        source=source,
    )
    await record_event(
        session,
        VendorContactChanged(
            vendor_id=vendor.id, contact_id=row.id, action=action, changed_fields=sorted(fields)
        ),
        aggregate_id=vendor.id,
        aggregate_version=vendor.version,
    )


async def _demote_others(
    session: AsyncSession, vendor_id: uuid.UUID, keep: uuid.UUID | None
) -> None:
    """Make every other live contact of the vendor not primary (one primary at most).

    Called BEFORE the new primary is written: the partial unique index allows one at a time.
    """
    conditions = [
        VendorContact.vendor_id == vendor_id,
        VendorContact.is_primary,
        VendorContact.deleted_at.is_(None),
    ]
    if keep is not None:
        conditions.append(VendorContact.id != keep)
    await session.execute(
        update(VendorContact)
        .where(*conditions)
        .values(is_primary=False, version=VendorContact.version + 1)
    )


async def add_contact(
    session: AsyncSession,
    subject: Subject,
    vendor_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    source: Source,
) -> VendorContact:
    """A new contact on the vendor (vendors.manage); the first one is its primary."""
    _require(subject, MANAGE)
    vendor = await _vendor(session, vendor_id, lock=True)
    cleaned, problems = rules.clean_contact(values, creating=True)
    _refuse(problems)
    live = await session.scalars(
        select(VendorContact.id).where(
            VendorContact.vendor_id == vendor_id, VendorContact.deleted_at.is_(None)
        )
    )
    count = len(list(live))
    if count >= rules.CONTACTS_MAX:
        raise Conflict(code="vendor_contacts_too_many", params={"max": rules.CONTACTS_MAX})
    primary = bool(cleaned.pop("is_primary", False)) or count == 0
    if primary:
        await _demote_others(session, vendor_id, None)
    row = VendorContact(
        id=new_id(),
        tenant_id=_tenant(session),
        vendor_id=vendor_id,
        is_primary=primary,
        created_by=subject.user_id,
        **cleaned,
    )
    session.add(row)
    await session.flush()
    await _saved(
        session, subject, vendor, row, [*cleaned, "is_primary"], action="added", source=source
    )
    return row


async def update_contact(  # noqa: PLR0913 - the If-Match and the source
    session: AsyncSession,
    subject: Subject,
    vendor_id: uuid.UUID,
    contact_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    expected_version: int,
    source: Source,
) -> VendorContact:
    """Change a contact's fields sent (vendors.manage); an erased contact can't be changed."""
    _require(subject, MANAGE)
    vendor = await _vendor(session, vendor_id, lock=True)
    row = await _contact(session, vendor_id, contact_id)
    if row.version != expected_version:
        raise await stale_version(
            session,
            row,
            expected_version=expected_version,
            record_type=RECORD_TYPE,
            record_id=vendor.id,
        )
    if row.erased_at is not None:
        raise Conflict(code="vendor_contact_erased", params={})
    cleaned, problems = rules.clean_contact(values, creating=False)
    after = {field: getattr(row, field) for field in rules.CONTACT_TEXT} | cleaned
    if not problems and not rules.contact_says_something(after):
        problems.append(rules.Problem("name", "vendor_contact_empty"))
    _refuse(problems)
    if cleaned.get("is_primary") is False and row.is_primary:
        # A vendor keeps a primary while it has contacts: another must be made primary instead.
        raise Conflict(code="vendor_contact_primary_needed", params={})
    changed = [field for field, value in cleaned.items() if getattr(row, field) != value]
    if not changed:
        return row
    if "is_primary" in changed:  # becoming primary: the old one steps down first
        await _demote_others(session, vendor_id, row.id)
    for field in changed:
        setattr(row, field, cleaned[field])
    row.version += 1
    await _saved(session, subject, vendor, row, changed, action="changed", source=source)
    return row


async def remove_contact(  # noqa: PLR0913 - the If-Match and the source
    session: AsyncSession,
    subject: Subject,
    vendor_id: uuid.UUID,
    contact_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> None:
    """Remove a contact (vendors.manage); the next one becomes primary if it was."""
    _require(subject, MANAGE)
    vendor = await _vendor(session, vendor_id, lock=True)
    row = await _contact(session, vendor_id, contact_id)
    if row.version != expected_version:
        raise Conflict(code="version_conflict", params={"current_version": row.version})
    was_primary = row.is_primary
    row.deleted_at = datetime.now(UTC)
    row.is_primary = False
    row.version += 1
    await session.flush()
    if was_primary:
        successor = await session.scalar(
            select(VendorContact)
            .where(
                VendorContact.vendor_id == vendor_id,
                VendorContact.deleted_at.is_(None),
                VendorContact.erased_at.is_(None),
            )
            .order_by(VendorContact.created_at, VendorContact.id)
            .limit(1)
        )
        if successor is not None:
            successor.is_primary = True
            successor.version += 1
    await _saved(session, subject, vendor, row, ["deleted_at"], action="removed", source=source)


async def erase_contact(  # noqa: PLR0913 - the If-Match and the source
    session: AsyncSession,
    subject: Subject,
    vendor_id: uuid.UUID,
    contact_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> VendorContact:
    """Erase a contact's personal data in place (vendors.manage; Haider Q4).

    Name, job title, e-mail, phone and notes are blanked and `erased_at` set (the vendor's
    mirrored columns too, if it was the primary). The route asks for a recent sign-in and audits
    it with IDs only. Erasing twice is a no-op.
    """
    _require(subject, MANAGE)
    vendor = await _vendor(session, vendor_id, lock=True)
    row = await _contact(session, vendor_id, contact_id)
    if row.version != expected_version:
        raise Conflict(code="version_conflict", params={"current_version": row.version})
    if row.erased_at is not None:
        return row
    for field in rules.CONTACT_PERSONAL:
        setattr(row, field, None)
    row.erased_at = datetime.now(UTC)
    row.version += 1
    await session.flush()
    await _saved(
        session,
        subject,
        vendor,
        row,
        list(rules.CONTACT_PERSONAL),
        action="erased",
        source=source,
    )
    # The vendor's older contact history (option a): bound to this now-erased contact.
    await session.execute(_ERASE_HISTORY, {"contact": row.id})
    return row


async def primary_from_vendor_columns(  # noqa: PLR0913 - the vendor, what was sent, how
    session: AsyncSession,
    subject: Subject,
    vendor: Vendor,
    values: Mapping[str, str | None],
    *,
    source: Source,
    bump: bool = True,
) -> None:
    """Values sent to the vendor's old contact columns go to its primary contact.

    The caller (a vendor's create or update) holds the vendor's own right and lock; the columns
    are then mirrored back from the contact, and history names the contact by ID only; one save
    counts one version (`bump=False` when the vendor's own save already did). No live
    primary (or an erased one): a new primary when anything was sent. Clearing every field of
    the primary is refused, as a contact says something; remove it on the vendor page instead.
    """
    wanted = {VENDOR_COLUMNS[column]: value for column, value in values.items()}
    primary = await session.scalar(
        select(VendorContact)
        .where(
            VendorContact.vendor_id == vendor.id,
            VendorContact.is_primary,
            VendorContact.deleted_at.is_(None),
            VendorContact.erased_at.is_(None),
        )
        .with_for_update()
    )
    if primary is None:
        if not any(wanted.values()):
            return
        await _demote_others(session, vendor.id, None)  # an erased primary steps down
        row = VendorContact(
            id=new_id(),
            tenant_id=_tenant(session),
            vendor_id=vendor.id,
            is_primary=True,
            created_by=subject.user_id,
            **wanted,
        )
        session.add(row)
        await session.flush()
        await _saved(
            session,
            subject,
            vendor,
            row,
            [*wanted, "is_primary"],
            action="added",
            source=source,
            bump=bump,
        )
        return
    changed = [field for field, value in wanted.items() if getattr(primary, field) != value]
    if not changed:
        return
    after = {field: getattr(primary, field) for field in rules.CONTACT_TEXT} | wanted
    if not rules.contact_says_something(after):
        column = next(c for c, f in VENDOR_COLUMNS.items() if f in wanted)
        _refuse([rules.Problem(column, "vendor_contact_empty")])
    for field in changed:
        setattr(primary, field, wanted[field])
    primary.version += 1
    await _saved(
        session, subject, vendor, primary, changed, action="changed", source=source, bump=bump
    )
