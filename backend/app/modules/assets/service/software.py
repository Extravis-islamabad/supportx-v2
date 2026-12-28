"""The software catalogue (WP-065 L1; REQ-SAM-001..004; migration 0253).

Titles, manufacturers, categories and types. A title's cost is money (D-164): read and set only
with `assets.view_financials`. Every change of a title is versioned (If-Match), kept in field
history and announced by an outbox event, so lists and the title page follow live (rule 5c).

Built-in types are seeded the first time a tenant needs them (`ensure_system_types`), one per
fixed meaning, by an insert that does nothing when the row is there: no data step, no race.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import Select, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound
from app.modules.assets.domain import software as rules
from app.modules.assets.domain.catalogue import Problem
from app.modules.assets.events import SoftwareCatalogueChanged, SoftwareTitleChanged
from app.modules.assets.infra.models import (
    SoftwareCategory,
    SoftwareManufacturer,
    SoftwareSuiteMember,
    SoftwareTitle,
    SoftwareType,
)
from app.modules.assets.service.assets import VIEW_FINANCIALS, _refuse, _require, _tenant
from app.modules.identity_access import Subject
from app.shared.api.filters import FieldType, FilterField, ResourceFields
from app.shared.clock import system_clock
from app.shared.events import record_event
from app.shared.history import Change, Source, record_changes
from app.shared.history.conflicts import stale_version
from app.shared.ids import new_id

VIEW = "software.view"
MANAGE = "software.manage"  # titles and suites
CONFIGURE = "software.configure"  # manufacturers, categories and types
RECORD_TYPE = "software_title"
MONEY_FIELDS = frozenset({"cost"})
TITLE_FIELDS = (
    "name",
    "version_label",
    "manufacturer_id",
    "category_id",
    "type_id",
    "is_suite",
    "description",
    "cost",
)
CatalogueKind = Literal["manufacturer", "category", "type"]

# The title list (REQ-SAM-001): filter and sort on these; never on cost (D-164: money is not a
# filter or a sort key for anyone, so the list stays the same whoever reads it).
TITLE_LIST_FIELDS = ResourceFields(
    name="software_titles",
    fields={
        "name": FilterField(SoftwareTitle.name, FieldType.STRING, sortable=True),
        "version_label": FilterField(SoftwareTitle.version_label, FieldType.STRING, sortable=True),
        "manufacturer_id": FilterField(SoftwareTitle.manufacturer_id, FieldType.UUID),
        "category_id": FilterField(SoftwareTitle.category_id, FieldType.UUID),
        "type_id": FilterField(SoftwareTitle.type_id, FieldType.UUID),
        "is_suite": FilterField(SoftwareTitle.is_suite, FieldType.BOOLEAN),
        "updated_at": FilterField(SoftwareTitle.updated_at, FieldType.DATETIME, sortable=True),
        "created_at": FilterField(SoftwareTitle.created_at, FieldType.DATETIME, sortable=True),
    },
    id_column=SoftwareTitle.id,
    default_sort=("name",),
)
TitleView = Literal["all", "suites", "unidentified", "prohibited"]


def sees_money(subject: Subject) -> bool:
    """Whether the reader may see and set a title's cost (D-164)."""
    return subject.holds(VIEW_FINANCIALS)


def _stale(row: Any, expected: int) -> bool:  # noqa: ANN401 - any versioned catalogue row
    return bool(row.version != expected)


# --- built-in types ------------------------------------------------------------------------------


async def ensure_system_types(session: AsyncSession) -> None:
    """One built-in type per fixed meaning (REQ-SAM-002), inserted once per tenant (idempotent)."""
    tenant = _tenant(session)
    for meaning in rules.SoftwareMeaning:
        await session.execute(
            insert(SoftwareType)
            .values(id=new_id(), tenant_id=tenant, meaning=meaning.value, system=True, name=None)
            .on_conflict_do_nothing(
                index_elements=[SoftwareType.tenant_id, SoftwareType.meaning],
                index_where=text("system"),  # the partial unique index's own predicate
            )
        )


