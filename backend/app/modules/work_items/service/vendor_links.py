"""Vendors and contracts linked to work items (BID-035; the plan approved 2026-12-28).

A ticket says which vendor or contract it concerns: the supplier whose printer keeps failing, the
support contract a fault falls under. Work items keep their own link tables and never read
procurement's (CLAUDE.md rule e): procurement's public interface checks and names them.

- Linking needs the record's edit right and the `procurement` feature, and the right to see what
  is linked: `vendors.view` for a vendor, `contracts.view` for a contract (the coordinator's
  condition 1: a picker lists only what the person may see). At most `MAX_LINKS` of each.
- A vendor must be usable now (`procurement.vendor_problem`: not found or inactive refused); a
  contract must be one the person may see and not trashed (`procurement.contract_refs`).
- Reading names them as they are now (`vendor_refs`, `contract_refs`): a removed vendor or
  contract reads as removed (condition 4), a contract the reader may not see as restricted; never
  a bare ID on screen, never a 404 on the record.
- Each link and unlink is a history line naming what was linked, and an outbox event with IDs
  only (the record's panel follows live). Staff channels only: the portal never shows them
  (condition 2).
- A merge does not move these links, as it does not move asset or CI links (condition 3): the
  duplicate keeps them, readable.
- `vendor_link_count` is registered with procurement, so a vendor still linked can't be deleted.
"""

import uuid
from collections.abc import Sequence
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.core.errors import Conflict, NotFound, PermissionDenied
from app.modules import licensing, procurement
from app.modules.identity_access import Subject
from app.modules.work_items.domain.types import WorkItemType
from app.modules.work_items.events import WorkItemContractLinkChanged, WorkItemVendorLinkChanged
from app.modules.work_items.infra.models import WorkItem, WorkItemContract, WorkItemVendor
from app.modules.work_items.service import work_items as items
from app.shared.db.repository import Repository
from app.shared.events import record_event
from app.shared.history import Change, Source, record_changes

FEATURE = "procurement"
MAX_LINKS = 10  # of each, per record: a ticket concerns a supplier or two, never a catalogue
RECORD_TYPE = "work_item"
VENDOR_FIELD = "vendor"  # history: "Vendor: + Dell Technologies"
CONTRACT_FIELD = "contract"  # history: "Contract: + CON-12 Printer support"
VENDORS_VIEW = "vendors.view"
CONTRACTS_VIEW = "contracts.view"
Change_ = Literal["added", "removed"]


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


class VendorLinkRepository(Repository[WorkItemVendor]):
    """Vendor links of the session's tenant."""

    model = WorkItemVendor


class ContractLinkRepository(Repository[WorkItemContract]):
    """Contract links of the session's tenant."""

    model = WorkItemContract


def _require(subject: Subject, permission: str) -> None:
    if not subject.holds(permission):
        raise PermissionDenied(params={"permission": permission})


def _vendor_label(ref: procurement.VendorRef | None) -> str:
    """How history names a vendor: its name when known, never its ID."""
    return "" if ref is None or ref.name is None else ref.name


def _contract_label(ref: procurement.ContractRef | None) -> str:
    """How history names a contract: CON-n and its name when the writer may see it."""
    if ref is None or ref.gone or ref.restricted or ref.display_id is None:
        return ""
    return f"{ref.display_id} {ref.name}" if ref.name else ref.display_id


# --- vendors -------------------------------------------------------------------------------------


async def _live_vendors(session: AsyncSession, record_id: uuid.UUID) -> list[WorkItemVendor]:
    rows = await session.scalars(
        select(WorkItemVendor)
        .where(WorkItemVendor.work_item_id == record_id, WorkItemVendor.deleted_at.is_(None))
        .order_by(WorkItemVendor.created_at, WorkItemVendor.id)
    )
    return list(rows)


async def linked_vendors(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record_id: uuid.UUID
) -> list[tuple[WorkItemVendor, procurement.VendorRef]]:
    """The record's linked vendors, each as it is now (a removed one marked `gone`)."""
    await items.visible_record(session, subject, wtype, record_id)
    rows = await _live_vendors(session, record_id)
    refs = await procurement.vendor_refs(session, [r.vendor_id for r in rows])
    return [(row, refs[row.vendor_id]) for row in rows]


