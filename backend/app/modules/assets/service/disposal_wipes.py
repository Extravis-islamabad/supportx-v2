"""A data-wipe record before disposing of a device that stores data (B9 data-wipe, D-257).

- **Which assets:** those whose product type stores data (`holds_data`, lane A's, resolved up the
  type tree by `catalogue.type_holds_data`, read when the disposal happens: the current answer).
- **The record** (one live per asset not yet disposed): the method (NIST SP 800-88's clear,
  purge, destroy; a vendor's service; other with a note), the day (the tenant's calendar, never
  after today), who wiped it (an active person; for a vendor's service the vendor instead, through
  procurement's check, and the person is optional), and the certificate (a file of the shared
  files service, owner `asset_disposal_wipe`; required for the methods the domain names). Record,
  change or remove it with `assets.manage` on the asset (as a disposal), If-Match on its version.
- **The check** (`wipe_refusal`) runs inside B9's one check on every way into a disposed state
  (`disposal_requests.disposal_refusal`): a device that stores data, with no live record, is
  refused `asset_disposal_wipe_required`. An approved disposal request stays approved if the type's
  answer changed since; its completion is checked all the same.
- **At disposal** (`settle`, with the move into the disposed state, just before its save, so the
  move stays the newest line of the asset's history): the live record is consumed
  (`consumed_at`), and the asset's history names the rule that applied (`data_wipe_check`: the
  record's method). A later disposal (after a restore) needs a new record.
- Every step: the record's version, its event on the outbox (IDs, changed fields), a history line
  on the asset (`data_wipe`: the method before and after), in the caller's transaction. The audit
  entries are the routes' (`asset_disposal_wipe.recorded`, `.changed`, `.removed`).
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound
from app.modules.assets.domain import disposal_wipe as rules
from app.modules.assets.domain.catalogue import AssetStateCategory, Problem
from app.modules.assets.domain.disposal_wipe import DataWipeMethod
from app.modules.assets.events import DisposalWipeChanged
from app.modules.assets.infra.models import Asset, AssetDisposalWipe, AssetState
from app.modules.assets.service.assets import MANAGE, RECORD_TYPE, _refuse, _require, _visible
from app.modules.assets.service.catalogue import type_holds_data
from app.modules.assets.service.licences import VENDORS_VIEW
from app.modules.assets.service.valuations import today as tenant_today
from app.modules.identity_access import Subject, active_user_ids, user_names
from app.modules.procurement import vendor_names, vendor_problem
from app.shared.events import record_event
from app.shared.files.domain.states import FileState
from app.shared.files.infra.models import StoredFile
from app.shared.files.ports import OwnerType
from app.shared.files.service import uploads
from app.shared.history import Change, ChangeKind, Source, record_changes
from app.shared.history.conflicts import stale_version
from app.shared.ids import new_id

HISTORY_FIELD = "data_wipe"  # the record on the asset's history: its method before and after
CHECK_FIELD = "data_wipe_check"  # at disposal: the wipe record used up (its method)
# Only a file that may be opened can be the certificate (D-257; lane B): a clean one, or one the
# installation did not scan. Still scanning, failed or blocked: refused, the form waits.
USABLE_FILE_STATES = frozenset({FileState.CLEAN.value, FileState.NOT_SCANNED.value})
FIELDS = ("method", "wiped_on", "wiped_by_id", "vendor_id", "note", "certificate_file_id")

WipeChange = Literal["recorded", "changed", "removed", "consumed"]


# --- the check, at every way into a disposed state ----------------------------------------------


async def live_wipe(
    session: AsyncSession, asset_id: uuid.UUID, *, lock: bool = False
) -> AssetDisposalWipe | None:
    """The asset's record not yet consumed by a disposal (one at most: 9013's index)."""
    statement = select(AssetDisposalWipe).where(
        AssetDisposalWipe.asset_id == asset_id,
        AssetDisposalWipe.deleted_at.is_(None),
        AssetDisposalWipe.consumed_at.is_(None),
    )
    if lock:
        statement = statement.with_for_update()
    found: AssetDisposalWipe | None = await session.scalar(statement)
    return found


async def wipe_required(session: AsyncSession, asset: Asset) -> bool:
    """Whether disposing of `asset` needs a wipe record: its type stores data, read now."""
    return await type_holds_data(session, asset.product_type_id)


async def wipe_refusal(session: AsyncSession, asset: Asset) -> str | None:
    """`asset_disposal_wipe_required`, or None: the data-wipe part of B9's one check.

    Refused when the asset's type stores data (read now) and no live record says how it was
    wiped (`disposal_requests.disposal_refusal` calls it).
    """
    if not await wipe_required(session, asset):
        return None
    return None if await live_wipe(session, asset.id) is not None else rules.WIPE_REQUIRED


async def settle(
    session: AsyncSession, by: uuid.UUID | None, asset: Asset, *, source: Source
) -> None:
    """With a move into a disposed state: the live record is used up, and the rule is said.

    History says which wipe record was used (its method); a disposal with no record (its type
    stores no data) writes no extra line, so tenants that never use data wipes see no noise.
    Called by every path that disposes (the move, and the overdue-scan rule's own move), in its
    transaction, just before the move's own save.
    """
    wipe = await live_wipe(session, asset.id, lock=True)
    if wipe is None:
        return
    wipe.consumed_at = datetime.now(UTC)
    await _bump(session, by, wipe)
    await _emit(session, wipe, "consumed", ["consumed_at"])
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=asset.id,
        version=asset.version,
        kind="child_changed",
        changes=[Change(CHECK_FIELD, None, wipe.method)],
        source=source,
    )


# --- recording, changing, removing ----------------------------------------------------------------


async def _bump(session: AsyncSession, by: uuid.UUID | None, row: AssetDisposalWipe) -> None:
    row.version += 1
    row.updated_by = by
    row.updated_at = datetime.now(UTC)
    await session.flush()


async def _emit(
    session: AsyncSession, row: AssetDisposalWipe, change: WipeChange, fields: list[str]
) -> None:
    await record_event(
        session,
        DisposalWipeChanged(
            wipe_id=row.id, asset_id=row.asset_id, change=change, changed_fields=fields
        ),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )


async def _history(  # noqa: PLR0913 - the asset's line: from, to, what kind, where from
    session: AsyncSession,
    asset: Asset,
    old: str | None,
    new: str | None,
    *,
    kind: ChangeKind,
    source: Source,
) -> None:
    """A line on the asset's history (its version unchanged: a part of the record, ADR-026)."""
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=asset.id,
        version=asset.version,
        kind=kind,
        changes=[Change(HISTORY_FIELD, old, new)],
        source=source,
    )