async def system_type(session: AsyncSession, meaning: rules.SoftwareMeaning) -> SoftwareType:
    """The tenant's built-in type for `meaning` (seeded first if needed)."""
    await ensure_system_types(session)
    found = await session.scalar(
        select(SoftwareType).where(SoftwareType.system, SoftwareType.meaning == meaning.value)
    )
    if found is None:  # the seed above inserted it in this transaction
        msg = f"built-in software type {meaning} missing after seeding"
        raise RuntimeError(msg)
    return found


# --- references ------------------------------------------------------------------------------


async def _live(
    session: AsyncSession, model: type[Any], row_id: uuid.UUID, *, lock: bool = False
) -> Any:  # noqa: ANN401 - a catalogue row of any of the four kinds
    """The live row, or None.

    `lock`: read afresh under FOR UPDATE, for a write that checks the version it was sent
    (lane B's #985 review): two writes at the same If-Match then queue on the row, and the
    second sees the first's version and gets its 409.
    """
    row = await session.get(model, row_id, with_for_update=lock, populate_existing=lock)
    if row is None or row.deleted_at is not None:
        return None
    if isinstance(row, SoftwareManufacturer) and row.merged_into_id is not None:
        return None
    return row


async def _references(session: AsyncSession, values: Mapping[str, Any]) -> list[Problem]:
    """The title's manufacturer, category and type exist in this tenant (never named if not)."""
    problems: list[Problem] = []
    for field, model in (
        ("manufacturer_id", SoftwareManufacturer),
        ("category_id", SoftwareCategory),
        ("type_id", SoftwareType),
    ):
        if field not in values or values[field] is None:
            continue
        try:
            row_id = uuid.UUID(str(values[field]))
        except ValueError:
            problems.append(Problem(field, "not_found"))
            continue
        if await _live(session, model, row_id) is None:
            problems.append(Problem(field, "not_found"))
    return problems


def _uuid(value: Any) -> uuid.UUID | None:  # noqa: ANN401 - checked before
    return None if value is None else uuid.UUID(str(value))


# --- titles --------------------------------------------------------------------------------------


TitleChange = Literal["created", "updated", "deleted"]


async def _title_changed(
    session: AsyncSession, row: SoftwareTitle, change: TitleChange, fields: Sequence[str]
) -> None:
    await record_event(
        session,
        SoftwareTitleChanged(title_id=row.id, change=change, changed_fields=sorted(fields)),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )


def _json(value: object) -> Any:  # noqa: ANN401 - history keeps JSON values
    if isinstance(value, uuid.UUID | Decimal):
        return str(value)
    return value


async def create_title(
    session: AsyncSession,
    subject: Subject,
    values: Mapping[str, Any],  # Any: the request's JSON
    *,
    source: Source,
) -> SoftwareTitle:
    """A title added by hand (REQ-SAM-001); with no type, the built-in "unidentified" one."""
    _require(subject, MANAGE)
    if MONEY_FIELDS & set(values):
        _require(subject, VIEW_FINANCIALS)  # D-164: refused, never silently dropped
    cleaned = rules.clean_title(values, creating=True)
    problems = [Problem(f, c) for f, c in cleaned.problems]
    problems += await _references(session, values)
    _refuse(problems)
    type_id = _uuid(values.get("type_id"))
    if type_id is None:
        type_id = (await system_type(session, rules.DEFAULT_MEANING)).id
    row = SoftwareTitle(
        id=new_id(),
        tenant_id=_tenant(session),
        created_by=subject.user_id,
        name=cleaned.values["name"],
        version_label=cleaned.values.get("version_label"),
        manufacturer_id=_uuid(values.get("manufacturer_id")),
        category_id=_uuid(values.get("category_id")),
        type_id=type_id,
        is_suite=bool(cleaned.values.get("is_suite", False)),
        description=cleaned.values.get("description"),
        cost=cleaned.values.get("cost"),
    )
    session.add(row)
    await _flush_unique(session, "software_title_exists")
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=row.id,
        version=row.version,
        kind="created",
        changes=[
            Change(f, None, _json(getattr(row, f)))
            for f in TITLE_FIELDS
            if getattr(row, f) not in (None, False)
        ],
        source=source,
    )
    await _title_changed(session, row, "created", TITLE_FIELDS)
    return row


