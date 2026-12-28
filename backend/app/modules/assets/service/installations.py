"""Installations and licence allocation (WP-065 L4; REQ-SAM-005, REQ-SAM-013).

- **Installations:** a title on an asset, added by hand here (`manual`) or by an import (I4,
  `import`). Never refused for want of a seat: without a free licence it stays unallocated, and
  L5 counts it as over-deployed (the coordinator, 2026-12-21). Uninstalling ends it and releases
  its allocations in the same transaction (REQ-SAM-013 AC3).
- **Allocation:** a licence given to an installation or a person. The licence row is locked FOR
  UPDATE before its live allocations are counted, so two people can't both take the last seat
  (AC2). An unlimited licence has no cap.
- **Auto-allocate (AC1):** a title's unlicensed installations take free seats, the most specific
  licence first (domain/allocation.py), in one transaction.

Rights: `software.view` reads; `software.manage` adds, uninstalls and allocates.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from sqlalchemy import Select, and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound
from app.modules.assets.domain import allocation as rules
from app.modules.assets.domain.catalogue import Problem
from app.modules.assets.domain.licences import Allowance, LicenceKind, TrackedBy, allowed_uses
from app.modules.assets.events import SoftwareAllocationChanged, SoftwareInstallationChanged
from app.modules.assets.infra.models import (
    Asset,
    SoftwareAllocation,
    SoftwareInstallation,
    SoftwareLicence,
    SoftwareLicenceType,
    SoftwareTitle,
)
from app.modules.assets.service.assets import _refuse, _require, _tenant
from app.modules.assets.service.licence_rights import has_right
from app.modules.assets.service.software import MANAGE, VIEW
from app.modules.identity_access import Subject, active_user_ids
from app.shared.api.filters import FieldType, FilterField, ResourceFields
from app.shared.clock import system_clock
from app.shared.events import record_event
from app.shared.history import Change, Source, record_changes
from app.shared.history.conflicts import stale_version
from app.shared.ids import new_id

INSTALLATION = "software_installation"
ALLOCATION = "software_allocation"
EXISTS = "software_installation_exists"
VERSION_MAX = 100
AUTO_MAX = 1000  # installations one auto-allocate takes on (the bulk rule, §10)


@dataclass(frozen=True, slots=True)
class AutoAllocated:
    """What an auto-allocate did: how many it allocated, how many stay unlicensed."""

    allocated: int
    unlicensed: int


async def _installation(
    session: AsyncSession, installation_id: uuid.UUID, *, lock: bool = False
) -> SoftwareInstallation:
    query = select(SoftwareInstallation).where(
        SoftwareInstallation.id == installation_id, SoftwareInstallation.deleted_at.is_(None)
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    row = await session.scalar(query)
    if row is None:
        raise NotFound(code="software_installation_not_found")
    return row


async def _installation_changed(
    session: AsyncSession,
    row: SoftwareInstallation,
    change: Literal["created", "uninstalled"],
    fields: Sequence[str],
) -> None:
    await record_event(
        session,
        SoftwareInstallationChanged(
            installation_id=row.id, asset_id=row.asset_id, title_id=row.title_id, change=change,
            changed_fields=list(fields),
        ),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )  # fmt: skip


async def _allocation_changed(
    session: AsyncSession, row: SoftwareAllocation, change: Literal["allocated", "released"]
) -> None:
    await record_event(
        session,
        SoftwareAllocationChanged(
            allocation_id=row.id, licence_id=row.licence_id,
            installation_id=row.installation_id, change=change,
        ),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )  # fmt: skip


async def add_installation(  # noqa: PLR0913 - what was installed, where, for whom, when
    session: AsyncSession,
    subject: Subject,
    *,
    asset_id: uuid.UUID,
    title_id: uuid.UUID,
    title_version: str | None = None,
    user_id: uuid.UUID | None = None,
    installed_on: date | None = None,
    source: Source = "ui",
    origin: rules.InstallationSource = rules.InstallationSource.MANUAL,
) -> SoftwareInstallation:
    """A title added to an asset: by hand, or by an import (`origin`, BID-002).

    REQ-SAM-005 AC2: an import never removes a manual one.
    """
    _require(subject, MANAGE)
    problems: list[Problem] = []
    asset = await session.scalar(
        select(Asset.id)
        .where(Asset.id == asset_id, Asset.deleted_at.is_(None))
        .with_for_update(read=True)
    )
    if asset is None:
        problems.append(Problem("asset_id", "unknown_value"))
    title = await session.scalar(
        select(SoftwareTitle.id)
        .where(SoftwareTitle.id == title_id, SoftwareTitle.deleted_at.is_(None))
        .with_for_update(read=True)
    )
    if title is None:
        problems.append(Problem("title_id", "unknown_value"))
    version = " ".join((title_version or "").split()) or None
    if version is not None and len(version) > VERSION_MAX:
        problems.append(Problem("title_version", "value_too_long", (("max", VERSION_MAX),)))
    if user_id is not None and user_id not in await active_user_ids(session, [user_id]):
        problems.append(Problem("user_id", "unknown_value"))
    _refuse(problems)
    held = await session.scalar(
        select(SoftwareInstallation.id).where(
            SoftwareInstallation.asset_id == asset_id,
            SoftwareInstallation.title_id == title_id,
            func.coalesce(SoftwareInstallation.title_version, "") == (version or ""),
            SoftwareInstallation.uninstalled_at.is_(None),
            SoftwareInstallation.deleted_at.is_(None),
        )
    )
    if held is not None:
        raise Conflict(code=EXISTS, params={"installation": str(held)})
    row = SoftwareInstallation(
        id=new_id(), tenant_id=_tenant(session), created_by=subject.user_id,
        updated_by=subject.user_id, asset_id=asset_id, title_id=title_id, title_version=version,
        user_id=user_id, source=origin.value, installed_on=installed_on,
    )  # fmt: skip
    session.add(row)
    await session.flush()
    fields = ["asset_id", "title_id", "title_version", "user_id", "installed_on", "source"]
    given = [Change(f, None, _plain(v)) for f in fields if (v := getattr(row, f)) is not None]
    await record_changes(
        session, record_type=INSTALLATION, record_id=row.id, version=row.version, kind="created",
        changes=given, source=source,
    )  # fmt: skip
    await _installation_changed(session, row, "created", fields)
    return row


async def record_import(  # noqa: PLR0913 - what was found, where and when
    session: AsyncSession,
    subject: Subject,
    *,
    asset_id: uuid.UUID,
    title_id: uuid.UUID,
    title_version: str | None = None,
    installed_on: date | None = None,
) -> tuple[uuid.UUID, bool]:
    """BID-002: a title an import found on an asset; (the installation, whether it is new).

    The same checks as a hand-made one (`add_installation`), with source "import". One already
    there (by hand or by an earlier import) is left as it is and answered, so a repeated feed
    changes nothing (REQ-SAM-005 AC2: an import never removes or rewrites a manual one).
    """
    version = " ".join((title_version or "").split()) or None
    held = await session.scalar(
        select(SoftwareInstallation.id).where(
            SoftwareInstallation.asset_id == asset_id,
            SoftwareInstallation.title_id == title_id,
            func.coalesce(SoftwareInstallation.title_version, "") == (version or ""),
            SoftwareInstallation.uninstalled_at.is_(None),
            SoftwareInstallation.deleted_at.is_(None),
        )
    )
    if held is not None:
        return held, False
    row = await add_installation(
        session, subject, asset_id=asset_id, title_id=title_id, title_version=version,
        installed_on=installed_on, source="import", origin=rules.InstallationSource.IMPORT,
    )  # fmt: skip
    return row.id, True


async def uninstall(
    session: AsyncSession,
    subject: Subject,
    installation_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source = "ui",
) -> SoftwareInstallation:
    """Ends an installation and frees its seats in the same transaction (REQ-SAM-013 AC3)."""
    _require(subject, MANAGE)
    row = await _installation(session, installation_id, lock=True)
    if row.version != expected_version:
        raise await stale_version(
            session, row, expected_version=expected_version, record_type=INSTALLATION,
            record_id=row.id,
        )  # fmt: skip
    if row.uninstalled_at is not None:
        return row
    now = system_clock.now()
    row.uninstalled_at = now
    row.updated_by = subject.user_id
    row.version += 1
    await session.flush()
    for held in await session.scalars(
        select(SoftwareAllocation)
        .where(
            SoftwareAllocation.installation_id == row.id,
            SoftwareAllocation.released_at.is_(None),
            SoftwareAllocation.deleted_at.is_(None),
        )
        .with_for_update()
    ):
        await _release(session, subject, held, rules.ReleaseReason.UNINSTALLED, source)
    await record_changes(
        session, record_type=INSTALLATION, record_id=row.id, version=row.version,
        kind="updated", changes=[Change("uninstalled_at", None, now.isoformat())], source=source,
    )  # fmt: skip
    await _installation_changed(session, row, "uninstalled", ["uninstalled_at"])
    return row


async def _licence_facts(
    session: AsyncSession, licence_id: uuid.UUID
) -> tuple[SoftwareLicence, SoftwareLicenceType]:
    """The licence, locked FOR UPDATE (the cap's guard, AC2), and its type."""
    licence = await session.scalar(
        select(SoftwareLicence)
        .where(SoftwareLicence.id == licence_id, SoftwareLicence.deleted_at.is_(None))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if licence is None:
        raise NotFound(code="software_licence_not_found")
    kind = await session.get(SoftwareLicenceType, licence.licence_type_id)
    if kind is None:  # pragma: no cover - a same-tenant foreign key
        raise NotFound(code="software_licence_type_not_found")
    return licence, kind


async def _live_count(session: AsyncSession, licence_id: uuid.UUID) -> int:
    return int(
        await session.scalar(
            select(func.count()).where(
                SoftwareAllocation.licence_id == licence_id,
                SoftwareAllocation.released_at.is_(None),
                SoftwareAllocation.deleted_at.is_(None),
            )
        )
        or 0
    )


def _allowed(licence: SoftwareLicence, kind: SoftwareLicenceType) -> int | None:
    return allowed_uses(Allowance(kind.allowance), LicenceKind(licence.kind), licence.quantity)


async def allocate(  # noqa: PLR0913 - the licence and exactly one target
    session: AsyncSession,
    subject: Subject,
    licence_id: uuid.UUID,
    *,
    installation_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    source: Source = "ui",
) -> SoftwareAllocation:
    """Gives one seat of a licence to an installation or a person (REQ-SAM-013 AC2)."""
    _require(subject, MANAGE)
    if (installation_id is None) == (user_id is None):
        _refuse([Problem("installation_id", "software_allocation_one_target")])
    licence, kind = await _licence_facts(session, licence_id)
    if installation_id is not None:
        target = rules.AllocationTarget.INSTALLATION
        installation = await _installation(session, installation_id, lock=True)
        # L5 (REQ-SAM-014 AC1): another title is fine when the licence has a right to it; it
        # takes one seat of this licence's own cap like any other (the coordinator, 12-21).
        same_title = installation.title_id == licence.title_id or await has_right(
            session, licence.id, installation.title_id
        )
        if installation.uninstalled_at is not None:
            _refuse([Problem("installation_id", "software_installation_uninstalled")])
    else:
        target = rules.AllocationTarget.USER
        same_title = True
        if user_id not in await active_user_ids(session, [user_id]):  # type: ignore[list-item]  # user_id is set on this branch
            _refuse([Problem("user_id", "unknown_value")])
    # One seat per installation, from whichever licence (lane B's #1016 review): the
    # installation is locked above. One seat per person per title, from whichever of the
    # title's licences (the coordinator, 12-21): two licences lock only themselves, so the
    # tenant, person and title take a transaction lock first (the tenant in the key, so tenants
    # never contend: the coordinator, 12-21).
    if installation_id is not None:
        taken = SoftwareAllocation.installation_id == installation_id
    else:
        await session.execute(
            select(
                func.pg_advisory_xact_lock(
                    func.hashtextextended(f"sw:{licence.tenant_id}:{user_id}:{licence.title_id}", 0)
                )
            )
        )
        of_title = select(SoftwareLicence.id).where(SoftwareLicence.title_id == licence.title_id)
        taken = and_(
            SoftwareAllocation.user_id == user_id, SoftwareAllocation.licence_id.in_(of_title)
        )
    held = await session.scalar(
        select(SoftwareAllocation.id).where(
            taken,
            SoftwareAllocation.released_at.is_(None),
            SoftwareAllocation.deleted_at.is_(None),
        )
    )
    if held is not None:
        raise Conflict(code="software_allocation_exists", params={"allocation": str(held)})
    allowed = _allowed(licence, kind)
    problem = rules.allocation_problem(
        tracked_by=TrackedBy(kind.tracked_by), target=target, allowed=allowed,
        live=await _live_count(session, licence.id), expires_on=licence.expires_on,
        on=system_clock.now().date(), same_title=same_title,
    )  # fmt: skip
    if problem == rules.FULL:
        raise Conflict(code=problem, params={"allowed": allowed or 0})
    if problem is not None:
        _refuse([Problem("licence_id", problem)])
    row = SoftwareAllocation(
        id=new_id(), tenant_id=_tenant(session), created_by=subject.user_id,
        updated_by=subject.user_id, licence_id=licence.id, installation_id=installation_id,
        user_id=user_id,
    )  # fmt: skip
    session.add(row)
    await session.flush()
    targets = (("installation_id", installation_id), ("user_id", user_id))
    changes = [Change("licence_id", None, str(licence.id))]
    changes += [Change(f, None, str(v)) for f, v in targets if v is not None]
    await record_changes(
        session, record_type=ALLOCATION, record_id=row.id, version=row.version, kind="created",
        changes=changes, source=source,
    )  # fmt: skip
    await _allocation_changed(session, row, "allocated")
    return row


async def _release(
    session: AsyncSession,
    subject: Subject,
    row: SoftwareAllocation,
    reason: rules.ReleaseReason,
    source: Source,
) -> None:
    row.released_at = system_clock.now()
    row.release_reason = reason.value
    row.updated_by = subject.user_id
    row.version += 1
    await session.flush()
    await record_changes(
        session, record_type=ALLOCATION, record_id=row.id, version=row.version, kind="updated",
        changes=[Change("release_reason", None, reason.value)], source=source,
    )  # fmt: skip
    await _allocation_changed(session, row, "released")


async def release(
    session: AsyncSession,
    subject: Subject,
    allocation_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source = "ui",
) -> SoftwareAllocation:
    """Takes a seat back by hand."""
    _require(subject, MANAGE)
    row = await session.scalar(
        select(SoftwareAllocation)
        .where(SoftwareAllocation.id == allocation_id, SoftwareAllocation.deleted_at.is_(None))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        raise NotFound(code="software_allocation_not_found")
    if row.version != expected_version:
        raise await stale_version(
            session, row, expected_version=expected_version, record_type=ALLOCATION,
            record_id=row.id,
        )  # fmt: skip
    if row.released_at is None:
        await _release(session, subject, row, rules.ReleaseReason.BY_HAND, source)
    return row


async def auto_allocate(
    session: AsyncSession, subject: Subject, title_id: uuid.UUID, *, source: Source = "ui"
) -> AutoAllocated:
    """A title's unlicensed installations take free seats, most specific first (AC1)."""
    _require(subject, MANAGE)
    licences = list(
        await session.scalars(
            select(SoftwareLicence)
            .where(SoftwareLicence.title_id == title_id, SoftwareLicence.deleted_at.is_(None))
            .order_by(SoftwareLicence.id)
            .with_for_update()  # every candidate's cap, held until the end (AC2)
            .execution_options(populate_existing=True)
        )
    )
    kinds = {
        k.id: k
        for k in await session.scalars(
            select(SoftwareLicenceType).where(
                SoftwareLicenceType.id.in_({lic.licence_type_id for lic in licences})
            )
        )
    }
    candidates = []
    for lic in licences:
        kind = kinds[lic.licence_type_id]
        allowed = _allowed(lic, kind)
        candidates.append(
            rules.Candidate(
                id=lic.id, site_id=lic.site_id, department_id=lic.department_id,
                org_wide=lic.org_wide, expires_on=lic.expires_on,
                created_at=lic.created_at.date(), tracked_by=TrackedBy(kind.tracked_by),
                left=rules.seats_left(allowed, await _live_count(session, lic.id)),
            )
        )  # fmt: skip
    allocated_ids = select(SoftwareAllocation.installation_id).where(
        SoftwareAllocation.installation_id.is_not(None),
        SoftwareAllocation.released_at.is_(None),
        SoftwareAllocation.deleted_at.is_(None),
    )
    waiting = (
        await session.execute(
            select(SoftwareInstallation.id, Asset.site_id, Asset.department_id)
            .join(Asset, Asset.id == SoftwareInstallation.asset_id)
            .where(
                SoftwareInstallation.title_id == title_id,
                SoftwareInstallation.uninstalled_at.is_(None),
                SoftwareInstallation.deleted_at.is_(None),
                SoftwareInstallation.id.not_in(allocated_ids),
            )
            .order_by(SoftwareInstallation.created_at, SoftwareInstallation.id)
            .limit(AUTO_MAX)
            # Locked, so a manual allocate on any licence waits (or this skips one it holds):
            # never two seats for one installation (lane B's #1016 review).
            .with_for_update(of=SoftwareInstallation, skip_locked=True)
        )
    ).all()
    plan = rules.plan_auto_allocation(
        [rules.Unlicensed(r.id, r.site_id, r.department_id) for r in waiting],
        candidates,
        system_clock.now().date(),
    )
    for installation_id, licence_id in plan:
        row = SoftwareAllocation(
            id=new_id(), tenant_id=_tenant(session), created_by=subject.user_id,
            updated_by=subject.user_id, licence_id=licence_id, installation_id=installation_id,
        )  # fmt: skip
        session.add(row)
        await session.flush()
        await record_changes(
            session, record_type=ALLOCATION, record_id=row.id, version=row.version,
            kind="created", changes=[Change("licence_id", None, str(licence_id)),
                                     Change("installation_id", None, str(installation_id))],
            source=source,
        )  # fmt: skip
        await _allocation_changed(session, row, "allocated")
    return AutoAllocated(allocated=len(plan), unlicensed=len(waiting) - len(plan))


INSTALLATION_LIST_FIELDS = ResourceFields(
    name="software_installations",
    fields={
        "title_id": FilterField(SoftwareInstallation.title_id, FieldType.UUID),
        "asset_id": FilterField(SoftwareInstallation.asset_id, FieldType.UUID),
        "source": FilterField(SoftwareInstallation.source, FieldType.STRING),
        "created_at": FilterField(
            SoftwareInstallation.created_at, FieldType.DATETIME, sortable=True
        ),
    },
    id_column=SoftwareInstallation.id,
    default_sort=("-created_at",),
)


def installation_rows(
    subject: Subject, *, title_id: uuid.UUID | None = None, asset_id: uuid.UUID | None = None
) -> Select[Any]:
    """The live installations of a title or on an asset, newest first."""
    _require(subject, VIEW)
    query = select(SoftwareInstallation).where(
        SoftwareInstallation.deleted_at.is_(None), SoftwareInstallation.uninstalled_at.is_(None)
    )
    if title_id is not None:
        query = query.where(SoftwareInstallation.title_id == title_id)
    if asset_id is not None:
        query = query.where(SoftwareInstallation.asset_id == asset_id)
    return query


async def allocations_of(
    session: AsyncSession, installation_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, tuple[SoftwareAllocation, str]]:
    """Each installation's live allocation and its licence's LIC-n (one query for a page)."""
    if not installation_ids:
        return {}
    found = await session.execute(
        select(SoftwareAllocation, SoftwareLicence.display_id)
        .join(SoftwareLicence, SoftwareLicence.id == SoftwareAllocation.licence_id)
        .where(
            SoftwareAllocation.installation_id.in_(installation_ids),
            SoftwareAllocation.released_at.is_(None),
            SoftwareAllocation.deleted_at.is_(None),
        )
    )
    return {row.installation_id: (row, display) for row, display in found if row.installation_id}


async def asset_names(
    session: AsyncSession, asset_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, tuple[str | None, str]]:
    """Each asset's tag and name, for a page of installations (one query)."""
    if not asset_ids:
        return {}
    found = await session.execute(
        select(Asset.id, Asset.tag, Asset.name).where(Asset.id.in_(set(asset_ids)))
    )
    return {row.id: (row.tag, row.name) for row in found}


async def title_names(
    session: AsyncSession, title_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """Each title's name with its version label, for a page of installations (one query)."""
    if not title_ids:
        return {}
    found = await session.execute(
        select(SoftwareTitle.id, SoftwareTitle.name, SoftwareTitle.version_label).where(
            SoftwareTitle.id.in_(set(title_ids))
        )
    )
    return {r.id: " ".join(p for p in (r.name, r.version_label) if p) for r in found}


async def licence_allocations(
    session: AsyncSession, subject: Subject, licence_id: uuid.UUID
) -> tuple[list[SoftwareAllocation], int | None]:
    """A licence's live allocations, oldest first, and its allowed uses (None = unlimited)."""
    _require(subject, VIEW)
    licence = await session.scalar(
        select(SoftwareLicence).where(
            SoftwareLicence.id == licence_id, SoftwareLicence.deleted_at.is_(None)
        )
    )
    if licence is None:
        raise NotFound(code="software_licence_not_found")
    kind = await session.get(SoftwareLicenceType, licence.licence_type_id)
    rows = list(
        await session.scalars(
            select(SoftwareAllocation)
            .where(
                SoftwareAllocation.licence_id == licence_id,
                SoftwareAllocation.released_at.is_(None),
                SoftwareAllocation.deleted_at.is_(None),
            )
            .order_by(SoftwareAllocation.created_at, SoftwareAllocation.id)
            .limit(AUTO_MAX)
        )
    )
    return rows, (None if kind is None else _allowed(licence, kind))


def _plain(value: object) -> object:
    if isinstance(value, uuid.UUID | date):
        return str(value)
    return value


__all__ = [
    "AUTO_MAX",
    "INSTALLATION_LIST_FIELDS",
    "AutoAllocated",
    "add_installation",
    "allocate",
    "allocations_of",
    "asset_names",
    "auto_allocate",
    "installation_rows",
    "licence_allocations",
    "release",
    "title_names",
    "uninstall",
]