async def link_vendors(  # noqa: PLR0913 - the record, the vendors and the source, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    vendor_ids: Sequence[uuid.UUID],
    *,
    source: Source,
) -> list[WorkItemVendor]:
    """Link vendors the person may see and use; ones already linked are left as they are."""
    await licensing.require_feature(_tenant(session), FEATURE)
    _require(subject, VENDORS_VIEW)
    record = await items.record_for_action(session, subject, wtype, "edit", record_id)
    wanted = list(dict.fromkeys(vendor_ids))
    have = {r.vendor_id for r in await _live_vendors(session, record.id)}
    new = [v for v in wanted if v not in have]
    if len(have) + len(new) > MAX_LINKS:
        raise items.field_errors(
            [("vendor_ids", "too_many_vendors")], vendor_ids={"max": MAX_LINKS}
        )
    for vendor_id in new:
        if code := await procurement.vendor_problem(session, vendor_id):
            raise items.field_errors([("vendor_ids", code)])
    refs = await procurement.vendor_refs(session, new)
    made: list[WorkItemVendor] = []
    for vendor_id in new:
        row = await VendorLinkRepository(session).add(
            WorkItemVendor(work_item_id=record.id, vendor_id=vendor_id, source=source)
        )
        await _changed(
            session,
            record,
            field=VENDOR_FIELD,
            old=None,
            new=_vendor_label(refs.get(vendor_id)),
            kind="child_added",
            source=source,
        )
        await _vendor_event(session, record, vendor_id, "added")
        made.append(row)
    return made