async def _flush_unique(session: AsyncSession, code: str) -> None:
    """Flush; a unique clash (the same live name) is a 409 with `code`, never a 500."""
    from sqlalchemy.exc import IntegrityError  # noqa: PLC0415 - only on this path

    try:
        async with session.begin_nested():
            await session.flush()
    except IntegrityError as error:
        if "uq_software_" in str(error.orig):
            raise Conflict(code=code) from error
        raise


async def title(
    session: AsyncSession, subject: Subject, title_id: uuid.UUID, *, lock: bool = False
) -> SoftwareTitle:
    """A live title the reader may see (`software.view`); `lock` for a write (see `_live`)."""
    _require(subject, VIEW)
    row = await _live(session, SoftwareTitle, title_id, lock=lock)
    if row is None:
        raise NotFound(code="software_title_not_found")
    found: SoftwareTitle = row
    return found


async def update_title(  # noqa: PLR0913 - the change and its context, explicit
    session: AsyncSession,
    subject: Subject,
    title_id: uuid.UUID,
    values: Mapping[str, Any],  # Any: the request's JSON
    *,
    expected_version: int,
    source: Source,
) -> SoftwareTitle:
    """Change the fields sent (If-Match); becoming a suite keeps what hangs off the title."""
    _require(subject, MANAGE)
    if MONEY_FIELDS & set(values):
        _require(subject, VIEW_FINANCIALS)
    row = await title(session, subject, title_id, lock=True)
    if _stale(row, expected_version):
        raise await stale_version(
            session, row, expected_version=expected_version, record_type=RECORD_TYPE,
            record_id=row.id,
        )  # fmt: skip
    cleaned = rules.clean_title(values, creating=False)
    problems = [Problem(f, c) for f, c in cleaned.problems]
    problems += await _references(session, values)
    if "type_id" in values and values["type_id"] is None:
        problems.append(Problem("type_id", "required"))
    _refuse(problems)
    given = dict(cleaned.values)
    for field in ("manufacturer_id", "category_id", "type_id"):
        if field in values:
            given[field] = _uuid(values[field])
    changes = [
        Change(f, _json(getattr(row, f)), _json(v))
        for f, v in given.items()
        if getattr(row, f) != v
    ]
    if not changes:
        return row
    for change in changes:
        setattr(row, change.field, given[change.field])
    row.version += 1
    row.updated_by = subject.user_id
    await _flush_unique(session, "software_title_exists")
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=row.id,
        version=row.version,
        kind="updated",
        changes=changes,
        source=source,
    )
    await _title_changed(session, row, "updated", [c.field for c in changes])
    return row


