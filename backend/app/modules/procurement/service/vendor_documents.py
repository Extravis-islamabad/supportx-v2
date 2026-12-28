"""A vendor's documents and their expiry reminders (item 34, VMQA-84 S2; Haider Q2).

A document has a type (trade licence, tax registration, insurance, NDA, bank letter, other), a
reference, issue and expiry dates and notes. Its files go through the shared files service like
every other owner's (owner `vendor_document`: ClamAV, size and type limits, storage), which asks
`VendorDocumentFileAccess` here who may see or change them. Reading needs `vendors.view`;
adding, changing and removing need `vendors.manage`.

Before a document expires, a reminder at each lead time (`DOCUMENT_REMINDER_DAYS`, 30 and 7)
goes to the vendor manager, else to those who may manage vendors, through the one notification
engine (service/notifications.py). Each lead time is written once per document and expiry date
(a unique key), so a rerun or a restart sends nothing twice; "today" is the tenant's own day.
"""

import uuid
from collections.abc import Mapping
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import SESSION_TENANT_KEY, Database
from app.core.errors import Conflict, FieldError, NotFound, PermissionDenied, ValidationFailed
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules.identity_access import Subject
from app.modules.procurement.domain import vendors as rules
from app.modules.procurement.events import (
    VendorDocumentChange,
    VendorDocumentChanged,
    VendorDocumentExpiring,
)
from app.modules.procurement.infra.models import Vendor, VendorDocument, VendorDocumentReminder
from app.modules.procurement.service.contracts import WHEN_READ_ONLY as CONTRACTS_READ_ONLY
from app.modules.procurement.service.contracts import tenant_today
from app.shared.api.filters import FieldType, FilterField, ResourceFields
from app.shared.events import record_event
from app.shared.files.ports import Action, Actor, Owner, OwnerType
from app.shared.history import Change, Source, record_changes
from app.shared.history.conflicts import stale_version
from app.shared.ids import new_id
from app.shared.reminders import due_reminders
from app.shared.tenants import each_tenant

log = get_logger(__name__)

VIEW = "vendors.view"
MANAGE = "vendors.manage"
RECORD_TYPE = "vendor"  # a document's lines and files sit on its vendor
SWEEP_BATCH = 500
# Paused for a read-only tenant like the contract sweep (D-212); the next writable run catches up.
WHEN_READ_ONLY = CONTRACTS_READ_ONLY


# The expiring view's list: soonest first, filterable by type and vendor.
DOCUMENT_FIELDS = ResourceFields(
    name="vendor_documents",
    fields={
        "expires_on": FilterField(VendorDocument.expires_on, FieldType.DATE, sortable=True),
        "document_type": FilterField(VendorDocument.document_type, FieldType.STRING),
        "vendor_id": FilterField(VendorDocument.vendor_id, FieldType.UUID),
    },
    id_column=VendorDocument.id,
    default_sort=("expires_on",),
)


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