async def unlink_vendor(  # noqa: PLR0913 - the record, the link, its version and the source
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    link_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> None:
    """Unlink one vendor (If-Match on the link); history names what was taken off."""
    record = await items.record_for_action(session, subject, wtype, "edit", record_id)
    row = await session.scalar(
        select(WorkItemVendor).where(
            WorkItemVendor.id == link_id,
            WorkItemVendor.work_item_id == record_id,
            WorkItemVendor.deleted_at.is_(None),
        )
    )
    if row is None:
        raise NotFound(code="work_item_vendor_not_found")
    if row.version != expected_version:
        raise Conflict(code="version_conflict", params={"current_version": row.version})
    refs = await procurement.vendor_refs(session, [row.vendor_id])
    await VendorLinkRepository(session).soft_delete(row.id, expected_version=expected_version)
    label = _vendor_label(refs.get(row.vendor_id))
    await _changed(
        session,
        record,
        field=VENDOR_FIELD,
        old=label,
        new=None,
        kind="child_removed",
        source=source,
    )
    await _vendor_event(session, record, row.vendor_id, "removed")


async def vendor_link_count(session: AsyncSession, vendor_id: uuid.UUID) -> int:
    """How many live links on live records name the vendor (procurement's usage: no delete)."""
    found = await session.scalar(
        select(func.count())
        .select_from(WorkItemVendor)
        .join(
            WorkItem,
            (WorkItem.tenant_id == WorkItemVendor.tenant_id)
            & (WorkItem.id == WorkItemVendor.work_item_id),
        )
        .where(
            WorkItemVendor.vendor_id == vendor_id,
            WorkItemVendor.deleted_at.is_(None),
            WorkItem.deleted_at.is_(None),
        )
    )
    return int(found or 0)


async def _vendor_event(
    session: AsyncSession, record: WorkItem, vendor_id: uuid.UUID, change: Change_
) -> None:
    await record_event(
        session,
        WorkItemVendorLinkChanged(work_item_id=record.id, vendor_id=vendor_id, change=change),
        aggregate_id=record.id,
        aggregate_version=record.version,
    )


# --- contracts -----------------------------------------------------------------------------------


async def _live_contracts(session: AsyncSession, record_id: uuid.UUID) -> list[WorkItemContract]:
    rows = await session.scalars(
        select(WorkItemContract)
        .where(WorkItemContract.work_item_id == record_id, WorkItemContract.deleted_at.is_(None))
        .order_by(WorkItemContract.created_at, WorkItemContract.id)
    )
    return list(rows)


async def linked_contracts(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record_id: uuid.UUID
) -> list[tuple[WorkItemContract, procurement.ContractRef]]:
    """The record's linked contracts, as the reader may see them (restricted and gone marked)."""
    await items.visible_record(session, subject, wtype, record_id)
    rows = await _live_contracts(session, record_id)
    refs = await procurement.contract_refs(session, subject, [r.contract_id for r in rows])
    return [(row, refs[row.contract_id]) for row in rows]


async def link_contracts(  # noqa: PLR0913 - the record, the contracts and the source, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    contract_ids: Sequence[uuid.UUID],
    *,
    source: Source,
) -> list[WorkItemContract]:
    """Link contracts the person may see; ones already linked are left as they are."""
    await licensing.require_feature(_tenant(session), FEATURE)
    _require(subject, CONTRACTS_VIEW)
    record = await items.record_for_action(session, subject, wtype, "edit", record_id)
    wanted = list(dict.fromkeys(contract_ids))
    have = {r.contract_id for r in await _live_contracts(session, record.id)}
    new = [c for c in wanted if c not in have]
    if len(have) + len(new) > MAX_LINKS:
        raise items.field_errors(
            [("contract_ids", "too_many_contracts")], contract_ids={"max": MAX_LINKS}
        )
    refs = await procurement.contract_refs(session, subject, new)
    if any(refs[c].gone or refs[c].restricted for c in new):
        raise items.field_errors([("contract_ids", "contract_not_found")])
    made: list[WorkItemContract] = []
    for contract_id in new:
        row = await ContractLinkRepository(session).add(
            WorkItemContract(work_item_id=record.id, contract_id=contract_id, source=source)
        )
        label = _contract_label(refs.get(contract_id))
        await _changed(
            session,
            record,
            field=CONTRACT_FIELD,
            old=None,
            new=label,
            kind="child_added",
            source=source,
        )
        await _contract_event(session, record, contract_id, "added")
        made.append(row)
    return made


async def unlink_contract(  # noqa: PLR0913 - the record, the link, its version and the source
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    link_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> None:
    """Unlink one contract (If-Match on the link); history names what was taken off."""
    record = await items.record_for_action(session, subject, wtype, "edit", record_id)
    row = await session.scalar(
        select(WorkItemContract).where(
            WorkItemContract.id == link_id,
            WorkItemContract.work_item_id == record_id,
            WorkItemContract.deleted_at.is_(None),
        )
    )
    if row is None:
        raise NotFound(code="work_item_contract_not_found")
    if row.version != expected_version:
        raise Conflict(code="version_conflict", params={"current_version": row.version})
    refs = await procurement.contract_refs(session, subject, [row.contract_id])
    await ContractLinkRepository(session).soft_delete(row.id, expected_version=expected_version)
    label = _contract_label(refs.get(row.contract_id))
    await _changed(
        session,
        record,
        field=CONTRACT_FIELD,
        old=label,
        new=None,
        kind="child_removed",
        source=source,
    )
    await _contract_event(session, record, row.contract_id, "removed")


async def _contract_event(
    session: AsyncSession, record: WorkItem, contract_id: uuid.UUID, change: Change_
) -> None:
    await record_event(
        session,
        WorkItemContractLinkChanged(work_item_id=record.id, contract_id=contract_id, change=change),
        aggregate_id=record.id,
        aggregate_version=record.version,
    )


# --- shared --------------------------------------------------------------------------------------


async def _changed(  # noqa: PLR0913 - the record, the line's field, from, to, kind and source
    session: AsyncSession,
    record: WorkItem,
    *,
    field: str,
    old: str | None,
    new: str | None,
    kind: Literal["child_added", "child_removed"],
    source: Source,
) -> None:
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=record.id,
        version=record.version,
        kind=kind,
        changes=[Change(field, old, new)],
        source=source,
    )