async def _disposable(session: AsyncSession, asset: Asset) -> None:
    """A record is for an asset still to be disposed of."""
    state = await session.get(AssetState, asset.state_id)
    if state is not None and state.category == AssetStateCategory.DISPOSED:
        raise Conflict(code="asset_already_disposed")


async def _certificate_problems(
    session: AsyncSession,
    subject: Subject,
    file_id: uuid.UUID | None,
    wipe_id: uuid.UUID | None,
) -> list[Problem]:
    """The certificate: the person's own upload or this record's, and a file that may open.

    Their own draft (locked until the save ends) or already on this record; clean, or not
    scanned where the installation does not scan.
    """
    if file_id is None:
        return []
    usable = await uploads.own_drafts(session, subject, [file_id])
    if wipe_id is not None:
        usable |= await uploads.attached_to(
            session, uploads.Target(OwnerType.ASSET_DISPOSAL_WIPE, wipe_id), [file_id]
        )
    if file_id not in usable:
        return [Problem("certificate_file_id", "unknown_value")]  # never "someone else's"
    state = await session.scalar(select(StoredFile.state).where(StoredFile.id == file_id))
    if state not in USABLE_FILE_STATES:
        return [Problem("certificate_file_id", "asset_wipe_certificate_not_clean")]
    return []


async def _claim(
    session: AsyncSession, subject: Subject, row: AssetDisposalWipe, file_id: uuid.UUID | None
) -> None:
    """Move the certificate's draft onto the record (a file already on it stays as it is)."""
    if file_id is None:
        return
    await uploads.attach_drafts(
        session, subject, [file_id], uploads.Target(OwnerType.ASSET_DISPOSAL_WIPE, row.id)
    )


