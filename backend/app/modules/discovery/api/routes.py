"""Discovery API (WP-065 I1; ADR-059): import sources.

Sources need `discovery.view` to read and `discovery.manage` to change (tenant admins only by
default; never support). Writes are audited and take Idempotency-Key / If-Match; the ones that
touch the credential or the run-as identity carry RecentAuth. The credential goes in, never out:
an answer says `has_credential`, and `/credential` only its type and when it was set. Every route
is rate-limited per user and per tenant (`discovery`).
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission
from app.core.config import Settings
from app.core.database import TenantSession
from app.core.errors import NotFound, ProblemDetail
from app.core.recent_auth import RecentAuth
from app.modules.audit import AuditNote, audited
from app.modules.discovery.domain import sources as rules
from app.modules.discovery.service import pickup as pickup_service
from app.modules.discovery.service import runs as run_service
from app.modules.discovery.service import sources as service
from app.modules.identity_access import (
    PolicyService,
    ServiceRolesOut,
    Subject,
    get_policy,
    service_roles_out,
)
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.ratelimit import rate_limit
from app.shared.imports import domain as core
from app.shared.imports.models import ImportRun

Responses = dict[int | str, dict[str, object]]
RESPONSES: Responses = {
    401: {"model": ProblemDetail, "description": "Not signed in."},
    403: {"model": ProblemDetail, "description": "Missing permission, or not licensed."},
}
NOT_FOUND: Responses = {404: {"model": ProblemDetail, "description": "No such source."}}
CONFLICT: Responses = {409: {"model": ProblemDetail, "description": "Stale If-Match, or taken."}}

router = APIRouter(
    prefix="/discovery/sources",
    tags=["discovery"],
    dependencies=[Depends(rate_limit("discovery"))],
    responses=RESPONSES,
)
Viewer = Annotated[Subject, Depends(require_permission(service.VIEW))]
Manage = Annotated[Subject, Depends(require_permission(service.MANAGE))]
Policy = Annotated[PolicyService, Depends(get_policy)]


def _app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


AppSettings = Annotated[Settings, Depends(_app_settings)]

Connector = Literal["file_drop", "rest", "folder"]
Mode = Literal["add", "update", "add_update"]


class ImportSourceIn(BaseModel):
    """An import source. Its credential is set separately (`PUT …/credential`), never here."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=rules.NAME_MAX)
    connector: Connector
    target: str = Field(min_length=1, max_length=60, description="A registered import target.")
    mode: Mode = "add_update"
    match_key: str | None = Field(default=None, max_length=60)
    mapping: list[str] = Field(
        default_factory=list,
        max_length=core.MAX_COLUMNS,
        description="One target field per incoming column, in order; empty skips the column.",
    )
    # Any: the target's opaque scope (ADR-061 §6) and the connector's non-secret settings.
    scope: dict[str, Any] = Field(default_factory=dict)
    settings: dict[str, Any] = Field(default_factory=dict)
    schedule_minutes: int | None = Field(
        default=None,
        ge=rules.MIN_SCHEDULE_MINUTES,
        le=rules.MAX_SCHEDULE_MINUTES,
        description="Minutes between scheduled runs; null runs only when asked.",
    )
    enabled: bool = True

    def values(self) -> dict[str, Any]:
        """The stored fields."""
        return self.model_dump()


class ImportSourceOut(BaseModel):
    """A source: never its credential, only whether one is set."""

    id: uuid.UUID
    name: str
    connector: str
    target: str
    mode: str
    match_key: str | None
    mapping: list[str]
    scope: dict[str, Any]  # Any: see ImportSourceIn
    settings: dict[str, Any]
    schedule_minutes: int | None
    enabled: bool
    next_run_at: datetime | None
    service_identity_id: uuid.UUID
    has_credential: bool
    version: int
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, view: service.SourceView) -> "ImportSourceOut":
        """From the service's view."""
        return cls(**view.__dict__)


class ImportSourceCredentialIn(BaseModel):
    """A credential to set or replace. Write-only: no answer ever returns it."""

    model_config = ConfigDict(extra="forbid")

    secret_type: Literal["api_token", "client_secret", "password"]
    value: str = Field(min_length=1, max_length=service.CREDENTIAL_MAX)


class ImportSourceCredentialOut(BaseModel):
    """What may be shown about the credential: its type and when it was set, never its value."""

    secret_type: str
    set_at: datetime


