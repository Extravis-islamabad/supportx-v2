"""Asset bulk jobs, merges and imports over HTTP (WP-049b S4b; REQ-AST-051, 052, 053). No logic.

- `/assets/bulk-jobs`: queue a bulk edit, move, assign or delete of up to 1,000 assets
  (assets.manage; each asset checked again as it runs), your jobs and their per-asset results.
- `/assets/merge-preview` and `/assets/merges`: what a merge would keep, and the merge itself
  (assets.manage on both assets; one `asset.merged` audit entry with the field mapping).
- `/assets/imports`: upload a CSV or Excel file of assets, consumables or vendors (a dry run
  first), your imports with their per-row problems, and running a checked dry run.

Registered before the record routes: none of these paths is an asset ID.
"""

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission
from app.core.body_limit import body_limit
from app.core.database import TenantSession
from app.core.errors import ProblemDetail, ValidationFailed
from app.modules.assets.api.records import AssetOut, AssetsQuery, Search, TypeParam, ViewParam
from app.modules.assets.domain.batch import (
    IMPORT_LIMITS,
    MAX_BULK,
    AssetBulkAction,
    AssetBulkOutcome,
    AssetBulkStatus,
    AssetImportStatus,
    ImportKind,
    ImportMatch,
    ImportMode,
    MergeSide,
)
from app.modules.assets.infra.models import AssetBulkJob, AssetImport
from app.modules.assets.service import assets as asset_service
from app.modules.assets.service import bulk_jobs, imports, merge
from app.modules.audit import AuditNote, audited
from app.modules.identity_access import Subject
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.ratelimit import rate_limit
from app.shared.history import source_of

router = APIRouter(
    prefix="/assets",
    tags=["assets"],
    dependencies=[Depends(rate_limit("assets"))],
    responses={
        401: {"model": ProblemDetail, "description": "Not signed in."},
        403: {"model": ProblemDetail, "description": "Missing permission or feature."},
    },
)
View = Annotated[Subject, Depends(require_permission(asset_service.VIEW))]
Manage = Annotated[Subject, Depends(require_permission(asset_service.MANAGE))]
# A body larger than this is refused by validation; up to it, the service says how many (422
# asset_bulk_too_many with the cap of 1,000), so the screen can word it.
_BODY_IDS_MAX = 10 * MAX_BULK


# --- bulk jobs (REQ-AST-051) -------------------------------------------------------------------


class AssetBulkChanges(BaseModel):
    """What to do to each asset.

    Edit: only the fields to set. Move: the state (and reason). Assign: the holder (both null:
    back to no one). Delete: nothing.
    """

    model_config = ConfigDict(extra="forbid")

    product_id: uuid.UUID | None = None
    vendor_id: uuid.UUID | None = None
    site_id: uuid.UUID | None = None
    location: str | None = Field(default=None, max_length=200)
    # BID-005 (0293): where in the site, the same limits as the asset's own.
    building: str | None = Field(default=None, max_length=100)
    floor: str | None = Field(default=None, max_length=40)
    room: str | None = Field(default=None, max_length=60)
    description: str | None = Field(default=None, max_length=10_000)
    cost_centre: str | None = Field(default=None, max_length=60)
    cost_centre_id: uuid.UUID | None = None  # WP-065 B7 (D-231): the picker
    gl_code: str | None = Field(default=None, max_length=40)
    acquired_on: date | None = None
    warranty_expires_on: date | None = None
    expires_on: date | None = None
    to_state_id: uuid.UUID | None = None
    reason: str | None = Field(default=None, max_length=1000)
    holder_kind: Literal["user", "department", "location"] | None = None  # BID-011: a location
    holder_id: uuid.UUID | None = None


class AssetBulkIn(BaseModel):
    """A bulk action on the picked assets, or on every asset the list shows (at most 1,000).

    With `all_matching` ("select all N"), leave `asset_ids` empty and send the list's own query
    parameters with this request (`filter`, `search`, `view`, `product_type`, simple filters,
    `sort`): the assets are resolved now, as the list shows them to you, and frozen on the job.
    """

    model_config = ConfigDict(extra="forbid")

    action: AssetBulkAction
    asset_ids: list[uuid.UUID] = Field(default_factory=list, max_length=_BODY_IDS_MAX)
    all_matching: bool = False
    changes: AssetBulkChanges = Field(default_factory=AssetBulkChanges)