async def _problems(
    session: AsyncSession,
    subject: Subject,
    values: Mapping[str, Any],
    current: AssetDisposalWipe | None,
) -> list[Problem]:
    method: str | None = values.get("method")
    wiped_by: uuid.UUID | None = values.get("wiped_by_id")
    vendor: uuid.UUID | None = values.get("vendor_id")
    certificate: uuid.UUID | None = values.get("certificate_file_id")
    problems = rules.wipe_problems(
        method=method,
        wiped_on=values.get("wiped_on"),
        today=await tenant_today(session),
        wiped_by=wiped_by,
        vendor=vendor,
        note=values.get("note"),
        certificate=certificate,
    )
    keeps_person = current is not None and wiped_by == current.wiped_by_id
    if (
        wiped_by is not None
        and not keeps_person
        and wiped_by not in await active_user_ids(session, [wiped_by])
    ):
        problems.append(Problem("wiped_by_id", "approver_not_active"))
    if vendor is not None and method == DataWipeMethod.VENDOR_SERVICE:
        code = await vendor_problem(
            session, vendor, current=None if current is None else current.vendor_id
        )
        if code is not None:
            problems.append(Problem("vendor_id", code))
    problems += await _certificate_problems(
        session, subject, certificate, None if current is None else current.id
    )
    return problems


def _cleaned(values: Mapping[str, Any]) -> dict[str, Any]:
    method = rules.method_of(values.get("method"))
    assert method is not None  # noqa: S101 - refused above otherwise
    note = (values.get("note") or "").strip() or None
    return {
        "method": method.value,
        "wiped_on": values["wiped_on"],
        "wiped_by_id": values.get("wiped_by_id"),
        "vendor_id": rules.cleaned_vendor(method, values.get("vendor_id")),
        "note": note,
        "certificate_file_id": values.get("certificate_file_id"),
    }


async def record_wipe(
    session: AsyncSession,
    subject: Subject,
    asset_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    source: Source,
) -> AssetDisposalWipe:
    """Record how the asset's data was wiped (assets.manage on the asset; before its disposal).

    One live record per asset (409 `asset_disposal_wipe_exists`: change that one instead).
    """
    _require(subject, MANAGE)
    asset = await _visible(session, subject, asset_id, permission=MANAGE)  # locked
    await _disposable(session, asset)
    if await live_wipe(session, asset.id, lock=True) is not None:
        raise Conflict(code="asset_disposal_wipe_exists")
    _refuse(await _problems(session, subject, values, None))
    row = AssetDisposalWipe(
        id=new_id(),
        tenant_id=asset.tenant_id,
        asset_id=asset.id,
        created_by=subject.user_id,
        updated_by=subject.user_id,
        **_cleaned(values),
    )
    session.add(row)
    await session.flush()
    await _claim(session, subject, row, row.certificate_file_id)
    await _emit(session, row, "recorded", list(FIELDS))
    await _history(session, asset, None, row.method, kind="child_added", source=source)
    return row


async def _locked(session: AsyncSession, asset_id: uuid.UUID) -> AssetDisposalWipe:
    row = await live_wipe(session, asset_id, lock=True)
    if row is None:
        raise NotFound(code="asset_disposal_wipe_not_found")
    return row


async def _fresh(session: AsyncSession, row: AssetDisposalWipe, expected_version: int) -> None:
    if row.version != expected_version:
        raise await stale_version(session, row, expected_version=expected_version)


async def change_wipe(  # noqa: PLR0913 - the asset, the values, If-Match and the source
    session: AsyncSession,
    subject: Subject,
    asset_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    expected_version: int,
    source: Source,
) -> AssetDisposalWipe:
    """Change the live record (If-Match). The values sent replace the record's (all of them)."""
    _require(subject, MANAGE)
    asset = await _visible(session, subject, asset_id, permission=MANAGE)
    await _disposable(session, asset)
    row = await _locked(session, asset.id)
    await _fresh(session, row, expected_version)
    _refuse(await _problems(session, subject, values, row))
    cleaned = _cleaned(values)
    changed = [name for name in FIELDS if getattr(row, name) != cleaned[name]]
    if not changed:
        return row
    old_method = row.method
    for name in changed:
        setattr(row, name, cleaned[name])
    await _bump(session, subject.user_id, row)
    if "certificate_file_id" in changed:
        await _claim(session, subject, row, row.certificate_file_id)
    await _emit(session, row, "changed", changed)
    await _history(session, asset, old_method, row.method, kind="child_changed", source=source)
    return row