class ImportSourceRunOut(BaseModel):
    """One run of a source (the shared core's run): its state and counts, never a row's data."""

    id: uuid.UUID
    status: core.ImportRunStatus
    dry_run: bool
    total: int | None
    processed: int
    created: int
    updated: int
    unchanged: int
    skipped: int
    failed: int
    needs_review: int
    failure: str | None = Field(description="A labelled code (errors.<code>) when it failed.")
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

    @classmethod
    def of(cls, run: ImportRun) -> "ImportSourceRunOut":
        """From the core's run row."""
        return cls(
            id=run.id,
            status=core.ImportRunStatus(run.status),
            dry_run=run.dry_run,
            total=run.total,
            processed=run.processed,
            created=run.created_count,
            updated=run.updated_count,
            unchanged=run.unchanged_count,
            skipped=run.skipped_count,
            failed=run.failed_count,
            needs_review=run.needs_review_count,
            failure=run.failure,
            created_at=run.created_at,
            started_at=run.started_at,
            finished_at=run.finished_at,
        )


class ImportSourceRunsOut(BaseModel):
    """A page of a source's runs, newest first; `before` asks for the next page."""

    items: list[ImportSourceRunOut]
    before: uuid.UUID | None


@router.get("", summary="List import sources")
async def list_sources(session: TenantSession, subject: Viewer) -> list[ImportSourceOut]:
    """Every live source of the tenant, by name."""
    del subject
    return [ImportSourceOut.of(v) for v in await service.list_sources(session)]


@router.post(
    "",
    summary="Add an import source",
    status_code=status.HTTP_201_CREATED,
    response_model=ImportSourceOut,
    responses=CONFLICT,
    dependencies=[audited("discovery.source_created", object_type="import_source")],
)
async def create_source(
    body: ImportSourceIn, session: TenantSession, subject: Manage, idempotency: Idempotency
) -> Response:
    """Send an Idempotency-Key: a retried request returns the same 201.

    The source gets its own run-as identity, "Import: <name>", holding no role until given one.
    """
    del subject

    async def run() -> Created:
        out = ImportSourceOut.of(await service.create_source(session, body.values()))
        return Created(body=out, headers={"ETag": f'"{out.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


class PickupFoldersOut(BaseModel):
    """The folders a folder source may read (D-248): names only, never where they are."""

    names: list[str]


@router.get("/pickup-folders", summary="The folders a folder source may read")
async def pickup_folders(session: TenantSession, subject: Manage) -> PickupFoldersOut:
    """The names the installation's operator listed for this tenant; empty when none are."""
    del subject
    return PickupFoldersOut(names=pickup_service.offered(session))


@router.get("/{source_id}", summary="Get an import source", responses=NOT_FOUND)
async def get_source(
    source_id: uuid.UUID, session: TenantSession, subject: Viewer, response: Response
) -> ImportSourceOut:
    """One source, with its version as ETag."""
    del subject
    out = ImportSourceOut.of(await service.get_source(session, source_id))
    set_etag(response, out.version)
    return out


@router.put("/{source_id}", summary="Change an import source", responses={**NOT_FOUND, **CONFLICT})
async def update_source(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    source_id: uuid.UUID,
    body: ImportSourceIn,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
    note: Annotated[
        AuditNote,
        audited("discovery.source_changed", object_type="import_source", object_param="source_id"),
    ],
) -> ImportSourceOut:
    """If-Match: the version you read. The audit names what steers a run that changed."""
    del subject
    view, steering = await service.update_source(
        session, source_id, body.values(), expected_version=version
    )
    note.details["fields"] = steering  # names only, never values (lane B's I1 condition 2)
    out = ImportSourceOut.of(view)
    set_etag(response, out.version)
    return out


@router.delete(
    "/{source_id}",
    summary="Remove an import source",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={**NOT_FOUND, **CONFLICT},
    dependencies=[
        audited("discovery.source_removed", object_type="import_source", object_param="source_id")
    ],
)
async def remove_source(
    source_id: uuid.UUID, session: TenantSession, subject: Manage, version: ExpectedVersion
) -> Response:
    """It runs no more: its identity is disabled and its credential forgotten, at once."""
    del subject
    await service.remove_source(session, source_id, expected_version=version)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{source_id}/restore",
    summary="Restore a removed import source",
    responses={**NOT_FOUND, **CONFLICT},
    dependencies=[
        audited("discovery.source_restored", object_type="import_source", object_param="source_id")
    ],
)
async def restore_source(
    source_id: uuid.UUID, session: TenantSession, subject: Manage, response: Response
) -> ImportSourceOut:
    """Its identity is enabled again; its credential was forgotten and must be set again."""
    del subject
    out = ImportSourceOut.of(await service.restore_source(session, source_id))
    set_etag(response, out.version)
    return out


@router.get(
    "/{source_id}/credential",
    summary="What is set as the source's credential",
    responses=NOT_FOUND,
)
async def credential(
    source_id: uuid.UUID, session: TenantSession, subject: Manage
) -> ImportSourceCredentialOut:
    """Its type and when it was set; 404 `import_source_no_credential` when none is set."""
    del subject
    info = await service.credential_info(session, source_id)
    if info is None:
        raise NotFound(code="import_source_no_credential")
    return ImportSourceCredentialOut(secret_type=info.secret_type, set_at=info.set_at)


@router.put(
    "/{source_id}/credential",
    summary="Set or replace the source's credential",
    responses={**NOT_FOUND, **CONFLICT},
    dependencies=[
        RecentAuth,
        audited(
            "discovery.source_credential_set",
            object_type="import_source",
            object_param="source_id",
        ),
    ],
)
async def set_credential(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    source_id: uuid.UUID,
    body: ImportSourceCredentialIn,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
    settings: AppSettings,
) -> ImportSourceOut:
    """If-Match: the source's version. Kept sealed in the secret store; it never comes back."""
    del subject
    view = await service.set_credential(
        session,
        settings,
        source_id,
        secret_type=body.secret_type,
        value=body.value,
        expected_version=version,
    )
    out = ImportSourceOut.of(view)
    set_etag(response, out.version)
    return out


@router.get("/{source_id}/run-as", summary="Who the source's runs act as, and its roles")
async def run_as(
    source_id: uuid.UUID, session: TenantSession, subject: Manage, policy: Policy
) -> ServiceRolesOut:
    """Its run-as identity and the roles given to it: what a run of this source can touch."""
    identity = await service.run_as_identity(session, source_id)
    return await service_roles_out(session, policy, subject, identity)


@router.put(
    "/{source_id}/run-as/roles/{role_id}",
    summary="Give the run-as identity a role",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        RecentAuth,
        audited(
            "discovery.source_run_as_role_added",
            object_type="import_source",
            object_param="source_id",
            detail_params=("role_id",),
        ),
    ],
)
async def add_run_as_role(
    source_id: uuid.UUID,
    role_id: uuid.UUID,
    session: TenantSession,
    subject: Manage,
    policy: Policy,
) -> Response:
    """Idempotent, and only roles a run-as identity may hold.

    Never tenant administration, a role managing identities, roles or API keys, or more than
    your own rights (403 with the reason).
    """
    await service.set_run_as_role(session, policy, subject, source_id, role_id, held=True)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/{source_id}/run-as/roles/{role_id}",
    summary="Take a role from the run-as identity",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        audited(
            "discovery.source_run_as_role_removed",
            object_type="import_source",
            object_param="source_id",
            detail_params=("role_id",),
        )
    ],
)
async def remove_run_as_role(
    source_id: uuid.UUID,
    role_id: uuid.UUID,
    session: TenantSession,
    subject: Manage,
    policy: Policy,
) -> Response:
    """Idempotent; through the same guarded path."""
    await service.set_run_as_role(session, policy, subject, source_id, role_id, held=False)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{source_id}/runs",
    summary="Run an import source now",
    status_code=status.HTTP_202_ACCEPTED,
    responses={**NOT_FOUND, **CONFLICT},
    dependencies=[
        audited(
            "discovery.source_run_requested",
            object_type="import_source",
            object_param="source_id",
        )
    ],
)
async def run_now(
    source_id: uuid.UUID,
    session: TenantSession,
    subject: Manage,
    *,
    dry_run: Annotated[
        bool, Query(description="Check every row without changing anything.")
    ] = False,
) -> ImportSourceRunOut:
    """Queued at once; it acts as the source's identity.

    409 import_source_busy while its last run is still going, 409 import_source_paused while
    the source is switched off.
    """
    del subject
    return ImportSourceRunOut.of(await run_service.run_now(session, source_id, dry_run=dry_run))