class AssetBulkResultOut(BaseModel):
    """What happened to one asset; a skip carries the reason as a code (and field)."""

    id: uuid.UUID
    tag: str | None
    outcome: AssetBulkOutcome
    code: str | None = None
    field: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class AssetBulkJobOut(BaseModel):
    """A bulk job with its progress (and, for one job, its per-asset results)."""

    id: uuid.UUID
    action: AssetBulkAction
    status: AssetBulkStatus
    total: int
    processed: int
    done_count: int
    skipped_count: int
    results: list[AssetBulkResultOut]
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

    @classmethod
    def of(cls, row: AssetBulkJob, *, results: bool = True) -> "AssetBulkJobOut":
        """From a row (the results only when asked for: up to 1,000 entries)."""
        return cls(
            id=row.id,
            action=AssetBulkAction(row.action),
            status=AssetBulkStatus(row.status),
            total=row.total,
            processed=row.processed,
            done_count=row.done_count,
            skipped_count=row.skipped_count,
            results=[AssetBulkResultOut(**r) for r in row.results] if results else [],
            created_at=row.created_at,
            started_at=row.started_at,
            finished_at=row.finished_at,
        )


@router.post(
    "/bulk-jobs",
    summary="Act on many assets at once",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=AssetBulkJobOut,
    responses={422: {"model": ProblemDetail, "description": "asset_bulk_too_many (max; count)"}},
)
async def start_bulk(  # noqa: PLR0913, PLR0917 - FastAPI dependencies and the list's options
    body: AssetBulkIn,
    session: TenantSession,
    subject: Manage,
    idempotency: Idempotency,
    request: Request,
    note: Annotated[AuditNote, audited("asset.bulk_started", object_type="asset_bulk_job")],
    list_query: AssetsQuery,
    search: Search = None,
    view: ViewParam = None,
    product_type: TypeParam = None,
) -> Response:
    """Queue a background job (up to 1,000 assets); progress arrives on your channel.

    Each asset is changed as you, through the same rules as one change (scope, life cycle,
    disposed assets, licence slots); one that refuses is skipped with the reason. Delete moves
    to the trash. Send an Idempotency-Key. With `all_matching`, the list's query parameters
    choose the assets (as `GET /assets` shows them to you); more than 1,000 is a 422
    `asset_bulk_too_many` with how many matched, and no job.
    """

    async def run() -> Created:
        ids = body.asset_ids
        if body.all_matching:
            ids = await bulk_jobs.matching_ids(
                session,
                subject,
                list_query,
                search=search,
                view=view,
                product_type=product_type,
                picked=body.asset_ids,
            )
        row = await bulk_jobs.start(
            session,
            subject,
            action=body.action,
            changes=body.changes.model_dump(mode="json", exclude_unset=True),
            asset_ids=ids,
            source=source_of(request),
        )
        note.object_id = str(row.id)
        # Codes and counts only (AuditNote): how the assets were chosen and how many matched.
        note.details = {
            "action": row.action,
            "all_matching": body.all_matching,
            "matched": row.total,
        }
        return Created(body=AssetBulkJobOut.of(row))

    # With `all_matching` the query string chooses the assets, so it is part of what a repeated
    # Idempotency-Key must match: the same key with another filter is a conflict, never a replay
    # of the first job on the wrong assets. Picked IDs keep their plain body fingerprint.
    target: BaseModel | dict[str, object] = (
        {
            "body": body.model_dump(mode="json"),
            "query": sorted(request.query_params.multi_items()),
        }
        if body.all_matching
        else body
    )
    return await idempotency.run(target, run, status_code=status.HTTP_202_ACCEPTED)


@router.get("/bulk-jobs", summary="Your latest asset bulk jobs")
async def list_bulk_jobs(session: TenantSession, subject: Manage) -> list[AssetBulkJobOut]:
    """Newest first, without their results."""
    rows = await bulk_jobs.jobs(session, subject)
    return [AssetBulkJobOut.of(r, results=False) for r in rows]


@router.get(
    "/bulk-jobs/{job_id}",
    summary="One of your asset bulk jobs",
    responses={404: {"model": ProblemDetail, "description": "asset_bulk_job_not_found"}},
)
async def get_bulk_job(
    job_id: uuid.UUID, session: TenantSession, subject: Manage
) -> AssetBulkJobOut:
    """Its progress and a result per finished asset."""
    return AssetBulkJobOut.of(await bulk_jobs.job(session, subject, job_id))


# --- merges (REQ-AST-052) ----------------------------------------------------------------------


class AssetMergeFieldOut(BaseModel):
    """One field: both values (as text or null) and the suggested side.

    Money is hidden (`hidden`, both values null) without assets.view_financials.
    """

    field: str
    survivor: Any = None
    merged: Any = None
    side: MergeSide
    hidden: bool = False


