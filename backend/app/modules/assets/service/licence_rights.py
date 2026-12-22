"""A licence's downgrade rights (WP-065 L5; REQ-SAM-014).

The other titles a licence may also cover: earlier versions, or other titles its terms allow.
L4's allocate then accepts those titles (AC1), and each such allocation takes one seat of the
licence's own cap and counts as "allocated to downgrades" (AC2; the coordinator, 12-21).

Replacing the set is one write on the licence (If-Match on the licence's version, which it
bumps). A right that a live allocation still uses can't be removed: release the seat first.
"""

import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound
from app.modules.assets.domain.catalogue import Problem
from app.modules.assets.infra.models import (
    SoftwareAllocation,
    SoftwareInstallation,
    SoftwareLicence,
    SoftwareLicenceRight,
    SoftwareTitle,
)
from app.modules.assets.service.assets import _refuse, _require, _tenant
from app.modules.assets.service.licences import _licence_changed
from app.modules.assets.service.licences import licence as visible_licence
from app.modules.assets.service.software import MANAGE
from app.modules.identity_access import Subject
from app.shared.clock import system_clock
from app.shared.history import Change, Source, record_changes
from app.shared.history.conflicts import stale_version
from app.shared.ids import new_id

RIGHTS_MAX = 50
IN_USE = "software_licence_right_in_use"


async def has_right(session: AsyncSession, licence_id: uuid.UUID, title_id: uuid.UUID) -> bool:
    """Whether the licence may cover this other title (L4's allocate asks, AC1)."""
    found = await session.scalar(
        select(SoftwareLicenceRight.id).where(
            SoftwareLicenceRight.licence_id == licence_id,
            SoftwareLicenceRight.title_id == title_id,
            SoftwareLicenceRight.deleted_at.is_(None),
        )
    )
    return found is not None


async def rights_of(
    session: AsyncSession, subject: Subject, licence_id: uuid.UUID
) -> tuple[list[uuid.UUID], int, int]:
    """The titles the licence may also cover, how many seats it gave them (AC2), and its version.

    The version lets an open licence dialog save again after a rights change bumped it.

    Another tenant's or a trashed licence is a 404, never an empty list.
    """
    row = await visible_licence(session, subject, licence_id)
    titles = list(
        await session.scalars(
            select(SoftwareLicenceRight.title_id)
            .where(
                SoftwareLicenceRight.licence_id == licence_id,
                SoftwareLicenceRight.deleted_at.is_(None),
            )
            .order_by(SoftwareLicenceRight.created_at)
        )
    )
    to_downgrades = await session.scalar(
        select(func.count())
        .select_from(SoftwareAllocation)
        .join(SoftwareInstallation, SoftwareInstallation.id == SoftwareAllocation.installation_id)
        .join(SoftwareLicence, SoftwareLicence.id == SoftwareAllocation.licence_id)
        .where(
            SoftwareAllocation.licence_id == licence_id,
            SoftwareAllocation.released_at.is_(None),
            SoftwareAllocation.deleted_at.is_(None),
            SoftwareInstallation.title_id != SoftwareLicence.title_id,
        )
    )
    return titles, int(to_downgrades or 0), row.version


async def _not_in_use(
    session: AsyncSession, licence_id: uuid.UUID, dropped: Sequence[uuid.UUID]
) -> None:
    """A right a live allocation still uses can't go: release the seat first."""
    if not dropped:
        return
    used = await session.scalar(
        select(SoftwareInstallation.title_id)
        .join(SoftwareAllocation, SoftwareAllocation.installation_id == SoftwareInstallation.id)
        .where(
            SoftwareAllocation.licence_id == licence_id,
            SoftwareAllocation.released_at.is_(None),
            SoftwareAllocation.deleted_at.is_(None),
            SoftwareInstallation.title_id.in_(dropped),
        )
        .limit(1)
    )
    if used is not None:
        raise Conflict(code=IN_USE, params={"title": str(used)})


async def set_rights(  # noqa: PLR0913 - the licence, the set, If-Match, the source
    session: AsyncSession,
    subject: Subject,
    licence_id: uuid.UUID,
    title_ids: Sequence[uuid.UUID],
    *,
    expected_version: int,
    source: Source = "ui",
) -> SoftwareLicence:
    """Replaces the licence's rights with these titles (its own title is never one of them)."""
    _require(subject, MANAGE)
    licence = await session.scalar(
        select(SoftwareLicence)
        .where(SoftwareLicence.id == licence_id, SoftwareLicence.deleted_at.is_(None))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if licence is None:
        raise NotFound(code="software_licence_not_found")
    if licence.version != expected_version:
        raise await stale_version(
            session, licence, expected_version=expected_version,
            record_type="software_licence", record_id=licence.id,
        )  # fmt: skip
    wanted = list(dict.fromkeys(t for t in title_ids if t != licence.title_id))
    problems: list[Problem] = []
    if len(wanted) > RIGHTS_MAX:
        problems.append(Problem("title_ids", "too_many", (("max", RIGHTS_MAX),)))
    known = set(
        await session.scalars(
            select(SoftwareTitle.id)
            .where(SoftwareTitle.id.in_(wanted), SoftwareTitle.deleted_at.is_(None))
            .with_for_update(read=True)
        )
    )
    if set(wanted) - known:
        problems.append(Problem("title_ids", "unknown_value"))
    _refuse(problems)
    current = {
        r.title_id: r
        for r in await session.scalars(
            select(SoftwareLicenceRight).where(
                SoftwareLicenceRight.licence_id == licence.id,
                SoftwareLicenceRight.deleted_at.is_(None),
            )
        )
    }
    dropped = [t for t in current if t not in wanted]
    await _not_in_use(session, licence.id, dropped)
    now = system_clock.now()
    for title in dropped:
        current[title].deleted_at = now
        current[title].updated_by = subject.user_id
    for title in wanted:
        if title not in current:
            session.add(
                SoftwareLicenceRight(
                    id=new_id(), tenant_id=_tenant(session), created_by=subject.user_id,
                    updated_by=subject.user_id, licence_id=licence.id, title_id=title,
                )
            )  # fmt: skip
    before = sorted(str(t) for t in current)
    after = sorted(str(t) for t in wanted)
    if before != after:
        licence.version += 1
        licence.updated_by = subject.user_id
        await session.flush()
        await record_changes(
            session, record_type="software_licence", record_id=licence.id,
            version=licence.version, kind="updated",
            changes=[Change("downgrade_rights", before, after)], source=source,
        )  # fmt: skip
        await _licence_changed(session, licence, "updated", ["downgrade_rights"])
    return licence


__all__ = ["IN_USE", "RIGHTS_MAX", "has_right", "rights_of", "set_rights"]
