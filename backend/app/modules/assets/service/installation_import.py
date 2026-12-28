"""Installed software from imports and discovery: the `assets.installation` target (BID-002).

One row is one title found on one device. A file someone uploads and a discovery source (a
scheduled file drop or REST pull, ADR-059) both run it on the shared import core (ADR-061).
Plan approved by the coordinator on 29 Dec; this is its first step (S1):

- the device is an asset matched by tag or serial (ignoring case), among the assets the run's
  actor may see; none, or more than one, holds the row for a person to decide (D-246), and a
  software row never makes an asset;
- the title is matched by name and maker, or made as an "unidentified" title (REQ-SAM-001 AC1),
  so the catalogue's Unidentified view lists what discovery found. At most NEW_TITLES_MAX new
  titles per job: past that a row fails with a labelled code, so the cap shows on the run and
  nothing is dropped silently (the coordinator's condition);
- an installation already there (by hand or by an earlier import) is left as it is: a repeated
  feed changes nothing, and a manual one is never touched (REQ-SAM-005 AC2).

Every write goes through the assets services with the actor's own subject (software.manage),
so a source's identity changes only what its roles allow. Nothing here is money.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import FieldError, PermissionDenied, ValidationFailed
from app.modules.assets.infra.models import Asset, SoftwareInstallation
from app.modules.assets.service import installations as installs
from app.modules.assets.service import software
from app.modules.assets.service.assets import asset_scope
from app.modules.identity_access import Subject, subject_for
from app.shared.imports.domain import FieldSpec, ImportDecision, ImportOutcome, Limits
from app.shared.imports.ports import (
    ImportActor,
    Problem,
    RowInput,
    RowResult,
    RunContext,
    register_target,
)

CODE = "assets.installation"
FEATURE = "assets"
NEW_TITLES_MAX = 500  # new unidentified titles per job; past it, rows fail in words
REVIEW_DEVICE_UNKNOWN = "import_review_device_unknown"
REVIEW_DEVICE_AMBIGUOUS = "import_review_device_ambiguous"
TITLE_CAP = "import_title_cap_reached"
NEEDS_DEVICE = "import_installation_needs_device"
DATE_INVALID = "invalid_date"
TEXT_MAX = {"title": 200, "version": 100, "manufacturer": 200, "device": 120}

# The fields, in a file's usual order: the device and the title are required.
_FIELDS: tuple[tuple[str, bool, frozenset[str]], ...] = (
    ("device", True, frozenset({"device", "asset", "asset tag", "tag", "serial", "computer"})),
    ("title", True, frozenset({"title", "software", "application", "program", "name"})),
    ("version", False, frozenset({"version", "software version"})),
    ("manufacturer", False, frozenset({"manufacturer", "publisher", "vendor", "maker"})),
    ("installed_on", False, frozenset({"installed on", "install date", "installed"})),
)


@dataclass(slots=True)
class Prepared:
    """One job's importer and what it made so far (never shared with another run)."""

    subject: Subject | None
    refused: Problem | None = None
    new_titles: int = 0
    titles: dict[tuple[str, str], uuid.UUID] = field(default_factory=dict)


