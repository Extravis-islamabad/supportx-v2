"""Importing people from CSV or Excel in the background (WP-021, REQ-ADM-003).

The API stores the file on a queued import and returns at once. The import job (a schedule in
the consumers worker) reads it with the limits of domain/people_import.py, then applies the rows
in batches: one transaction per batch, one savepoint per row, so a bad row is reported and the
others are kept. Each batch commits its progress with an event, so the import screen moves live.

Rows match existing people by email or by employee ID (the admin chooses). A matched row changes
only the cells it fills; an empty cell leaves the value alone. A row that would make a technician
beyond the licence's seats is refused like any other bad row (`technician_limit_reached`).
"""

import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import Database
from app.core.errors import AppError, NotFound, ValidationFailed
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules.identity_access.domain.identity import PERSON_TYPES, UserType
from app.modules.identity_access.domain.people import LOCALES
from app.modules.identity_access.domain.people_import import (
    MAX_FILE_BYTES,
    ImportFailure,
    ImportRefused,
    file_format,
    flag,
    read_rows,
)
from app.modules.identity_access.events import PeopleImportProgressed
from app.modules.identity_access.infra.models import PeopleImport, User
from app.modules.identity_access.service.people import (
    create_person,
    set_sign_in,
    set_user_type,
    update_person,
)
from app.modules.organization import department_site, find_department, find_site
from app.shared.db.repository import Repository
from app.shared.events import record_event
from app.shared.tenants import PausedCategory, Refuse, each_tenant

log = get_logger(__name__)

BATCH = 100
MAX_PROBLEMS = 1000  # kept on the import; the counts stay exact beyond this
# File format names, sent as values so labels isolate them: typed into a right-to-left sentence,
# "UTF-8" would read "8-UTF" (labels README: no direction marks in labels).
FORMAT_WORDS = {"csv": "CSV (UTF-8)", "xlsx": ".xlsx", "utf8": "UTF-8"}
MatchOn = Literal["email", "employee_id"]
LANGUAGE_NAMES = {"english": "en", "arabic": "ar", "urdu": "ur"}


class ImportRepository(Repository[PeopleImport]):
    """People imports of the session's tenant."""

    model = PeopleImport


class RowProblem(Exception):
    """One row cannot be applied: the field and the reason code."""

    def __init__(self, field: str, code: str) -> None:
        """`field`: the person field (column) the problem is in."""
        super().__init__(code)
        self.field = field
        self.code = code


async def start_import(
    session: AsyncSession, file_name: str, content: bytes, match_on: MatchOn
) -> PeopleImport:
    """Queue a file. Only its kind and size are checked here; the job reads it."""
    try:
        kind = file_format(file_name, content)
        if len(content) > MAX_FILE_BYTES:
            raise ImportRefused(ImportFailure.TOO_LARGE)  # noqa: TRY301 - same refusal as the job's
    except ImportRefused as refused:
        raise ValidationFailed(
            code=f"people_import_{refused.failure.value}", params=FORMAT_WORDS
        ) from refused
    job = await ImportRepository(session).add(
        PeopleImport(
            file_name=file_name[:255] or "people",
            file_format=kind,
            content=content,
            match_on=match_on,
            status="queued",
            problems=[],
        )
    )
    await _progress(session, job)
    return job


async def _progress(session: AsyncSession, job: PeopleImport) -> None:
    await record_event(
        session,
        PeopleImportProgressed(
            import_id=job.id,
            status=job.status,  # type: ignore[arg-type]  # CHECK constraint: a valid status code
            processed=job.processed,
            total=job.total,
        ),
        aggregate_id=job.id,
    )


# Read-only licence (ADR-055, D-201): a queued import is refused, never left waiting unanswered.
WHEN_READ_ONLY = Refuse(PausedCategory.QUEUED_JOBS)


