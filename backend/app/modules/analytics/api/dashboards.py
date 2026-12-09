"""Dashboards over HTTP (WP-036): `/api/v1/dashboards`.

Widgets carry report definitions; the console runs each through `POST /reports/run` (with the
dashboard's filters added), so a widget counts exactly what the viewer could list.
"""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.entitlements import ENTITLEMENT_GATE_STATE, EntitlementGate
from app.core.errors import AppError, PermissionDenied, ProblemDetail, ValidationFailed
from app.core.tenancy import TenantContext, resolve_tenant
from app.modules.analytics.api.routes import CONFLICT, RESPONSES, _source, _validator, _zone
from app.modules.analytics.domain.builtin import BUILTIN as BUILTIN_REPORTS
from app.modules.analytics.domain.dashboard import DashboardBody, Widget
from app.modules.analytics.domain.widgets import (
    BUILTIN_ENTITIES,
    LISTED,
    SECTIONS,
    WidgetTemplate,
)
from app.modules.analytics.service import dashboard_shares, dashboards
from app.modules.analytics.service.compiler import check_people, compile_report
from app.modules.analytics.service.library import VIEW
from app.modules.analytics.service.runner import resolve_provider
from app.modules.audit import audited
from app.modules.identity_access import Subject
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.ratelimit import rate_limit
from app.shared.history import source_of

if TYPE_CHECKING:
    from app.shared.reporting import ReportingSource

router = APIRouter(
    prefix="/dashboards",
    tags=["dashboards"],
    dependencies=[Depends(rate_limit("reports"))],
    responses={**RESPONSES, 404: {"model": ProblemDetail, "description": "No such dashboard."}},
)

Viewer = Annotated[Subject, Depends(require_permission(VIEW))]
Tenant = Annotated[TenantContext, Depends(resolve_tenant)]
NAME_LANGUAGES = ("en", "ar", "ur")


# --- schemas ------------------------------------------------------------------------------------


ShareKind = Literal["everyone", "role", "group", "user"]
ShareAccess = Literal["view", "edit"]


class DashboardShareOut(BaseModel):
    """Who a dashboard is shared with (REQ-DSH-027); IDs only, the screen names them."""

    kind: ShareKind
    principal_id: str | None = Field(description="The role, group or user; None for everyone.")
    access: ShareAccess


class DashboardShareIn(BaseModel):
    """One share: everyone (view only), a role, a support group or a person."""

    kind: ShareKind
    principal_id: uuid.UUID | None = None
    access: ShareAccess = "view"


class DashboardSharesIn(BaseModel):
    """The whole list of shares, replacing the current one (at most 200)."""

    shares: list[DashboardShareIn] = Field(max_length=200)


class DashboardOut(BaseModel):
    """A dashboard as you see it: built-in (`builtin` set) or user-made."""

    ref: str = Field(description='"builtin:<code>" or the dashboard id.')
    builtin: str | None = Field(description="The built-in code (named by `dashboard.<code>`).")
    name: str | None = Field(description="A user-made dashboard's name; None for built-ins.")
    names: dict[str, str]
    description: str | None
    owner_id: str | None
    shared: bool
    group_id: str | None = Field(description="The support group it belongs to (D-152).")
    group_removed: bool = Field(
        description="Its group was deleted: its owner's private dashboard again (D-152)."
    )
    copied_from: str | None
    body: DashboardBody
    version: int
    updated_at: datetime | None
    can_edit: bool
    shares: list[DashboardShareOut] = Field(
        description=(
            "Who it is shared with, for those who may edit it (empty otherwise). A share gives "
            "the layout only: every widget runs as its viewer, with their own scope and rights."
        )
    )

    @classmethod
    def of(cls, found: dashboards.DashboardView) -> "DashboardOut":
        """From the service view."""
        record = found.record
        return cls(
            ref=found.ref,
            builtin=found.builtin,
            name=record.name if record else None,
            names=dict(record.names) if record else {},
            description=record.description if record else None,
            owner_id=str(record.owner_id) if record else None,
            shared=found.shared,
            group_id=str(record.group_id) if record and record.group_id else None,
            group_removed=found.group_removed,
            copied_from=record.copied_from if record else None,
            body=found.body,
            version=record.version if record else 1,
            updated_at=record.updated_at if record else None,
            can_edit=found.can_edit,
            shares=[
                DashboardShareOut(
                    kind=s.principal_kind,  # type: ignore[arg-type]  # checked by the table's code check
                    principal_id=str(s.principal_id) if s.principal_id else None,
                    access=s.access,  # type: ignore[arg-type]  # checked by the table's code check
                )
                for s in found.shares
            ]
            if found.can_edit
            else [],
        )