async def delete_title(
    session: AsyncSession,
    subject: Subject,
    title_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> None:
    """Moved out of sight (soft delete). Its history and the records that name it stay."""
    _require(subject, MANAGE)
    row = await title(session, subject, title_id, lock=True)
    if _stale(row, expected_version):
        raise await stale_version(
            session, row, expected_version=expected_version, record_type=RECORD_TYPE,
            record_id=row.id,
        )  # fmt: skip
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
    await _title_changed(session, row, "deleted", [])


async def set_suite_members(  # noqa: PLR0913 - the change and its context, explicit
    session: AsyncSession,
    subject: Subject,
    suite_id: uuid.UUID,
    member_ids: Sequence[uuid.UUID],
    *,
    expected_version: int,
    source: Source,
) -> SoftwareTitle:
    """A suite's member titles, replaced as a whole (REQ-SAM-004); never a suite in a suite."""
    _require(subject, MANAGE)
    row = await title(session, subject, suite_id, lock=True)
    if _stale(row, expected_version):
        raise await stale_version(
            session, row, expected_version=expected_version, record_type=RECORD_TYPE,
            record_id=row.id,
        )  # fmt: skip
    if not row.is_suite:
        raise Conflict(code="software_title_not_a_suite")
    wanted = list(dict.fromkeys(member_ids))
    if len(wanted) > rules.SUITE_MEMBERS_MAX:
        _refuse([Problem("member_ids", "too_many", (("max", rules.SUITE_MEMBERS_MAX),))])
    problems: list[Problem] = []
    for index, member_id in enumerate(wanted):
        member = await _live(session, SoftwareTitle, member_id)
        if member is None or member_id == row.id:
            problems.append(Problem(f"member_ids.{index}", "not_found"))
        elif member.is_suite:
            problems.append(Problem(f"member_ids.{index}", "software_suite_in_suite"))
    _refuse(problems)
    before = sorted(
        str(m)
        for m in await session.scalars(
            select(SoftwareSuiteMember.member_id).where(SoftwareSuiteMember.suite_id == row.id)
        )
    )
    after = sorted(str(m) for m in wanted)
    if before == after:
        return row
    await session.execute(
        SoftwareSuiteMember.__table__.delete().where(SoftwareSuiteMember.suite_id == row.id)  # type: ignore[attr-defined]  # Table.delete exists; the declarative stub omits it
    )
    for member_id in wanted:
        session.add(
            SoftwareSuiteMember(
                tenant_id=row.tenant_id, suite_id=row.id, member_id=member_id,
                created_by=subject.user_id,
            )
        )  # fmt: skip
    row.version += 1
    row.updated_by = subject.user_id
    await session.flush()
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=row.id,
        version=row.version,
        kind="updated",
        changes=[Change("suite_members", before, after)],
        source=source,
    )
    await _title_changed(session, row, "updated", ["suite_members"])
    return row


async def title_for_import(
    session: AsyncSession, subject: Subject, *, name: str, manufacturer: str | None
) -> tuple[SoftwareTitle, bool]:
    """BID-002: the live title an import names, or a new "unidentified" one; (title, created).

    Matched by name and maker, ignoring case and spacing (the identity's own rule). The maker is
    a live one by name, or the survivor of a merged one; an unknown maker is created only for an
    importer who may configure the catalogue, else the title has none (people classify the
    Unidentified view later). A title added at the same moment by another run is read back.
    """
    clean = " ".join(name.split())
    maker = await _maker_for_import(session, subject, manufacturer)
    found = await _title_by_identity(session, clean, maker)
    if found is not None:
        return found, False
    values: dict[str, Any] = {"name": clean}
    if maker is not None:
        values["manufacturer_id"] = str(maker)
    try:
        return await create_title(session, subject, values, source="import"), True
    except Conflict:
        again = await _title_by_identity(session, clean, maker)
        if again is None:
            raise
        return again, False


async def title_for_import_known(
    session: AsyncSession, *, name: str, manufacturer: str | None
) -> uuid.UUID | None:
    """The live title an import names, never a new one (past a job's cap of new titles)."""
    clean_maker = " ".join((manufacturer or "").split())
    maker: uuid.UUID | None = None
    if clean_maker:
        row = await session.scalar(
            select(SoftwareManufacturer)
            .where(
                func.lower(SoftwareManufacturer.name) == clean_maker.lower(),
                SoftwareManufacturer.deleted_at.is_(None),
            )
            .order_by(SoftwareManufacturer.merged_into_id.is_not(None), SoftwareManufacturer.id)
            .limit(1)
        )
        if row is None:
            return None
        maker = row.merged_into_id or row.id
    found = await _title_by_identity(session, " ".join(name.split()), maker)
    return None if found is None else found.id