async def run_people_imports(database: Database, settings: Settings) -> None:
    """Schedule: every tenant's queued imports (and any a stopped run left running), in order."""
    del settings
    async for turn in each_tenant(
        database, purpose="identity_access__people_imports", when_read_only=WHEN_READ_ONLY
    ):
        tenant = turn.tenant_id
        while True:
            job = await _next(database, tenant)
            if job is None:
                break
            if not turn.writable:
                # Refused with a labelled reason; the admin imports the file again once restored.
                await _finish(database, tenant, job[0], failure=turn.refusal().code)
                continue
            try:
                await _run(database, tenant, job)
            except Exception:  # one broken import must not stop the others; it is logged
                log.exception("people_import_failed", import_id=str(job[0]))
                await _finish(database, tenant, job[0], failure="unexpected")


async def _next(database: Database, tenant: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID | None] | None:
    async with database.tenant_session(TenantContext(tenant)) as session:
        row = (
            await session.execute(
                select(PeopleImport.id, PeopleImport.created_by)
                .where(
                    PeopleImport.status.in_(("queued", "running")),
                    PeopleImport.deleted_at.is_(None),
                )
                .order_by(PeopleImport.created_at, PeopleImport.id)
                .limit(1)
            )
        ).one_or_none()
    return (row.id, row.created_by) if row is not None else None


async def _run(
    database: Database, tenant: uuid.UUID, job_ref: tuple[uuid.UUID, uuid.UUID | None]
) -> None:
    job_id, importer = job_ref
    context = TenantContext(tenant, importer)  # the rows are the importer's changes
    async with database.tenant_session(context) as session:
        job = await session.get(PeopleImport, job_id)
        if job is None or job.content is None:
            return
        try:
            sheet = read_rows(job.file_format, job.content)
        except ImportRefused as refused:
            job.status, job.failure, job.content = "failed", refused.failure.value, None
            job.finished_at = datetime.now(UTC)
            if refused.detail:
                job.problems = [
                    {
                        "row": None,
                        "field": None,
                        "code": refused.failure.value,
                        "detail": refused.detail,
                    }
                ]
            await _progress(session, job)
            return
        rows = sheet.rows
        # REQ-ADM-013 AC2: a manager may be a later row of the same file; such a manager is
        # linked after every row is in (`_link_later_managers`), never refused up front.
        in_file = frozenset(e.lower() for _n, v in rows if (e := v.get("email")))
        start = job.processed
        match_on: MatchOn = "employee_id" if job.match_on == "employee_id" else "email"
        if job.status != "running":
            job.status, job.total = "running", len(rows)
            await _progress(session, job)
    for offset in range(start, len(rows), BATCH):
        async with database.tenant_session(context) as session:
            await _batch(
                session, job_id, importer, rows[offset : offset + BATCH], match_on, in_file=in_file
            )
    async with database.tenant_session(context) as session:
        await _link_later_managers(session, job_id, rows)
    await _finish(database, tenant, job_id)


async def _batch(  # noqa: PLR0913 - the batch, the job and the file's e-mails, explicit
    session: AsyncSession,
    job_id: uuid.UUID,
    importer: uuid.UUID | None,
    rows: list[tuple[int, dict[str, str]]],
    match_on: MatchOn,
    *,
    in_file: frozenset[str] = frozenset(),
) -> None:
    job = await session.get(PeopleImport, job_id, with_for_update=True)
    if job is None:
        raise NotFound
    problems = list(job.problems)
    for number, values in rows:
        try:
            async with session.begin_nested():
                outcome = await apply_row(session, importer, values, match_on, in_file=in_file)
        except RowProblem as problem:
            job.failed_count += 1
            if len(problems) < MAX_PROBLEMS:
                problems.append({"row": number, "field": problem.field, "code": problem.code})
            continue
        if outcome == "created":
            job.created_count += 1
        else:
            job.updated_count += 1
    job.processed += len(rows)
    job.problems = problems
    await _progress(session, job)