async def remove_wipe(
    session: AsyncSession,
    subject: Subject,
    asset_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> AssetDisposalWipe:
    """Remove the live record (If-Match; a soft delete: its certificate stays with it)."""
    _require(subject, MANAGE)
    asset = await _visible(session, subject, asset_id, permission=MANAGE)
    await _disposable(session, asset)
    row = await _locked(session, asset.id)
    await _fresh(session, row, expected_version)
    row.deleted_at = datetime.now(UTC)
    await _bump(session, subject.user_id, row)
    await _emit(session, row, "removed", ["deleted_at"])
    await _history(session, asset, row.method, None, kind="child_removed", source=source)
    return row


# --- reading: the asset's card --------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Certificate:
    """The record's certificate as the card shows it (its state labelled: `file_state.<code>`)."""

    id: uuid.UUID
    name: str
    state: str


@dataclass(frozen=True, slots=True)
class WipeView:
    """The asset's wipe record for its page, with names (rule d) and the vendor masked.

    `record`: the live record, or (on a disposed asset) the one its disposal consumed; None when
    there is neither. `vendor_restricted`: the viewer may not see vendors (`vendors.view`), so the
    vendor's name is withheld (the screen says "Restricted").
    """

    required: bool
    record: AssetDisposalWipe | None
    wiped_by_name: str | None
    vendor_name: str | None
    vendor_restricted: bool
    certificate: Certificate | None


async def _shown(session: AsyncSession, asset: Asset) -> AssetDisposalWipe | None:
    live = await live_wipe(session, asset.id)
    if live is not None:
        return live
    state = await session.get(AssetState, asset.state_id)
    if state is None or state.category != AssetStateCategory.DISPOSED:
        return None  # an earlier disposal's record (since restored) is history, not this one's
    found: AssetDisposalWipe | None = await session.scalar(
        select(AssetDisposalWipe)
        .where(
            AssetDisposalWipe.asset_id == asset.id,
            AssetDisposalWipe.deleted_at.is_(None),
            AssetDisposalWipe.consumed_at.is_not(None),
        )
        .order_by(AssetDisposalWipe.consumed_at.desc(), AssetDisposalWipe.id.desc())
        .limit(1)
    )
    return found


async def current_wipe(session: AsyncSession, subject: Subject, asset_id: uuid.UUID) -> WipeView:
    """The asset's wipe record for whoever may see the asset, and whether one is needed now."""
    asset = await _visible(session, subject, asset_id)
    required = await wipe_required(session, asset)
    row = await _shown(session, asset)
    if row is None:
        return WipeView(required, None, None, None, vendor_restricted=False, certificate=None)
    names = await user_names(session, [str(row.wiped_by_id)]) if row.wiped_by_id is not None else {}
    sees_vendors = subject.holds(VENDORS_VIEW)
    vendor = None
    if row.vendor_id is not None and sees_vendors:
        vendor = (await vendor_names(session, [row.vendor_id])).get(str(row.vendor_id))
    certificate = None
    if row.certificate_file_id is not None:
        found = (
            await session.execute(
                select(StoredFile.id, StoredFile.name, StoredFile.state).where(
                    StoredFile.id == row.certificate_file_id, StoredFile.deleted_at.is_(None)
                )
            )
        ).first()
        if found is not None:
            certificate = Certificate(found.id, found.name, found.state)
    return WipeView(
        required=required,
        record=row,
        wiped_by_name=None if row.wiped_by_id is None else names.get(str(row.wiped_by_id)),
        vendor_name=vendor,
        vendor_restricted=row.vendor_id is not None and not sees_vendors,
        certificate=certificate,
    )


# --- for procurement: a vendor named by a record can't be deleted ------------------------------


async def wipes_naming_vendor(session: AsyncSession, vendor_id: uuid.UUID) -> int:
    """How many wipe records (removed ones too: they are the asset's history) name the vendor."""
    found = await session.scalar(
        select(func.count())
        .select_from(AssetDisposalWipe)
        .where(AssetDisposalWipe.vendor_id == vendor_id)
    )
    return int(found or 0)