class AssetMergeMovingOut(BaseModel):
    """What moves from the duplicate to the asset kept: its open loan and live bookings."""

    loans: int = 0
    bookings: int = 0


class AssetMergeRefusalOut(BaseModel):
    """Why the merge would be refused now: a problem code and its params (what is in the way)."""

    code: str = Field(
        description="asset_merge_both_on_loan, asset_merge_booking_clash, asset_merge_loan_clash"
        " or asset_merge_survivor_held"
    )
    params: dict[str, str] = Field(default_factory=dict)


class AssetMergePreviewOut(BaseModel):
    """The two assets with the suggested survivor first, and the field-by-field choice."""

    survivor: AssetOut
    merged: AssetOut
    swapped: bool = Field(description="The suggestion (discovered, newest scan) swapped them.")
    fields: list[AssetMergeFieldOut]
    moving: AssetMergeMovingOut = Field(default_factory=AssetMergeMovingOut)
    refusal: AssetMergeRefusalOut | None = Field(
        default=None, description="Set when the merge would be refused: resolve it first."
    )


@router.get(
    "/merge-preview",
    summary="What a merge of two assets would keep",
    responses={
        404: {"model": ProblemDetail, "description": "asset_not_found"},
        409: {"model": ProblemDetail, "description": "asset_merge_same"},
    },
)
async def merge_preview(
    first: Annotated[uuid.UUID, Query(description="One asset.")],
    second: Annotated[uuid.UUID, Query(description="The other.")],
    session: TenantSession,
    subject: Manage,
) -> AssetMergePreviewOut:
    """assets.manage on both (each within your scope); the suggested survivor comes first."""
    found = await merge.preview(session, subject, first, second)
    return AssetMergePreviewOut(
        survivor=AssetOut.of(found.survivor, subject),
        merged=AssetOut.of(found.merged, subject),
        swapped=found.swapped,
        fields=[
            AssetMergeFieldOut(
                field=f.field, survivor=f.survivor, merged=f.merged, side=f.side, hidden=f.hidden
            )
            for f in found.fields
        ],
        moving=AssetMergeMovingOut(**found.moving),
        refusal=None
        if found.refusal is None
        else AssetMergeRefusalOut(code=found.refusal[0], params=found.refusal[1]),
    )


class AssetMergeIn(BaseModel):
    """Merge one asset into another, at the versions you saw, with your field choices."""

    model_config = ConfigDict(extra="forbid")

    survivor_id: uuid.UUID
    survivor_version: int
    merged_id: uuid.UUID
    merged_version: int
    choices: dict[str, MergeSide] = Field(
        default_factory=dict, description="Field -> side; a field left out keeps the suggestion."
    )


class AssetMergeMappingOut(BaseModel):
    """Whose value one field kept."""

    field: str
    side: MergeSide


class AssetMergeOut(BaseModel):
    """The survivor after the merge, the mapping and what moved to it (counts)."""

    merge_id: uuid.UUID
    survivor: AssetOut
    mapping: list[AssetMergeMappingOut]
    moved: dict[str, int]


@router.post(
    "/merges",
    summary="Merge a duplicate asset into another",
    status_code=status.HTTP_201_CREATED,
    response_model=AssetMergeOut,
    responses={
        404: {"model": ProblemDetail, "description": "asset_not_found"},
        409: {
            "model": ProblemDetail,
            "description": "version_conflict, asset_merge_both_on_loan, asset_merge_booking_clash,"
            " asset_merge_loan_clash, asset_merge_survivor_held, asset_merge_nested",
        },
    },
)
async def merge_assets(  # noqa: PLR0913 - FastAPI dependencies
    *,
    body: AssetMergeIn,
    session: TenantSession,
    subject: Manage,
    idempotency: Idempotency,
    request: Request,
    note: Annotated[AuditNote, audited("asset.merged", object_type="asset")],
) -> Response:
    """assets.manage on both assets; the merged one goes to the trash.

    Its tag, serial and barcode then find the survivor. One audit entry holds the field
    mapping. Send an Idempotency-Key.
    """

    async def run() -> Created:
        done = await merge.merge(
            session,
            subject,
            body.survivor_id,
            body.merged_id,
            survivor_version=body.survivor_version,
            merged_version=body.merged_version,
            choices={k: v.value for k, v in body.choices.items()},
            source=source_of(request),
        )
        note.object_id = str(done.survivor.id)
        note.details = {
            "merged_asset_id": str(body.merged_id),
            "mapping": done.mapping,
            "moved": done.moved,
            "loans_moved": done.moved.get("loans", 0),
            "bookings_moved": done.moved.get("bookings", 0),
        }
        return Created(
            body=AssetMergeOut(
                merge_id=done.merge.id,
                survivor=AssetOut.of(done.survivor, subject),
                mapping=[
                    AssetMergeMappingOut(field=m["field"], side=MergeSide(m["side"]))
                    for m in done.mapping
                ],
                moved=done.moved,
            ),
            headers={"ETag": f'"{done.survivor.version}"'},
        )

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