@router.get("/{source_id}/runs", summary="List an import source's runs", responses=NOT_FOUND)
async def list_runs(
    source_id: uuid.UUID,
    session: TenantSession,
    subject: Viewer,
    before: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> ImportSourceRunsOut:
    """Newest first; pass `before` from the last page for the next one."""
    del subject
    page, after = await run_service.runs_of(session, source_id, before=before, limit=limit)
    return ImportSourceRunsOut(items=[ImportSourceRunOut.of(r) for r in page], before=after)


class PickupFileOut(BaseModel):
    """A file a folder source read (D-248): what became of it. Never its content or path."""

    id: uuid.UUID
    name: str
    size: int
    sha256: str | None
    outcome: str
    code: str | None
    run_id: uuid.UUID | None
    duplicate_of: uuid.UUID | None
    archived_at: datetime | None
    created_at: datetime
    version: int


@router.get(
    "/{source_id}/pickup-files",
    summary="List the files a folder source read",
    responses=NOT_FOUND,
)
async def list_pickup_files(
    source_id: uuid.UUID,
    session: TenantSession,
    subject: Viewer,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[PickupFileOut]:
    """Newest first: imported, failed, checked, duplicate or refused, with the code."""
    del subject
    await service.get_source(session, source_id)  # 404 when the source is gone
    files = await pickup_service.files_of(session, source_id, limit=limit)
    return [PickupFileOut.model_validate(f, from_attributes=True) for f in files]
