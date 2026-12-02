"""Article imports over HTTP (WP-060 S7; REQ-KB-088). Mounted on the knowledge router. No logic.

- `POST /knowledge/imports`: the raw CSV or Excel file as the body (no multipart: the people,
  asset and CMDB imports take the file the same way, and no multipart parser is in the stack),
  a dry run unless asked otherwise; Idempotency-Key; audited as `knowledge.import_started`.
- `GET /knowledge/imports`: the history (every importer's jobs, newest first: AC4).
- `GET /knowledge/imports/{id}`: one job: status, counts, per-row outcomes and problems.
- `POST /knowledge/imports/{id}/run`: run one's own checked dry run for real (If-Match).

The kept file downloads through the files API (`POST /files/{file_id}/link`), whose owner check
for `kb_import` files is knowledge's (service/import_files.py): importers only. Every route
needs `knowledge.import` (scope `all`).
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import Depends, Query, Request, Response, status
from pydantic import BaseModel

from app.core.authorization import require_permission
from app.core.body_limit import body_limit
from app.core.database import TenantSession
from app.core.errors import ProblemDetail, ValidationFailed
from app.modules.audit import AuditNote, audited
from app.modules.identity_access import Subject
from app.modules.knowledge.api.links import Files
from app.modules.knowledge.api.routes import router
from app.modules.knowledge.domain.imports import (
    IMPORT_LIMITS,
    KbImportMode,
    KbImportOutcome,
    KbImportStatus,
)
from app.modules.knowledge.infra.models import KbImport
from app.modules.knowledge.service import imports
from app.modules.knowledge.service.access import IMPORT
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency

Importer = Annotated[Subject, Depends(require_permission(IMPORT))]


class KbImportProblemOut(BaseModel):
    """One refused row: its number in the file, the column and the reason code (no values)."""

    row: int | None
    field: str | None
    code: str


class KbImportResultOut(BaseModel):
    """What one good row did (or, in a dry run, would do), and how many topics it made."""

    row: int
    outcome: KbImportOutcome
    new_topics: int = 0


class KbImportOut(BaseModel):
    """An import and how far it got. Updates live (`knowledge.import_progress`)."""

    id: uuid.UUID
    mode: KbImportMode
    dry_run: bool
    publish: bool
    file_name: str
    file_format: Literal["csv", "xlsx"]
    file_id: uuid.UUID | None
    # Set once the kept file was deleted (90 days after the import finished); file_id is null.
    file_purged_at: datetime | None = None
    status: KbImportStatus
    total: int
    processed: int
    created_count: int
    updated_count: int
    failed_count: int
    topics_planned: int
    topics_created: list[uuid.UUID]
    problems: list[KbImportProblemOut]
    results: list[KbImportResultOut]
    failure: str | None
    failure_detail: str | None
    created_by: uuid.UUID | None
    created_at: datetime
    checked_at: datetime | None
    finished_at: datetime | None
    version: int

    @classmethod
    def of(cls, row: KbImport) -> "KbImportOut":
        """From the row."""
        return cls.model_validate(row, from_attributes=True)


class KbImportTarget(BaseModel):
    """The Idempotency-Key fingerprint of an upload."""

    name: str
    mode: str
    publish: bool
    dry_run: bool
    size: int


@router.post(
    "/imports",
    summary="Import articles from a CSV or Excel file",
    dependencies=[Depends(body_limit(IMPORT_LIMITS.max_file_bytes + 1))],  # it checks its own
    status_code=status.HTTP_201_CREATED,
    response_model=KbImportOut,
    responses={422: {"model": ProblemDetail, "description": "kb_import_file_too_large"}},
)
async def start_import(  # noqa: PLR0913 - the upload's facts, explicit
    *,
    request: Request,
    session: TenantSession,
    subject: Importer,
    files: Files,
    idempotency: Idempotency,
    note: Annotated[AuditNote, audited("knowledge.import_started", object_type="kb_import")],
    name: Annotated[str, Query(min_length=1, max_length=255)],
    mode: Annotated[KbImportMode, Query()] = KbImportMode.CREATE,
    publish: Annotated[bool, Query(description="Publish (needs approve at all).")] = False,
    dry_run: Annotated[bool, Query(description="Check every row and save nothing.")] = True,
) -> Response:
    """The raw file as the body (up to 5 MB, 10,000 rows); it is read in the background.

    Articles are saved as drafts, or published when `publish` is set and the importer holds
    knowledge.approve at scope `all`. A dry run (the default) saves nothing.
    """
    content = bytearray()
    async for piece in request.stream():
        content += piece
        if len(content) > IMPORT_LIMITS.max_file_bytes:
            raise ValidationFailed(code="kb_import_file_too_large", params=imports.FORMAT_WORDS)
    note.skip = True
    target = KbImportTarget(
        name=name, mode=mode, publish=publish, dry_run=dry_run, size=len(content)
    )

    async def operation() -> Created:
        job = await imports.start_import(
            session,
            files,
            subject,
            mode=mode,
            publish=publish,
            file_name=name,
            content=bytes(content),
            dry_run=dry_run,
        )
        note.skip = False
        note.object_id = str(job.id)
        # Who (the entry's actor), the file's name, the mode and publish (asked and allowed).
        note.details = {
            "file_name": job.file_name,
            "mode": mode.value,
            "publish_asked": publish,
            "publish": job.publish,
            "dry_run": dry_run,
            "file_bytes": len(content),
        }
        return Created(KbImportOut.of(job), headers={"ETag": f'"{job.version}"'})

    return await idempotency.run(target, operation)


@router.get("/imports", summary="The article import history")
async def list_imports(session: TenantSession, subject: Importer) -> list[KbImportOut]:
    """The last 50 imports of the tenant, newest first: who ran each, its file and results."""
    return [KbImportOut.of(job) for job in await imports.recent_imports(session, subject)]


@router.get(
    "/imports/{import_id}",
    summary="One article import",
    responses={404: {"model": ProblemDetail, "description": "kb_import_not_found"}},
)
async def get_import(
    import_id: uuid.UUID, session: TenantSession, subject: Importer, response: Response
) -> KbImportOut:
    """Its progress, per-row outcomes and refused rows."""
    job = await imports.get_import(session, subject, import_id)
    set_etag(response, job.version)
    return KbImportOut.of(job)


@router.post(
    "/imports/{import_id}/run",
    summary="Run a checked dry run for real",
    responses={409: {"model": ProblemDetail, "description": "kb_import_not_checked"}},
    dependencies=[
        audited("knowledge.import_run", object_type="kb_import", object_param="import_id")
    ],
)
async def run_import(
    import_id: uuid.UUID,
    session: TenantSession,
    subject: Importer,
    version: ExpectedVersion,
    response: Response,
) -> KbImportOut:
    """The same file, mode and publish, applied this time (If-Match)."""
    job = await imports.start_run(session, subject, import_id, expected_version=version)
    set_etag(response, job.version)
    return KbImportOut.of(job)