# --- imports (REQ-AST-053) ---------------------------------------------------------------------


class AssetImportProblemOut(BaseModel):
    """One refused row: its number in the file, the column and the reason code.

    In a mapped import, `column` is the column's position in the file (1 = the first) and
    `heading` the file's own heading there (show it as it is; none when the heading is blank).
    """

    row: int | None
    field: str | None
    code: str
    # Left out when None: a file read by its fixed headings answers exactly as before.
    column: int | None = Field(default=None, exclude_if=lambda value: value is None)
    heading: str | None = Field(default=None, exclude_if=lambda value: value is None)


class AssetImportOut(BaseModel):
    """An import and how far it got. Updates live (`assets.import_progress`)."""

    id: uuid.UUID
    kind: ImportKind
    mode: ImportMode
    match_on: ImportMatch
    dry_run: bool
    file_name: str
    file_format: Literal["csv", "xlsx"]
    status: AssetImportStatus
    total: int
    processed: int
    created_count: int
    updated_count: int
    failed_count: int
    problems: list[AssetImportProblemOut]
    mapping: list[str] | None = Field(
        default=None,
        description='The field mapping, one field per file column ("": not imported); left'
        " out when the file's headings name the fields.",
        exclude_if=lambda value: value is None,
    )
    failure: str | None
    failure_detail: str | None
    created_at: datetime
    checked_at: datetime | None
    finished_at: datetime | None
    version: int

    @classmethod
    def of(cls, row: AssetImport) -> "AssetImportOut":
        """From the row (never the file)."""
        return cls.model_validate(row, from_attributes=True)


class AssetImportCustomFieldOut(BaseModel):
    """An asset custom field an import may fill: its key (`custom.<key>`) and its names."""

    key: str
    labels: dict[str, str]


class AssetImportPreviewOut(BaseModel):
    """A file's first row, a few sample values per column and a suggested mapping."""

    headings: list[str] = Field(
        description="The file's first row, one entry per column in order (blank ones too)."
    )
    samples: list[list[str]] = Field(description="Per column, up to 5 values (text, capped).")
    suggested: list[str] = Field(
        description='Per column, the field it seems to fill ("": none); a mapping to start from.'
    )
    fields: list[str] = Field(description="The fixed fields this kind of file can fill.")
    custom_fields: list[AssetImportCustomFieldOut]
    required: list[str] = Field(description="Fields a mapping must fill for this mode and match.")


class AssetImportTarget(BaseModel):
    """The Idempotency-Key fingerprint of an upload."""

    name: str
    kind: str
    mode: str
    match_on: str
    dry_run: bool
    size: int
    mapping: str | None = None