async def _link_later_managers(
    session: AsyncSession, job_id: uuid.UUID, rows: list[tuple[int, dict[str, str]]]
) -> None:
    """Set each row's manager that was a later row of the same file (REQ-ADM-013 AC2).

    Stateless, so a resumed import does it too, and only for this import's own rows: a row that
    had a problem (refused, nothing applied) is never touched, so a person merely matching its
    e-mail is never changed. "No manager yet" is checked now, so one set meanwhile is kept. The
    change goes through `update_person` in the importer's session, like the rows (history says
    "import"), which refuses a manager loop over the whole chain; that row then gets
    `manager_loop`. A manager still missing is the row's `user_not_found`, as before; a
    directory-kept person is left alone.
    """
    job = await session.get(PeopleImport, job_id, with_for_update=True)
    if job is None:
        return
    problems = list(job.problems)
    refused = {p["row"] for p in problems if p.get("row") is not None}
    for number, values in rows:
        if number in refused:
            continue
        code = await _link_one(session, values)
        if code is not None and len(problems) < MAX_PROBLEMS:
            problems.append({"row": number, "field": "manager_id", "code": code})
    job.problems = problems
    await _progress(session, job)


async def _by_email(session: AsyncSession, email: str) -> User | None:
    return await session.scalar(
        select(User).where(func.lower(User.email) == email.lower(), User.deleted_at.is_(None))
    )


async def _link_one(  # noqa: PLR0911 - one outcome per case, flat
    session: AsyncSession, values: Mapping[str, str]
) -> str | None:
    """Link one row's later-row manager; the row's problem code, or None."""
    email, manager_email = values.get("email"), values.get("manager")
    if not email or not manager_email:
        return None
    person = await _by_email(session, email)
    if person is None or person.directory_source:
        return None  # not in, or kept by a directory
    manager = await _by_email(session, manager_email)
    if manager is None:
        return "user_not_found"
    if person.manager_id is not None:
        # Never overwritten (set meanwhile or before); said when it differs from the file's.
        return None if person.manager_id == manager.id else "manager_not_changed"
    if manager.id == person.id:
        return "manager_loop"
    try:
        async with session.begin_nested():
            await update_person(
                session,
                person.id,
                expected_version=person.version,
                changes={"manager_id": manager.id},
                source="import",
            )
    except ValidationFailed as invalid:
        first = invalid.errors[0] if invalid.errors else None
        return first.code if first else invalid.instance_code
    return None


async def _finish(
    database: Database, tenant: uuid.UUID, job_id: uuid.UUID, *, failure: str | None = None
) -> None:
    async with database.tenant_session(TenantContext(tenant)) as session:
        job = await session.get(PeopleImport, job_id, with_for_update=True)
        if job is None or job.status in {"done", "failed"}:
            return
        job.status = "failed" if failure else "done"
        job.failure = failure
        job.content = None  # the file is not kept once read
        job.finished_at = datetime.now(UTC)
        await _progress(session, job)


async def apply_row(
    session: AsyncSession,
    importer: uuid.UUID | None,
    values: Mapping[str, str],
    match_on: MatchOn,
    *,
    in_file: frozenset[str] = frozenset(),
) -> Literal["created", "updated"]:
    """Create or update one person from a row; RowProblem when the row cannot be applied.

    `in_file`: the file's e-mails; a manager among them who is not in yet is linked later.
    """
    fields, user_type, can_sign_in = await _row_values(session, values, in_file)
    key = fields.get(match_on)
    existing = None
    if key:
        column = func.lower(User.email) if match_on == "email" else User.employee_id
        wanted = key.lower() if match_on == "email" else key
        existing = await session.scalar(
            select(User).where(column == wanted, User.deleted_at.is_(None))
        )
    if existing is not None and existing.directory_source is not None:
        # A directory keeps this person (WP-040 session 2): the import leaves them alone.
        raise RowProblem(field="row", code="managed_by_directory")
    await _suggest_site(session, fields, existing)
    try:
        if existing is None:
            await create_person(
                session,
                fields,
                user_type=user_type or UserType.REQUESTER,
                can_sign_in=bool(fields.get("email")) if can_sign_in is None else can_sign_in,
                source="import",
            )
            return "created"
        person = await update_person(
            session, existing.id, expected_version=existing.version, changes=fields, source="import"
        )
        if user_type is not None and user_type.value != person.user_type:
            person = await set_user_type(
                session, person.id, user_type, expected_version=person.version
            )
        if can_sign_in is not None and can_sign_in != person.can_sign_in:
            await set_sign_in(
                session, importer, person.id, can_sign_in, expected_version=person.version
            )
    except ValidationFailed as invalid:
        first = invalid.errors[0] if invalid.errors else None
        field = first.field.removeprefix("body.") if first else "row"
        raise RowProblem(field, first.code if first else invalid.instance_code) from invalid
    except AppError as refused:  # seat limit, conflicts: the row is refused with the reason
        field = "user_type" if "technician" in refused.instance_code else "row"
        raise RowProblem(field, refused.instance_code) from refused
    return "updated"