class DashboardListOut(BaseModel):
    """The dashboard picker (REQ-DSH-005): every dashboard you may see, your favourites, home."""

    items: list[DashboardOut]
    favourites: list[str]
    group_choices: list[str] | None = Field(
        description="Groups you may make dashboards for (D-152); null: any group."
    )
    home: str
    home_chosen: bool = Field(description="True: your own choice; False: your role's home.")


class DashboardIn(BaseModel):
    """A new dashboard: private, `shared` (`dashboards.share`) or a group's (D-152)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    names: dict[Literal["en", "ar", "ur"], str] = Field(default_factory=dict)
    description: str | None = Field(default=None, max_length=1000)
    shared: bool = False
    group_id: uuid.UUID | None = Field(
        default=None, description="A group's dashboard: its lead or dashboards.manage_defaults."
    )
    body: DashboardBody = Field(default_factory=DashboardBody)
    copied_from: str | None = Field(default=None, max_length=100)


class DashboardPatch(BaseModel):
    """The fields to change."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    names: dict[Literal["en", "ar", "ur"], str] | None = None
    description: str | None = Field(default=None, max_length=1000)
    shared: bool | None = None
    group_id: uuid.UUID | None = Field(default=None, description="Null takes it out of its group.")
    body: DashboardBody | None = None


class HomeIn(BaseModel):
    """Your home dashboard; None goes back to your role's (REQ-DSH-002 AC2)."""

    model_config = ConfigDict(extra="forbid")

    dashboard_ref: str | None = Field(default=None, max_length=100)


class HomeOut(BaseModel):
    """Which dashboard your home page shows."""

    dashboard_ref: str
    chosen: bool


class RoleHomeIn(BaseModel):
    """A role's home dashboard: built-in or shared; None clears it."""

    model_config = ConfigDict(extra="forbid")

    dashboard_ref: str | None = Field(default=None, max_length=100)


# --- routes -------------------------------------------------------------------------------------


async def _may_report(
    request: Request, session: TenantSession, context: TenantContext, subject: Subject, entity: str
) -> bool:
    """Whether the viewer may report on `entity` (permission and licence), as `_source` asks."""
    try:
        provider = resolve_provider(entity, subject)
        gate: EntitlementGate | None = getattr(request.app.state, ENTITLEMENT_GATE_STATE, None)
        if gate is not None:
            await gate.check_request(
                context, feature=provider.feature, write=False, session=session
            )
    except AppError:
        return False
    return True


async def _reportable(
    request: Request, session: TenantSession, context: TenantContext, subject: Subject
) -> frozenset[str]:
    """The built-in dashboards' entities the viewer may report on."""
    needed = {e for entities in BUILTIN_ENTITIES.values() for e in entities}
    return frozenset(
        [e for e in sorted(needed) if await _may_report(request, session, context, subject, e)]
    )


@router.get("", summary="Dashboards you may see")
async def list_dashboards(
    session: TenantSession, subject: Viewer, context: Tenant, request: Request
) -> DashboardListOut:
    """Built-in first, then shared and your own; with your favourites and your home.

    A built-in dashboard over an entity you may not report on (changes without their licence or
    `changes.view`) is left out, so nobody opens a page of tiles that cannot load (WP-045d S4c).
    """
    reportable = await _reportable(request, session, context, subject)
    views = await dashboards.list_dashboards(session, subject, reportable)
    found = await dashboards.home(session, subject, reportable)
    return DashboardListOut(
        items=[DashboardOut.of(v) for v in views],
        favourites=await dashboards.favourites(session, subject),
        group_choices=await dashboards.group_choices(session, subject),
        home=found.ref,
        home_chosen=found.chosen,
    )


@router.get("/home", summary="Your home dashboard")
async def get_home(
    session: TenantSession, subject: Viewer, context: Tenant, request: Request
) -> HomeOut:
    """Your choice, else your role's, else the built-in home of your role."""
    reportable = await _reportable(request, session, context, subject)
    found = await dashboards.home(session, subject, reportable)
    return HomeOut(dashboard_ref=found.ref, chosen=found.chosen)


@router.put("/home", summary="Choose your home dashboard")
async def put_home(
    body: HomeIn, session: TenantSession, subject: Viewer, context: Tenant, request: Request
) -> HomeOut:
    """A dashboard you can see, or null to go back to your role's home."""
    reportable = await _reportable(request, session, context, subject)
    found = await dashboards.set_home(session, subject, body.dashboard_ref, reportable)
    return HomeOut(dashboard_ref=found.ref, chosen=found.chosen)


@router.get("/role-homes", summary="Home dashboards set per role")
async def get_role_homes(session: TenantSession, subject: Viewer) -> dict[str, str]:
    """Needs `dashboards.manage_defaults`. Role key → dashboard reference."""
    return await dashboards.role_homes(session, subject)