async def _title_by_identity(
    session: AsyncSession, name: str, maker: uuid.UUID | None
) -> SoftwareTitle | None:
    """A live title of this name and maker, one with no version label first."""
    found: SoftwareTitle | None = await session.scalar(
        select(SoftwareTitle)
        .where(
            func.lower(SoftwareTitle.name) == name.lower(),
            SoftwareTitle.manufacturer_id.is_(None)
            if maker is None
            else SoftwareTitle.manufacturer_id == maker,
            SoftwareTitle.deleted_at.is_(None),
        )
        .order_by(SoftwareTitle.version_label.is_not(None), SoftwareTitle.id)
        .limit(1)
    )
    return found


async def _maker_for_import(
    session: AsyncSession, subject: Subject, name: str | None
) -> uuid.UUID | None:
    """The manufacturer an import names: live by name, a merged one's survivor, or a new one."""
    clean = " ".join((name or "").split())
    if not clean:
        return None
    row = await session.scalar(
        select(SoftwareManufacturer)
        .where(
            func.lower(SoftwareManufacturer.name) == clean.lower(),
            SoftwareManufacturer.deleted_at.is_(None),
        )
        .order_by(SoftwareManufacturer.merged_into_id.is_not(None), SoftwareManufacturer.id)
        .limit(1)
    )
    if row is not None:
        return row.merged_into_id or row.id
    if not subject.holds(CONFIGURE):
        return None
    try:
        made = await create_manufacturer(session, subject, {"name": clean})
    except Conflict:
        # Another run made it a moment ago: read it back (it is live now).
        again: uuid.UUID | None = await session.scalar(
            select(SoftwareManufacturer.id).where(
                func.lower(SoftwareManufacturer.name) == clean.lower(),
                SoftwareManufacturer.deleted_at.is_(None),
                SoftwareManufacturer.merged_into_id.is_(None),
            )
        )
        return again
    return made.id


# --- manufacturers, categories and types ---------------------------------------------------------


async def _catalogue_changed(
    session: AsyncSession, kind: CatalogueKind, row_id: uuid.UUID, version: int
) -> None:
    await record_event(
        session,
        SoftwareCatalogueChanged(kind=kind, item_id=row_id),
        aggregate_id=row_id,
        aggregate_version=version,
    )


async def create_manufacturer(
    session: AsyncSession, subject: Subject, values: Mapping[str, Any]
) -> SoftwareManufacturer:
    """A manufacturer (REQ-SAM-003); its name is unique among live ones."""
    _require(subject, CONFIGURE)
    cleaned = rules.clean_named(values, creating=True, display=True)
    _refuse([Problem(f, c) for f, c in cleaned.problems])
    row = SoftwareManufacturer(
        id=new_id(), tenant_id=_tenant(session), created_by=subject.user_id, **cleaned.values
    )
    session.add(row)
    await _flush_unique(session, "software_manufacturer_exists")
    await _catalogue_changed(session, "manufacturer", row.id, row.version)
    return row