async def _suggest_site(
    session: AsyncSession, fields: dict[str, Any], existing: User | None
) -> None:
    """D-096: a department's site fills an empty site; a site in the file or on record stays."""
    department_id = fields.get("department_id")
    if department_id is None or "site_id" in fields:
        return
    if existing is not None and existing.site_id is not None:
        return
    site_id = await department_site(session, department_id)
    if site_id is not None:
        fields["site_id"] = site_id


async def _row_values(  # noqa: C901, PLR0912 - one rule per column, flat
    session: AsyncSession, values: Mapping[str, str], in_file: frozenset[str] = frozenset()
) -> tuple[dict[str, Any], UserType | None, bool | None]:
    fields: dict[str, Any] = {}
    for name in (
        "first_name",
        "last_name",
        "display_name",
        "email",
        "employee_id",
        "job_title",
        "phone",
        "mobile",
    ):
        if values.get(name):
            fields[name] = values[name]
    if values.get("site"):
        site_id = await find_site(session, values["site"])
        if site_id is None:
            raise RowProblem(field="site_id", code="site_not_found")
        fields["site_id"] = site_id
    if values.get("department"):
        department_id = await find_department(session, values["department"])
        if department_id is None:
            raise RowProblem(field="department_id", code="department_not_found")
        fields["department_id"] = department_id
    if values.get("manager"):
        manager_id = await session.scalar(
            select(User.id).where(
                func.lower(User.email) == values["manager"].lower(), User.deleted_at.is_(None)
            )
        )
        if manager_id is not None:
            fields["manager_id"] = manager_id
        elif values["manager"].lower() not in in_file:
            raise RowProblem(field="manager_id", code="user_not_found")
        # else: a later row of this file; `_link_later_managers` sets it once that row is in.
    if values.get("vip"):
        vip = flag(values["vip"])
        if vip is None:
            raise RowProblem(field="vip", code="invalid_choice")
        fields["vip"] = vip
    if values.get("locale"):
        locale = values["locale"].lower()
        locale = LANGUAGE_NAMES.get(locale, locale)
        if locale not in LOCALES:
            raise RowProblem(field="locale", code="invalid_choice")
        fields["locale"] = locale
    user_type = None
    if values.get("user_type"):
        try:
            user_type = UserType(values["user_type"].strip().lower())
        except ValueError as exc:
            raise RowProblem(field="user_type", code="invalid_choice") from exc
        if user_type not in PERSON_TYPES:  # service identities come only from their connector
            raise RowProblem(field="user_type", code="invalid_choice")
    can_sign_in = None
    if values.get("can_sign_in"):
        can_sign_in = flag(values["can_sign_in"])
        if can_sign_in is None:
            raise RowProblem(field="can_sign_in", code="invalid_choice")
    return fields, user_type, can_sign_in


async def recent_imports(session: AsyncSession, limit: int = 20) -> list[PeopleImport]:
    """The tenant's latest imports, newest first."""
    rows = await session.scalars(
        select(PeopleImport)
        .where(PeopleImport.deleted_at.is_(None))
        .order_by(PeopleImport.created_at.desc(), PeopleImport.id.desc())
        .limit(limit)
    )
    return list(rows)
