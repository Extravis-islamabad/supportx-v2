"""The shared import core over HTTP (ADR-061 §8). No logic: service/imports.py decides.

- `GET  /imports/targets`: what the caller may import into (feature and right).
- `POST /imports/preview`: the raw file as the body (no multipart, as every import here); its
  first rows and a suggested mapping; nothing is stored.
- `POST /imports/runs`: the raw file as the body (B1: no file-ID parameter); a dry run unless
  asked otherwise; Idempotency-Key; audited as `import.run_started`.
- `GET  /imports/runs`, `GET /imports/runs/{id}`, `GET /imports/runs/{id}/rows`: B3's readers.
- `POST /imports/runs/{id}/start`: run a checked dry run for real (If-Match).
- `POST /imports/runs/{id}/cancel`: stop after the current batch (If-Match).

The kept file downloads through the files API; its owner check is ImportRunFileAccess (B2).
"""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel

from app.core.authorization import require_signed_in
from app.core.body_limit import body_limit
from app.core.database import TenantSession
from app.core.errors import BadRequest, ProblemDetail, ValidationFailed
from app.modules.audit import AuditNote, audited
from app.modules.identity_access import Subject
from app.modules.system.service import imports
from app.modules.system.service.files import api_services
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.listing import Page
from app.shared.api.ratelimit import rate_limit
from app.shared.db.repository import decode_cursor, encode_cursor
from app.shared.files.service.core import FileServices
from app.shared.imports.domain import ImportDecision, ImportOutcome, ImportRunMode, ImportRunStatus
from app.shared.imports.models import ImportRow, ImportRun

router = APIRouter(
    prefix="/imports", tags=["imports"], dependencies=[Depends(rate_limit("imports"))]
)
SignedIn = Annotated[Subject, Depends(require_signed_in())]
Files = Annotated[FileServices, Depends(api_services)]
TOO_LARGE = "import_file_too_large"


class ImportTargetOut(BaseModel):
    """One kind of record the caller may import into, and its fields."""

    code: str
    fields: list[dict[str, Any]]  # Any: key, label_key, required, match_key


class ImportPreviewOut(BaseModel):
    """A file's first rows and the mapping suggested for it (nothing is stored)."""

    header: list[str]
    rows: list[list[str]]
    suggested: list[str]


class ImportRunOut(BaseModel):
    """A run and how far it got. Updates live (`system.import_run.changed`)."""

    id: uuid.UUID
    target: str
    trigger: str
    source_kind: str
    mode: ImportRunMode
    match_key: str | None
    mapping: list[str] | None
    dry_run: bool
    status: ImportRunStatus
    file_name: str | None
    file_id: uuid.UUID | None
    total: int | None
    processed: int
    created_count: int
    updated_count: int
    unchanged_count: int
    skipped_count: int
    failed_count: int
    needs_review_count: int
    awaiting_review_count: int
    failure: str | None
    failure_row: int | None
    actor_id: uuid.UUID
    created_at: datetime
    finished_at: datetime | None
    version: int

    @classmethod
    def of(cls, run: ImportRun) -> "ImportRunOut":
        """The API's view of a run (no scope, no header text)."""
        return cls(
            id=run.id,
            target=run.target,
            trigger=run.trigger,
            source_kind=run.source_kind,
            mode=ImportRunMode(run.mode),
            match_key=run.match_key,
            mapping=run.mapping,
            dry_run=run.dry_run,
            status=ImportRunStatus(run.status),
            file_name=run.file_name,
            file_id=run.file_id,
            total=run.total,
            processed=run.processed,
            created_count=run.created_count,
            updated_count=run.updated_count,
            unchanged_count=run.unchanged_count,
            skipped_count=run.skipped_count,
            failed_count=run.failed_count,
            needs_review_count=run.needs_review_count,
            awaiting_review_count=run.awaiting_review_count,
            failure=run.failure,
            failure_row=run.failure_row,
            actor_id=run.actor_id,
            created_at=run.created_at,
            finished_at=run.finished_at,
            version=run.version,
        )


class ImportRowOut(BaseModel):
    """A kept row: its number, outcome, problems (codes only) and, in review, its payload."""

    id: uuid.UUID
    row_number: int
    outcome: ImportOutcome
    state: str | None
    record_id: uuid.UUID | None
    problems: list[dict[str, Any]]  # Any: field, code, params (never the cell's text)
    review: dict[str, Any] | None  # Any: the target's payload (B3)
    version: int

    @classmethod
    def of(cls, row: ImportRow) -> "ImportRowOut":
        """The API's view of a kept row."""
        return cls(
            id=row.id,
            row_number=row.row_number,
            outcome=ImportOutcome(row.outcome),
            state=row.state,
            record_id=row.record_id,
            problems=list(row.problems),
            review=row.review,
            version=row.version,
        )