@router.put(
    "/role-homes/{role_key}",
    summary="Set a role's home dashboard",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[audited("dashboard.role_home_set", object_type="role", object_param="role_key")],
)
async def put_role_home(
    role_key: str, body: RoleHomeIn, session: TenantSession, subject: Viewer
) -> None:
    """Needs `dashboards.manage_defaults`; a built-in or shared dashboard, or null."""
    await dashboards.set_role_home(session, subject, role_key, body.dashboard_ref)


@router.put("/favourites/{ref}", summary="Star a dashboard", status_code=status.HTTP_204_NO_CONTENT)
async def star(ref: str, session: TenantSession, subject: Viewer) -> None:
    """Moves it to your favourites at once (REQ-DSH-005 AC1)."""
    await dashboards.set_favourite(session, subject, ref, starred=True)


@router.delete(
    "/favourites/{ref}", summary="Unstar a dashboard", status_code=status.HTTP_204_NO_CONTENT
)
async def unstar(ref: str, session: TenantSession, subject: Viewer) -> None:
    """Idempotent."""
    await dashboards.set_favourite(session, subject, ref, starred=False)


@router.post(
    "",
    summary="Create or copy a dashboard",
    status_code=status.HTTP_201_CREATED,
    response_model=DashboardOut,
)
async def create_dashboard(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    body: DashboardIn,
    session: TenantSession,
    subject: Viewer,
    context: Tenant,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """Needs `dashboards.create`. A copy names its original in `copied_from` (REQ-DSH-021)."""

    async def go() -> Created:
        saved = await dashboards.create_dashboard(
            session,
            subject,
            name=body.name,
            names={str(k): v for k, v in body.names.items()},
            description=body.description,
            shared=body.shared,
            group_id=body.group_id,
            body=body.body,
            copied_from=body.copied_from,
            validate=_validator(request, session, context, subject),
            source=source_of(request),
        )
        out = DashboardOut.of(saved)
        return Created(
            body=out,
            headers={"Location": f"/api/v1/dashboards/{out.ref}", "ETag": f'"{out.version}"'},
        )

    return await idempotency.run(body, go, status_code=status.HTTP_201_CREATED)


class WidgetCatalogueEntryOut(BaseModel):
    """One widget you may add (D-114); its description label is `<title_key>.description`."""

    code: str
    module: str = Field(description="Report folder code: `report_folder.<module>`.")
    section: str = Field(description="Section code: `widget_section.<section>`.")
    title_key: str
    widget: Widget = Field(description="The widget to add, at x 0 / y 0 in its default size.")
    coming_with: str | None = Field(
        description="Not available yet: arrives with this package (`widget_coming.<code>`)."
    )


class WidgetCatalogueOut(BaseModel):
    """The "Add widget" catalogue: sections in their order, and the entries."""

    sections: list[str]
    entries: list[WidgetCatalogueEntryOut]


def _entity(template: WidgetTemplate) -> str:
    source = template.source
    if "report" in source:
        return str(source["report"]["entity"])
    if "records" in source:
        return str(source["records"]["entity"])
    return BUILTIN_REPORTS[str(source["report_ref"]).removeprefix("builtin:")].definition.entity


@router.get("/widgets", summary="The widget catalogue")
async def widget_catalogue(
    session: TenantSession, subject: Viewer, context: Tenant, request: Request
) -> WidgetCatalogueOut:
    """Every widget you may add, by module and section (D-114).

    Only widgets over entities you may report on (permission and licence); each still shows only
    the records you may see.
    """
    sources: dict[str, ReportingSource | None] = {}
    entries: list[WidgetCatalogueEntryOut] = []
    zone = _zone(request)
    now = datetime.now(zone)
    for template in LISTED:  # not a built-in dashboard's own short entry (lane C, #850)
        entity = _entity(template)
        if entity not in sources:
            try:
                sources[entity] = await _source(request, session, context, subject, entity)
            except AppError:
                sources[entity] = None
        source = sources[entity]
        if source is None:
            continue
        ref = str(template.source.get("report_ref", ""))
        if ref:
            # As the report library: a built-in report the viewer cannot run (its fields or
            # measures are not in their source, e.g. assets' money without view_financials)
            # is not offered as a widget either.
            report = BUILTIN_REPORTS.get(ref.removeprefix("builtin:"))
            if report is None:  # a ref the catalogue no longer has: never a 500 for all
                continue
            try:
                compile_report(
                    report.definition,
                    source,
                    now=now,
                    zone=zone.key,
                )
            except (ValidationFailed, PermissionDenied):
                continue
        widget = template.widget(template.code[:40].rstrip("_-"), 0, 0)
        if widget.report is not None:
            # REQ-DSH-040: a widget of figures about people is offered only to those who may see
            # them (`@me` as the viewer, as the dashboard runs it); like the library's built-ins.
            try:
                check_people(dashboards.for_viewer(widget.report, subject), source)
            except PermissionDenied:
                continue
        entries.append(
            WidgetCatalogueEntryOut(
                code=template.code,
                module=template.module,
                section=template.section,
                title_key=widget.title_key or "",
                widget=widget,
                coming_with=template.coming_with,
            )
        )
    return WidgetCatalogueOut(sections=list(SECTIONS), entries=entries)


@router.get("/{ref}", summary="Get a dashboard")
async def get_dashboard(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    ref: str,
    session: TenantSession,
    subject: Viewer,
    response: Response,
    context: Tenant,
    request: Request,
) -> DashboardOut:
    """A built-in one, a shared one, or your own; 404 otherwise."""
    reportable = await _reportable(request, session, context, subject)
    found = await dashboards.get_dashboard(session, subject, ref, reportable)
    out = DashboardOut.of(found)
    set_etag(response, out.version)
    return out


@router.patch("/{ref}", summary="Change a dashboard", responses=CONFLICT)
async def update_dashboard(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    ref: str,
    body: DashboardPatch,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    context: Tenant,
    response: Response,
    request: Request,
) -> DashboardOut:
    """The fields you send, with If-Match. Built-in dashboards are never changed (copy them)."""
    values = {name: getattr(body, name) for name in body.model_fields_set}
    saved = await dashboards.update_dashboard(
        session,
        subject,
        ref,
        expected_version=version,
        values=values,
        validate=_validator(request, session, context, subject),
        source=source_of(request),
    )
    out = DashboardOut.of(saved)
    set_etag(response, out.version)
    return out


@router.put("/{ref}/shares", summary="Share a dashboard", responses=CONFLICT)
async def set_dashboard_shares(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    ref: str,
    body: DashboardSharesIn,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    response: Response,
    request: Request,
) -> DashboardOut:
    """Replace who it is shared with, with If-Match (REQ-DSH-027).

    Everyone (view only), roles (`dashboards.share`), groups and people (the owner, or
    `dashboards.share`). An edit right lets someone change the layout, not the shares. A share
    never gives anyone the owner's data: each widget runs with its viewer's own rights.
    """
    saved = await dashboards.set_shares(
        session,
        subject,
        ref,
        expected_version=version,
        wanted=[dashboard_shares.ShareSpec(s.kind, s.principal_id, s.access) for s in body.shares],
        source=source_of(request),
    )
    out = DashboardOut.of(saved)
    set_etag(response, out.version)
    return out


class WidgetAppendIn(BaseModel):
    """A report to add at the bottom of a dashboard (REQ-RPT-040)."""

    # Stripped first: a title of spaces is refused here (422), never an empty widget title.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    report_ref: str = Field(max_length=100, description="A saved report's ID, or `builtin:<code>`.")
    title: str = Field(min_length=1, max_length=120)
    size: Literal["s", "m", "l"] = Field(default="m", description="`widget_size.<code>`.")


class WidgetAppendOut(BaseModel):
    """The dashboard after the append, and the widget added."""

    dashboard: DashboardOut
    widget: Widget


@router.post(
    "/{ref}/widgets",
    summary="Add a report to a dashboard",
    status_code=status.HTTP_201_CREATED,
    response_model=WidgetAppendOut,
)
async def append_widget(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    ref: str,
    body: WidgetAppendIn,
    session: TenantSession,
    subject: Viewer,
    context: Tenant,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """At the bottom, as an editor may change the dashboard; only the new report is checked.

    No If-Match: the dashboard is locked while the widget is added, so appends never lose each
    other (see `dashboards.append_widget`).
    """

    async def go() -> Created:
        saved, widget = await dashboards.append_widget(
            session,
            subject,
            ref,
            report_ref=body.report_ref,
            title=body.title,
            size=body.size,
            validate=_validator(request, session, context, subject),
            source=source_of(request),
        )
        out = WidgetAppendOut(dashboard=DashboardOut.of(saved), widget=widget)
        return Created(
            body=out,
            headers={
                "Location": f"/api/v1/dashboards/{out.dashboard.ref}",
                "ETag": f'"{out.dashboard.version}"',
            },
        )

    return await idempotency.run(body, go, status_code=status.HTTP_201_CREATED)


@router.delete(
    "/{ref}",
    summary="Delete a dashboard",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=CONFLICT,
)
async def delete_dashboard(
    ref: str,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
) -> None:
    """Needs If-Match."""
    await dashboards.delete_dashboard(
        session, subject, ref, expected_version=version, source=source_of(request)
    )