@router.post(
    "/imports",
    summary="Import assets, consumables or vendors from a CSV or Excel file",
    dependencies=[Depends(body_limit(IMPORT_LIMITS.max_file_bytes + 1))],  # it checks its own
    status_code=status.HTTP_201_CREATED,
    response_model=AssetImportOut,
    responses={
        422: {
            "model": ProblemDetail,
            "description": "asset_import_file_too_large, asset_import_mapping_* (before any row)",
        }
    },
)
async def start_import(  # noqa: PLR0913 - the upload's facts, explicit
    *,
    request: Request,
    session: TenantSession,
    subject: View,
    idempotency: Idempotency,
    note: Annotated[AuditNote, audited("asset_import.started", object_type="asset_import")],
    name: Annotated[str, Query(min_length=1, max_length=255)],
    kind: Annotated[ImportKind, Query()],
    mode: Annotated[ImportMode, Query()] = ImportMode.ADD_UPDATE,
    match_on: Annotated[ImportMatch, Query()] = ImportMatch.TAG,
    dry_run: Annotated[bool, Query(description="Check every row and change nothing.")] = True,
    mapping: Annotated[
        str | None,
        Query(
            description=(
                'A JSON array, one field per file column in order: "" = not imported; the'
                " preview's `fields`, and for assets `custom.<key>`. Example:"
                ' ["name","","product","custom.cost_centre"]. Without it the file\'s headings'
                " must be the fixed ones."
            ),
        ),
    ] = None,
) -> Response:
    """The raw file as the body (up to 25 MB, 20,000 rows); it is read in the background.

    Assets and consumables need assets.manage; vendors vendors.create (to add) and
    vendors.manage (to update). A dry run (the default) changes nothing. A mapping is checked
    before any row is read (an unknown field, a field in two columns, a required field left
    out, not one entry per column of the file: 422, and no import is made).
    """
    wanted = None if mapping is None else imports.read_mapping(mapping)
    content = bytearray()
    async for piece in request.stream():
        content += piece
        if len(content) > IMPORT_LIMITS.max_file_bytes:
            raise ValidationFailed(code="asset_import_file_too_large", params=imports.FORMAT_WORDS)
    note.skip = True
    target = AssetImportTarget(
        name=name, kind=kind, mode=mode, match_on=match_on, dry_run=dry_run, size=len(content),
        mapping=mapping,
    )  # fmt: skip

    async def operation() -> Created:
        job = await imports.start_import(
            session,
            subject,
            kind=kind,
            mode=mode,
            match_on=match_on,
            file_name=name,
            content=bytes(content),
            dry_run=dry_run,
            mapping=wanted,
        )
        note.skip = False
        note.object_id = str(job.id)
        note.details = {
            "kind": kind.value,
            "mode": mode.value,
            "dry_run": dry_run,
            "file_bytes": len(content),
            "mapped_columns": 0 if wanted is None else sum(1 for f in wanted if f),
        }
        return Created(AssetImportOut.of(job), headers={"ETag": f'"{job.version}"'})

    return await idempotency.run(target, operation)


@router.post(
    "/imports/preview",
    summary="A file's headings, sample values and a suggested field mapping",
    dependencies=[Depends(body_limit(IMPORT_LIMITS.max_file_bytes + 1))],  # it checks its own
    responses={422: {"model": ProblemDetail, "description": "asset_import_file_too_large"}},
)
async def preview_import(  # noqa: PLR0913 - the upload's facts, explicit
    *,
    request: Request,
    session: TenantSession,
    subject: View,
    name: Annotated[str, Query(min_length=1, max_length=255)],
    kind: Annotated[ImportKind, Query()],
    mode: Annotated[ImportMode, Query()] = ImportMode.ADD_UPDATE,
    match_on: Annotated[ImportMatch, Query()] = ImportMatch.TAG,
) -> AssetImportPreviewOut:
    """The raw file as the body, as for an import; only its first rows are read. Stores nothing.

    The same rights as the import itself. Samples are text, at most 5 rows of 100 characters.
    """
    content = bytearray()
    async for piece in request.stream():
        content += piece
        if len(content) > IMPORT_LIMITS.max_file_bytes:
            raise ValidationFailed(code="asset_import_file_too_large", params=imports.FORMAT_WORDS)
    found = await imports.preview_import(
        session, subject, kind=kind, mode=mode, match_on=match_on, file_name=name,
        content=bytes(content),
    )  # fmt: skip
    return AssetImportPreviewOut(
        headings=found.headings,
        samples=found.samples,
        suggested=found.suggested,
        fields=found.fields,
        custom_fields=[
            AssetImportCustomFieldOut(key=key, labels=labels)
            for key, labels in found.custom.items()
        ],
        required=found.required,
    )


@router.get("/imports", summary="Your latest imports")
async def list_imports(session: TenantSession, subject: View) -> list[AssetImportOut]:
    """The last 20, newest first."""
    return [AssetImportOut.of(job) for job in await imports.recent_imports(session, subject)]


@router.get(
    "/imports/{import_id}",
    summary="One of your imports",
    responses={404: {"model": ProblemDetail, "description": "asset_import_not_found"}},
)
async def get_import(
    import_id: uuid.UUID, session: TenantSession, subject: View, response: Response
) -> AssetImportOut:
    """Its progress and refused rows."""
    job = await imports.own_import(session, subject, import_id)
    set_etag(response, job.version)
    return AssetImportOut.of(job)


@router.post(
    "/imports/{import_id}/run",
    summary="Run a checked dry run for real",
    responses={409: {"model": ProblemDetail, "description": "asset_import_not_checked"}},
    dependencies=[
        audited("asset_import.run", object_type="asset_import", object_param="import_id")
    ],
)
async def run_import(
    import_id: uuid.UUID,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    response: Response,
) -> AssetImportOut:
    """The same file, mode and match, applied this time (If-Match)."""
    job = await imports.start_run(session, subject, import_id, expected_version=version)
    set_etag(response, job.version)
    return AssetImportOut.of(job)