async def _body(request: Request) -> bytes:
    """The raw file, cut at the cap while it streams in (lane B's B1), never after."""
    content = bytearray()
    async for piece in request.stream():
        content += piece
        if len(content) > imports.MAX_FILE_BYTES:
            raise ValidationFailed(
                code=TOO_LARGE, params={"max_mb": imports.MAX_FILE_BYTES // 2**20}
            )
    return bytes(content)


@router.get("/targets", summary="What you may import into")
async def list_targets(subject: SignedIn) -> list[ImportTargetOut]:
    """The targets whose feature is on and whose right you hold."""
    return [
        ImportTargetOut(
            code=t.code,
            fields=[
                {
                    "key": f.key,
                    "label_key": f.label_key,
                    "required": f.required,
                    "match_key": f.match_key,
                }
                for f in t.fields()
            ],
        )
        for t in await imports.importable_targets(subject)
    ]


@router.post(
    "/preview",
    summary="Preview a file: its first rows and a suggested mapping",
    dependencies=[Depends(body_limit(imports.MAX_FILE_BYTES + 1))],  # it checks its own
)
async def preview(
    request: Request,
    subject: SignedIn,
    target: Annotated[str, Query(min_length=1, max_length=60)],
    name: Annotated[str, Query(min_length=1, max_length=255)],
) -> ImportPreviewOut:
    """Reads this request's bytes only (B1) and stores nothing."""
    found = await imports.preview(
        subject, target_code=target, file_name=name, content=await _body(request)
    )
    return ImportPreviewOut(
        header=list(found.header),
        rows=[list(r) for r in found.rows],
        suggested=list(found.suggested),
    )


@router.post(
    "/runs",
    summary="Import a CSV or Excel file (a dry run unless asked otherwise)",
    dependencies=[Depends(body_limit(imports.MAX_FILE_BYTES + 1))],  # it checks its own
    status_code=status.HTTP_201_CREATED,
    response_model=ImportRunOut,
    responses={422: {"model": ProblemDetail, "description": "import_file_too_large and more"}},
)
async def start_run(  # noqa: PLR0913 - the upload's facts, explicit
    *,
    request: Request,
    session: TenantSession,
    subject: SignedIn,
    files: Files,
    idempotency: Idempotency,
    note: Annotated[AuditNote, audited("import.run_started", object_type="import_run")],
    target: Annotated[str, Query(min_length=1, max_length=60)],
    name: Annotated[str, Query(min_length=1, max_length=255)],
    mode: Annotated[ImportRunMode, Query()] = ImportRunMode.ADD,
    match_key: Annotated[str | None, Query(max_length=60)] = None,
    mapping: Annotated[list[str] | None, Query(max_length=40)] = None,
    dry_run: Annotated[bool, Query(description="Check every row and save nothing.")] = True,
) -> Response:
    """The raw file as the body (B1: there is no file-ID parameter). Read in the background."""
    content = await _body(request)
    note.skip = True

    async def operation() -> Created:
        run = await imports.start(
            session,
            files,
            subject,
            target_code=target,
            mode=mode,
            match_key=match_key,
            mapping=mapping or [],
            file_name=name,
            content=content,
            dry_run=dry_run,
        )
        note.skip = False
        note.object_id = str(run.id)
        note.details = {"target": run.target, "mode": run.mode, "dry_run": run.dry_run}
        return Created(body=ImportRunOut.of(run), headers={"ETag": f'"{run.version}"'})

    return await idempotency.run(
        {
            "target": target,
            "name": name,
            "mode": mode.value,
            "dry_run": dry_run,
            "size": len(content),
        },
        operation,
        status_code=status.HTTP_201_CREATED,
    )


class ImportRunPage(Page[ImportRunOut]):
    """One page of runs, newest first (the shared list envelope)."""


class ImportRowPage(Page[ImportRowOut]):
    """One page of a run's kept rows by row number (the shared list envelope)."""


Cursor = Annotated[str | None, Query(max_length=40)]
Limit = Annotated[int, Query(ge=1, le=imports.MAX_PAGE)]


def _row_cursor(cursor: str | None) -> int | None:
    if cursor is None:
        return None
    if not cursor.isdigit():
        raise BadRequest(code="invalid_cursor")
    return int(cursor)


@router.get("/runs", summary="Your imports, and those you oversee")
async def list_runs(
    session: TenantSession, subject: SignedIn, cursor: Cursor = None, limit: Limit = imports.PAGE
) -> ImportRunPage:
    """Newest first: your own runs, and every run of a target you hold at scope `all`."""
    before = decode_cursor(cursor) if cursor is not None else None
    page, last = await imports.recent(session, subject, before=before, limit=limit)
    return ImportRunPage(
        items=[ImportRunOut.of(r) for r in page],
        next_cursor=encode_cursor(last) if last is not None else None,
        has_more=last is not None,
    )


@router.get("/runs/{run_id}", summary="One import")
async def get_run(
    run_id: uuid.UUID, session: TenantSession, subject: SignedIn, response: Response
) -> ImportRunOut:
    """404 unless it is yours or you hold its target's right at scope `all` (B3)."""
    run = await imports.get(session, subject, run_id)
    set_etag(response, run.version)
    return ImportRunOut.of(run)


@router.get("/runs/{run_id}/rows", summary="One import's kept rows")
async def list_rows(  # noqa: PLR0913, PLR0917 - FastAPI dependencies and the page
    run_id: uuid.UUID,
    session: TenantSession,
    subject: SignedIn,
    outcome: Annotated[ImportOutcome | None, Query()] = None,
    cursor: Cursor = None,
    limit: Limit = imports.PAGE,
) -> ImportRowPage:
    """Failed, skipped and in-review rows, with their problems (codes only)."""
    rows, last = await imports.rows_of(
        session,
        subject,
        run_id,
        outcome=outcome.value if outcome is not None else None,
        after=_row_cursor(cursor),
        limit=limit,
    )
    return ImportRowPage(
        items=[ImportRowOut.of(r) for r in rows],
        next_cursor=str(last) if last is not None else None,
        has_more=last is not None,
    )


@router.post("/runs/{run_id}/start", summary="Run a checked dry run for real")
async def start_for_real(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    run_id: uuid.UUID,
    session: TenantSession,
    subject: SignedIn,
    version: ExpectedVersion,
    response: Response,
    note: Annotated[AuditNote, audited("import.run_confirmed", object_type="import_run")],
) -> ImportRunOut:
    """The same file, mode, match key and mapping, now for real (If-Match)."""
    run = await imports.start_for_real(session, subject, run_id, expected_version=version)
    note.object_id = str(run.id)
    set_etag(response, run.version)
    return ImportRunOut.of(run)


@router.post("/runs/{run_id}/cancel", summary="Stop an import after its current batch")
async def cancel_run(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    run_id: uuid.UUID,
    session: TenantSession,
    subject: SignedIn,
    version: ExpectedVersion,
    response: Response,
    note: Annotated[AuditNote, audited("import.run_cancelled", object_type="import_run")],
) -> ImportRunOut:
    """What was committed stays; the rest is not read (If-Match)."""
    run = await imports.cancel(session, subject, run_id, expected_version=version)
    note.object_id = str(run.id)
    set_etag(response, run.version)
    return ImportRunOut.of(run)


class ImportDecisionIn(BaseModel):
    """A person's decision on a row in review (merge names the record to apply it to)."""

    decision: ImportDecision
    merge_into: uuid.UUID | None = None


@router.post("/runs/{run_id}/rows/{row_id}/decision", summary="Decide a row in review")
async def decide_row(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    run_id: uuid.UUID,
    row_id: uuid.UUID,
    body: ImportDecisionIn,
    session: TenantSession,
    subject: SignedIn,
    version: ExpectedVersion,
    response: Response,
    note: Annotated[AuditNote, audited("import.row_decided", object_type="import_run")],
) -> ImportRowOut:
    """Accept as new, merge into a record you may edit, or reject (If-Match on the row)."""
    row = await imports.decide(
        session,
        subject,
        run_id,
        row_id,
        decision=body.decision,
        merge_into=body.merge_into,
        expected_version=version,
    )
    note.object_id = str(run_id)
    note.details = {"row": row.row_number, "decision": body.decision.value}
    set_etag(response, row.version)
    # As the list shows it: money the reader may not see is never in the answer either.
    run = await imports.get(session, subject, run_id)
    record_id, review = await imports.row_shown(session, subject, run, row)
    return ImportRowOut.of(row).model_copy(update={"record_id": record_id, "review": review})


__all__ = ["router"]