async def _document(
    session: AsyncSession, vendor_id: uuid.UUID, document_id: uuid.UUID
) -> VendorDocument:
    row = await session.scalar(
        select(VendorDocument)
        .where(
            VendorDocument.id == document_id,
            VendorDocument.vendor_id == vendor_id,
            VendorDocument.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound(code="vendor_document_not_found")
    return row


def _plain(value: object) -> object:
    return value.isoformat() if isinstance(value, date) else value


async def _saved(  # noqa: PLR0913 - one save: who, the vendor, the document, what, how, where
    session: AsyncSession,
    subject: Subject,
    vendor: Vendor,
    row: VendorDocument,
    changes: list[Change],
    *,
    action: VendorDocumentChange,
    source: Source,
) -> None:
    """One save: the document, a line on the vendor's history, and its event."""
    row.updated_by = subject.user_id
    vendor.version += 1
    vendor.updated_by = subject.user_id
    await session.flush()
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=vendor.id,
        version=vendor.version,
        kind="updated",
        changes=[Change(f"document.{action}", None, str(row.id)), *changes],
        source=source,
    )
    await record_event(
        session,
        VendorDocumentChanged(
            vendor_id=vendor.id,
            document_id=row.id,
            action=action,
            changed_fields=sorted({c.field for c in changes} - {"document"}),
        ),
        aggregate_id=vendor.id,
        aggregate_version=vendor.version,
    )


async def list_documents(
    session: AsyncSession, subject: Subject, vendor_id: uuid.UUID
) -> list[VendorDocument]:
    """The vendor's live documents, the soonest to expire first (vendors.view)."""
    _require(subject, VIEW)
    await _vendor(session, vendor_id, lock=False)
    found = await session.scalars(
        select(VendorDocument)
        .where(VendorDocument.vendor_id == vendor_id, VendorDocument.deleted_at.is_(None))
        .order_by(
            VendorDocument.expires_on.is_(None),
            VendorDocument.expires_on,
            VendorDocument.document_type,
            VendorDocument.id,
        )
    )
    return list(found)


async def add_document(
    session: AsyncSession,
    subject: Subject,
    vendor_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    source: Source,
) -> VendorDocument:
    """A new document on the vendor (vendors.manage); its files are attached after, by ID."""
    _require(subject, MANAGE)
    vendor = await _vendor(session, vendor_id, lock=True)
    cleaned, problems = rules.clean_document(values, creating=True)
    if not problems and (
        found := rules.dates_problem(cleaned.get("issued_on"), cleaned.get("expires_on"))
    ):
        problems.append(found)
    _refuse(problems)
    count = await session.scalar(
        select(func.count())
        .select_from(VendorDocument)
        .where(VendorDocument.vendor_id == vendor_id, VendorDocument.deleted_at.is_(None))
    )
    if (count or 0) >= rules.DOCUMENTS_MAX:
        raise Conflict(code="vendor_documents_too_many", params={"max": rules.DOCUMENTS_MAX})
    row = VendorDocument(
        id=new_id(),
        tenant_id=_tenant(session),
        vendor_id=vendor_id,
        created_by=subject.user_id,
        **cleaned,
    )
    session.add(row)
    await session.flush()
    changes = [Change(k, None, _plain(v)) for k, v in cleaned.items() if v is not None]
    await _saved(session, subject, vendor, row, changes, action="added", source=source)
    return row


async def update_document(  # noqa: PLR0913 - the If-Match and the source
    session: AsyncSession,
    subject: Subject,
    vendor_id: uuid.UUID,
    document_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    expected_version: int,
    source: Source,
) -> VendorDocument:
    """Change a document's fields sent (vendors.manage).

    A new expiry date starts its reminders over (they are keyed on the date).
    """
    _require(subject, MANAGE)
    vendor = await _vendor(session, vendor_id, lock=True)
    row = await _document(session, vendor_id, document_id)
    if row.version != expected_version:
        raise await stale_version(
            session,
            row,
            expected_version=expected_version,
            record_type=RECORD_TYPE,
            record_id=vendor.id,
        )
    cleaned, problems = rules.clean_document(values, creating=False)
    issued = cleaned.get("issued_on", row.issued_on)
    expires = cleaned.get("expires_on", row.expires_on)
    if not problems and (found := rules.dates_problem(issued, expires)):
        problems.append(found)
    _refuse(problems)
    changes: list[Change] = []
    for field, value in cleaned.items():
        if getattr(row, field) != value:
            changes.append(Change(field, _plain(getattr(row, field)), _plain(value)))
            setattr(row, field, value)
    if not changes:
        return row
    row.version += 1
    await _saved(session, subject, vendor, row, changes, action="changed", source=source)
    return row


async def remove_document(  # noqa: PLR0913 - the If-Match and the source
    session: AsyncSession,
    subject: Subject,
    vendor_id: uuid.UUID,
    document_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> None:
    """Remove a document (vendors.manage); no more reminders for it. Its files stay with it."""
    _require(subject, MANAGE)
    vendor = await _vendor(session, vendor_id, lock=True)
    row = await _document(session, vendor_id, document_id)
    if row.version != expected_version:
        raise Conflict(code="version_conflict", params={"current_version": row.version})
    row.deleted_at = datetime.now(UTC)
    row.version += 1
    await _saved(session, subject, vendor, row, [], action="removed", source=source)


def expiring_rows(subject: Subject, today: date) -> Select[VendorDocument]:
    """The "Documents expiring" view, soonest first (vendors.view).

    Live documents of live vendors, expired or expiring within EXPIRING_DAYS.
    """
    _require(subject, VIEW)
    horizon = today + timedelta(days=rules.EXPIRING_DAYS)
    return (
        select(VendorDocument)
        .join(Vendor, Vendor.id == VendorDocument.vendor_id)
        .where(
            VendorDocument.deleted_at.is_(None),
            Vendor.deleted_at.is_(None),
            VendorDocument.expires_on.is_not(None),
            VendorDocument.expires_on <= horizon,
        )
        .order_by(VendorDocument.expires_on, VendorDocument.id)
    )


# --- reminders ------------------------------------------------------------------------------


async def _reminded(session: AsyncSession, row: VendorDocument) -> frozenset[int]:
    if row.expires_on is None:
        return frozenset()
    found = await session.scalars(
        select(VendorDocumentReminder.days).where(
            VendorDocumentReminder.document_id == row.id,
            VendorDocumentReminder.expires_on == row.expires_on,
        )
    )
    return frozenset(int(d) for d in found)


async def remind_due(session: AsyncSession, today: date) -> int:
    """Record and announce the expiry reminders reached today; how many were sent.

    Each lead time is written once per document and expiry date (a unique key): a rerun, a
    restart or a second runner sends nothing twice. Expired documents are not reminded.
    """
    horizon = today + timedelta(days=max(rules.DOCUMENT_REMINDER_DAYS))
    sent = 0
    after: uuid.UUID | None = None
    while True:  # keyset batches: every document in the horizon, however many
        statement = (
            select(VendorDocument)
            .join(Vendor, Vendor.id == VendorDocument.vendor_id)
            .where(
                VendorDocument.deleted_at.is_(None),
                Vendor.deleted_at.is_(None),
                VendorDocument.expires_on >= today,
                VendorDocument.expires_on <= horizon,
            )
            .order_by(VendorDocument.id)
            .limit(SWEEP_BATCH)
        )
        if after is not None:
            statement = statement.where(VendorDocument.id > after)
        rows = list(await session.scalars(statement))
        if not rows:
            return sent
        after = rows[-1].id
        for row in rows:
            sent += await _remind_one(session, row, today)


async def _remind_one(session: AsyncSession, row: VendorDocument, today: date) -> int:
    assert row.expires_on is not None  # noqa: S101 - the sweep selects dated documents only
    due = due_reminders(
        rules.DOCUMENT_REMINDER_DAYS, row.expires_on, today, await _reminded(session, row)
    )
    if due.send is None:
        return 0
    marks = [(due.send, True), *((d, False) for d in due.passed)]
    statement = (
        insert(VendorDocumentReminder)
        .values(
            [
                {
                    "tenant_id": row.tenant_id,
                    "id": new_id(),
                    "document_id": row.id,
                    "expires_on": row.expires_on,
                    "days": days,
                    "sent": was_sent,
                }
                for days, was_sent in marks
            ]
        )
        .on_conflict_do_nothing(constraint="uq_vendor_document_reminders_due")
        .returning(VendorDocumentReminder.days)
    )
    written = set((await session.execute(statement)).scalars().all())
    if due.send not in written:  # another runner wrote it first: it sends, not this one
        return 0
    await record_event(
        session,
        VendorDocumentExpiring(vendor_id=row.vendor_id, document_id=row.id, days=due.send),
        aggregate_id=row.vendor_id,
        aggregate_version=row.version,
    )
    return 1


async def reminder_sweep(database: Database, settings: Settings) -> None:
    """Hourly, in every tenant with app.tenant_id set (RLS): each tenant's day is its own."""
    del settings
    async for tenant in each_tenant(
        database, purpose="procurement__vendor_document_reminders", when_read_only=WHEN_READ_ONLY
    ):
        async with database.tenant_session(TenantContext(tenant)) as session:
            today = await tenant_today(session)
            reminded = await remind_due(session, today)
        if reminded:
            log.info("vendor_documents_reminded", tenant_id=str(tenant), reminded=reminded)


# --- files (the shared files service asks here) ---------------------------------------------


def _holds(actor: Actor, right: str) -> bool:
    return isinstance(actor, Subject) and actor.holds(right)


class VendorDocumentFileAccess:
    """`FileOwnerAccess` for vendor documents: read with vendors.view, change with manage."""

    owner_types = frozenset({OwnerType.VENDOR_DOCUMENT})
    record_types = frozenset({RECORD_TYPE})
    channel_kind: str | None = "vendor"  # realtime VENDOR_KIND: a scan finishing reaches the page

    async def check(
        self,
        session: AsyncSession,
        actor: Actor,
        owner_type: OwnerType,
        owner_id: uuid.UUID,
        action: Action,
    ) -> Owner:
        """The document, if `actor` may read its files (view) or attach and remove them."""
        if owner_type not in self.owner_types or not _holds(actor, VIEW):
            raise NotFound(code="file_owner_not_found")
        found = (
            await session.execute(
                select(VendorDocument.vendor_id)
                .join(Vendor, Vendor.id == VendorDocument.vendor_id)
                .where(
                    VendorDocument.id == owner_id,
                    VendorDocument.deleted_at.is_(None),
                    Vendor.deleted_at.is_(None),
                )
            )
        ).first()
        if found is None:
            raise NotFound(code="file_owner_not_found")
        if action != Action.VIEW and not _holds(actor, MANAGE):
            raise PermissionDenied(params={"permission": MANAGE})  # it sees the files
        return Owner(OwnerType.VENDOR_DOCUMENT, owner_id, RECORD_TYPE, found.vendor_id)

    async def visible_owners(
        self, session: AsyncSession, actor: Actor, record_type: str, record_id: uuid.UUID
    ) -> set[tuple[OwnerType, uuid.UUID]]:
        """Every live document of the vendor, for those who may read vendors."""
        if record_type != RECORD_TYPE or not _holds(actor, VIEW):
            raise NotFound(code="file_owner_not_found")
        documents = await session.scalars(
            select(VendorDocument.id).where(
                VendorDocument.vendor_id == record_id, VendorDocument.deleted_at.is_(None)
            )
        )
        return {(OwnerType.VENDOR_DOCUMENT, d) for d in documents}


VENDOR_DOCUMENTS = VendorDocumentFileAccess()