class InstallationsTarget:
    """Installed software as an import target (BID-002)."""

    code = CODE
    feature = FEATURE
    permission = software.MANAGE
    limits = Limits()

    def fields(self) -> Sequence[FieldSpec]:
        """The device (tag or serial) and the title, required; version, maker and date optional."""
        return [
            FieldSpec(key, f"installation_import_column.{key}", required=required, words=words)
            for key, required, words in _FIELDS
        ]

    async def prepare(
        self, session: AsyncSession, actor: ImportActor, context: RunContext
    ) -> Prepared:
        """The importer's subject now (a role taken away stops the next job)."""
        del context
        subject = await subject_for(session, actor.tenant_id, actor.actor_id)
        if not subject.holds(software.MANAGE):
            return Prepared(None, Problem("row", "permission_denied"))
        return Prepared(subject)

    async def check(
        self,
        session: AsyncSession,
        actor: ImportActor,
        context: RunContext,
        prepared: Prepared,
        rows: Sequence[RowInput],
    ) -> Sequence[RowResult]:
        """A dry run is `apply` in a savepoint the core rolls back."""
        return await self.apply(session, actor, context, prepared, rows)

    async def apply(
        self,
        session: AsyncSession,
        actor: ImportActor,
        context: RunContext,
        prepared: Prepared,
        rows: Sequence[RowInput],
    ) -> Sequence[RowResult]:
        """Each row: its device, its title, then the installation (new, or already there)."""
        del actor, context
        if prepared.subject is None:
            problem = prepared.refused or Problem("row", "permission_denied")
            return [RowResult(r.number, ImportOutcome.FAILED, problems=(problem,)) for r in rows]
        return [await self._row(session, prepared, row, None) for row in rows]

    async def _row(
        self,
        session: AsyncSession,
        prepared: Prepared,
        row: RowInput,
        device_id: uuid.UUID | None,
    ) -> RowResult:
        subject = prepared.subject
        assert subject is not None  # noqa: S101 - apply() checked
        values = {k: " ".join((v or "").split()) for k, v in row.values.items()}
        problems = _value_problems(values)
        if problems:
            return RowResult(row.number, ImportOutcome.FAILED, problems=tuple(problems))
        if device_id is None:
            found = await _devices(session, subject, values["device"])
            if len(found) != 1:
                reason = REVIEW_DEVICE_UNKNOWN if not found else REVIEW_DEVICE_AMBIGUOUS
                return RowResult(
                    row.number,
                    ImportOutcome.NEEDS_REVIEW,
                    problems=(Problem("device", reason),),
                    review={"values": dict(values), "candidates": []},
                )
            device_id = found[0]
        title_id = await self._title(session, prepared, values)
        if title_id is None:
            problem = Problem("title", TITLE_CAP, {"max": NEW_TITLES_MAX})
            return RowResult(row.number, ImportOutcome.FAILED, problems=(problem,))
        installed_on = (
            date.fromisoformat(values["installed_on"]) if values.get("installed_on") else None
        )
        record, created = await installs.record_import(
            session, subject, asset_id=device_id, title_id=title_id,
            title_version=values.get("version") or None, installed_on=installed_on,
        )  # fmt: skip
        outcome = ImportOutcome.CREATED if created else ImportOutcome.UNCHANGED
        return RowResult(row.number, outcome, record_id=record)

    async def _title(
        self, session: AsyncSession, prepared: Prepared, values: Mapping[str, str]
    ) -> uuid.UUID | None:
        """The title's ID, made "unidentified" when new; None past the job's cap."""
        assert prepared.subject is not None  # noqa: S101 - apply() checked
        key = (values["title"].lower(), (values.get("manufacturer") or "").lower())
        if key in prepared.titles:
            return prepared.titles[key]
        if prepared.new_titles >= NEW_TITLES_MAX:
            known = await software.title_for_import_known(
                session, name=values["title"], manufacturer=values.get("manufacturer") or None
            )
            if known is None:
                return None
            prepared.titles[key] = known
            return known
        title, created = await software.title_for_import(
            session,
            prepared.subject,
            name=values["title"],
            manufacturer=values.get("manufacturer") or None,
        )
        if created:
            prepared.new_titles += 1
        prepared.titles[key] = title.id
        return title.id

    async def resolve(  # noqa: PLR0913 - the port's signature
        self,
        session: AsyncSession,
        actor: ImportActor,
        context: RunContext,
        row: RowInput,
        *,
        decision: ImportDecision,
        merge_into: uuid.UUID | None,
    ) -> RowResult:
        """A person's decision: the asset the row's software is on (merge), never a new asset."""
        del context
        if decision is not ImportDecision.MERGE or merge_into is None:
            raise ValidationFailed(errors=[_field_error("device", NEEDS_DEVICE)])
        subject = await subject_for(session, actor.tenant_id, actor.actor_id)
        if not subject.holds(software.MANAGE):
            raise PermissionDenied(code="permission_denied")
        visible = await session.scalar(
            select(Asset.id).where(
                Asset.id == merge_into, Asset.deleted_at.is_(None), asset_scope(subject)
            )
        )
        if visible is None:
            raise ValidationFailed(errors=[_field_error("device", "asset_not_found")])
        result = await self._row(session, Prepared(subject), row, visible)
        if result.outcome is ImportOutcome.FAILED:
            first = result.problems[0]
            raise ValidationFailed(errors=[_field_error(first.field, first.code)])
        return result

    async def visible(
        self, session: AsyncSession, actor: ImportActor, record_ids: Sequence[uuid.UUID | None]
    ) -> Sequence[bool]:
        """A row's installation is visible when its asset is (below scope `all`, B3)."""
        wanted = [r for r in record_ids if r is not None]
        seen: set[uuid.UUID] = set()
        if wanted:
            subject = await subject_for(session, actor.tenant_id, actor.actor_id)
            seen = set(
                await session.scalars(
                    select(SoftwareInstallation.id)
                    .join(Asset, Asset.id == SoftwareInstallation.asset_id)
                    .where(SoftwareInstallation.id.in_(wanted), asset_scope(subject))
                )
            )
        return [r is None or r in seen for r in record_ids]

    async def review_for(
        self,
        session: AsyncSession,
        actor: ImportActor,
        reviews: Sequence[Mapping[str, Any] | None],
    ) -> Sequence[Mapping[str, Any] | None]:
        """Nothing to mask: a held row carries a device code and software names, no money."""
        del session, actor
        return list(reviews)

    def mentions(self, review: Mapping[str, Any], person_id: uuid.UUID) -> bool:
        """No row names a person (the user column isn't taken in this step)."""
        del review, person_id
        return False

    async def concerns(self, session: AsyncSession, person_id: uuid.UUID) -> Sequence[uuid.UUID]:
        """No installation an import makes names a person."""
        del session, person_id
        return ()


async def _devices(session: AsyncSession, subject: Subject, code: str) -> list[uuid.UUID]:
    """The visible live assets whose tag or serial is `code` (ignoring case), at most two."""
    lowered = code.lower()
    found = await session.scalars(
        select(Asset.id)
        .where(
            Asset.deleted_at.is_(None),
            or_(func.lower(Asset.tag) == lowered, func.lower(Asset.serial_number) == lowered),
            asset_scope(subject),
        )
        .limit(2)
    )
    return list(found)


def _value_problems(values: Mapping[str, str]) -> list[Problem]:
    problems = [Problem(key, "required") for key in ("device", "title") if not values.get(key)]
    for key, limit in TEXT_MAX.items():
        if len(values.get(key) or "") > limit:
            problems.append(Problem(key, "value_too_long", {"max": limit}))
    when = values.get("installed_on")
    if when:
        try:
            date.fromisoformat(when)
        except ValueError:
            problems.append(Problem("installed_on", DATE_INVALID))
    return problems


def _field_error(name: str, code: str) -> FieldError:
    return FieldError(field=f"values.{name}", code=code, message_key=f"errors.field.{code}")


TARGET = InstallationsTarget()


def register() -> None:
    """Make installed software available on the import core (at module import)."""
    register_target(TARGET)


__all__ = ["CODE", "TARGET", "InstallationsTarget", "register"]