async def merge_manufacturers(  # noqa: PLR0913 - the change and its context, explicit
    session: AsyncSession,
    subject: Subject,
    survivor_id: uuid.UUID,
    merged_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> int:
    """Move every title of `merged_id` to the survivor, with history; how many moved (AC1).

    The merged manufacturer is kept, pointing at its survivor, so names in history still resolve.
    """
    _require(subject, CONFIGURE)
    if survivor_id == merged_id:
        raise Conflict(code="software_merge_same")
    # Both locked, in ID order so two merges of the same pair can't deadlock (lane B's review).
    locked = {
        row_id: await _live(session, SoftwareManufacturer, row_id, lock=True)
        for row_id in sorted((survivor_id, merged_id))
    }
    survivor, merged = locked[survivor_id], locked[merged_id]
    if survivor is None or merged is None:
        raise NotFound(code="software_manufacturer_not_found")
    if _stale(merged, expected_version):
        raise await stale_version(
            session, merged, expected_version=expected_version,
            record_type="software_manufacturer", record_id=merged.id,
        )  # fmt: skip
    moved = list(
        await session.scalars(
            select(SoftwareTitle)
            .where(SoftwareTitle.manufacturer_id == merged.id, SoftwareTitle.deleted_at.is_(None))
            .order_by(SoftwareTitle.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    for row in moved:
        row.manufacturer_id = survivor.id
        row.version += 1
        row.updated_by = subject.user_id
    merged.merged_into_id = survivor.id
    merged.version += 1
    merged.updated_by = subject.user_id
    await _flush_unique(session, "software_merge_title_clash")
    for row in moved:
        await record_changes(
            session,
            record_type=RECORD_TYPE,
            record_id=row.id,
            version=row.version,
            kind="updated",
            changes=[Change("manufacturer_id", str(merged.id), str(survivor.id))],
            source=source,
            reason="software_manufacturers_merged",
        )
        await _title_changed(session, row, "updated", ["manufacturer_id"])
    await _catalogue_changed(session, "manufacturer", merged.id, merged.version)
    await _catalogue_changed(session, "manufacturer", survivor.id, survivor.version)
    return len(moved)


async def create_category(
    session: AsyncSession, subject: Subject, values: Mapping[str, Any]
) -> SoftwareCategory:
    """A software category (REQ-SAM-003)."""
    _require(subject, CONFIGURE)
    cleaned = rules.clean_named(values, creating=True, display=False)
    _refuse([Problem(f, c) for f, c in cleaned.problems])
    row = SoftwareCategory(
        id=new_id(), tenant_id=_tenant(session), created_by=subject.user_id, **cleaned.values
    )
    session.add(row)
    await _flush_unique(session, "software_category_exists")
    await _catalogue_changed(session, "category", row.id, row.version)
    return row


async def _titles_using(session: AsyncSession, column: Any, row_id: uuid.UUID) -> int:  # noqa: ANN401 - a title column
    found = await session.scalar(
        select(func.count())
        .select_from(SoftwareTitle)
        .where(column == row_id, SoftwareTitle.deleted_at.is_(None))
    )
    return int(found or 0)


async def delete_category(
    session: AsyncSession, subject: Subject, category_id: uuid.UUID, *, expected_version: int
) -> None:
    """Refused while titles use it (REQ-SAM-003 AC2), with how many."""
    _require(subject, CONFIGURE)
    row = await _live(session, SoftwareCategory, category_id, lock=True)
    if row is None:
        raise NotFound(code="software_category_not_found")
    if _stale(row, expected_version):
        raise await stale_version(
            session, row, expected_version=expected_version, record_type="software_category",
            record_id=row.id,
        )  # fmt: skip
    if used := await _titles_using(session, SoftwareTitle.category_id, row.id):
        raise Conflict(code="software_category_in_use", params={"count": used})
    row.deleted_at = system_clock.now()
    row.version += 1
    row.updated_by = subject.user_id
    await session.flush()
    await _catalogue_changed(session, "category", row.id, row.version)


async def create_type(
    session: AsyncSession, subject: Subject, values: Mapping[str, Any]
) -> SoftwareType:
    """An admin's own type, with one of the fixed meanings (REQ-SAM-002)."""
    _require(subject, CONFIGURE)
    cleaned = rules.clean_named(values, creating=True, display=False)
    problems = [Problem(f, c) for f, c in cleaned.problems if f != "description"]
    meaning = values.get("meaning")
    if meaning not in set(rules.SoftwareMeaning):
        problems.append(Problem("meaning", "invalid_choice"))
    _refuse(problems)
    await ensure_system_types(session)
    row = SoftwareType(
        id=new_id(),
        tenant_id=_tenant(session),
        created_by=subject.user_id,
        name=cleaned.values["name"],
        meaning=str(meaning),
        system=False,
    )
    session.add(row)
    await _flush_unique(session, "software_type_exists")
    await _catalogue_changed(session, "type", row.id, row.version)
    return row


async def delete_type(
    session: AsyncSession, subject: Subject, type_id: uuid.UUID, *, expected_version: int
) -> None:
    """An admin's own type, while no title uses it; a built-in type is never removed."""
    _require(subject, CONFIGURE)
    row = await _live(session, SoftwareType, type_id, lock=True)
    if row is None:
        raise NotFound(code="software_type_not_found")
    if row.system:
        raise Conflict(code="software_type_built_in")
    if _stale(row, expected_version):
        raise await stale_version(
            session, row, expected_version=expected_version, record_type="software_type",
            record_id=row.id,
        )  # fmt: skip
    if used := await _titles_using(session, SoftwareTitle.type_id, row.id):
        raise Conflict(code="software_type_in_use", params={"count": used})
    row.deleted_at = system_clock.now()
    row.version += 1
    row.updated_by = subject.user_id
    await session.flush()
    await _catalogue_changed(session, "type", row.id, row.version)


async def meaning_of(session: AsyncSession, type_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Each type's fixed meaning (for compliance, alerts and reports; never the admin's name)."""
    if not type_ids:
        return {}
    rows = await session.execute(
        select(SoftwareType.id, SoftwareType.meaning).where(SoftwareType.id.in_(type_ids))
    )
    return dict(rows.tuples())


# --- the port for other modules (rule e; lane B's purchase order lines, #968) --------------------

PORT_BATCH = 1_000


@dataclass(frozen=True, slots=True)
class SoftwareTitleRef:
    """A software title as another module may show it (never its cost).

    Everything but `id` is None when the title is `gone` (unknown or removed) or `restricted`
    (the reader lacks `software.view`).
    """

    id: uuid.UUID
    name: str | None = None
    version_label: str | None = None
    manufacturer: str | None = None
    restricted: bool = False
    gone: bool = False


async def software_title_refs(
    session: AsyncSession, subject: Subject, ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, SoftwareTitleRef]:
    """{title id: the title}, for every ID asked, read in batches of PORT_BATCH."""
    wanted = list(dict.fromkeys(ids))
    if not wanted:
        return {}
    if not subject.holds(VIEW):
        return {i: SoftwareTitleRef(i, restricted=True) for i in wanted}
    out: dict[uuid.UUID, SoftwareTitleRef] = {}
    for start in range(0, len(wanted), PORT_BATCH):
        batch = wanted[start : start + PORT_BATCH]
        found = await session.execute(
            select(SoftwareTitle, SoftwareManufacturer)
            .outerjoin(
                SoftwareManufacturer, SoftwareManufacturer.id == SoftwareTitle.manufacturer_id
            )
            .where(SoftwareTitle.id.in_(batch), SoftwareTitle.deleted_at.is_(None))
        )
        for row, maker in found:
            out[row.id] = SoftwareTitleRef(
                id=row.id,
                name=row.name,
                version_label=row.version_label,
                manufacturer=None if maker is None else (maker.display_name or maker.name),
            )
    return {i: out.get(i, SoftwareTitleRef(i, gone=True)) for i in wanted}


def title_rows(subject: Subject, view: TitleView, search: str | None) -> Select[Any]:
    """One built-in view of the live titles (REQ-SAM-001), narrowed by a name search.

    "unidentified" and "prohibited" read the type's fixed meaning (REQ-SAM-002), never its name.
    The "no installations" view joins installations, which come with L4 (0255).
    """
    _require(subject, VIEW)
    statement = select(SoftwareTitle).where(SoftwareTitle.deleted_at.is_(None))
    if view == "suites":
        statement = statement.where(SoftwareTitle.is_suite)
    elif view in ("unidentified", "prohibited"):
        statement = statement.join(SoftwareType, SoftwareType.id == SoftwareTitle.type_id).where(
            SoftwareType.meaning == view
        )
    if search:
        words = search.strip()[:100]
        if words:
            statement = statement.where(SoftwareTitle.name.ilike(f"%{_escape_like(words)}%"))
    return statement


def _escape_like(text: str) -> str:
    """A search text taken literally in LIKE (its % and _ never act as wildcards)."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
