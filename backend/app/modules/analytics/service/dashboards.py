"""Dashboards (WP-036; REQ-DSH-002, 003, 005, 019, 021, 026, 028, 029).

Who sees what:
- built-in dashboards: everyone holding `reports.view` (read-only, copyable);
- a user-made dashboard: its owner, and everyone holding `reports.view` once it is shared;
- each viewer's widgets show the data they may see (they run through the report engine).
Creating needs `dashboards.create`, sharing `dashboards.share`, setting a role's home
`dashboards.manage_defaults`. The owner edits and deletes; `dashboards.manage_defaults` also
edits shared ones.

Group dashboards (D-152): a dashboard may belong to one support group instead of being shared.
The group's members see it (their memberships, `Subject.group_ids`); its lead (organization's
`may_manage_group`: `groups.manage`, or `groups.manage_own` for a group they lead) or
`dashboards.manage_defaults` change it; anyone else gets 403 `group_not_led` /
`permission_denied`. Widgets still run as each viewer. If the group is deleted, its dashboards
are their owner's private ones again, and `dashboards.manage_defaults` holders see them marked
`group_removed`; they never become visible to everyone.

Every write is versioned (If-Match), recorded in field history and emitted through the outbox in
the same transaction.

Home (REQ-DSH-002): the person's own choice (while they can still see it), else their role's
default (an admin's choice, else the built-in role home), else "my work".
"""

import json
import uuid
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, FieldError, NotFound, PermissionDenied, ValidationFailed
from app.modules.analytics.domain.builtin import BUILTIN as BUILTIN_REPORTS
from app.modules.analytics.domain.builtin import BUILTIN_PREFIX as REPORT_BUILTIN_PREFIX
from app.modules.analytics.domain.dashboard import (
    BUILTIN_PREFIX,
    GRID_COLUMNS,
    MAX_WIDGETS,
    MY_GROUPS,
    DashboardBody,
    Placement,
    Widget,
    builtin_ref,
    with_viewer,
)
from app.modules.analytics.domain.definition import ReportDefinition
from app.modules.analytics.domain.widgets import (
    BUILTIN_DASHBOARDS,
    BUILTIN_ENTITIES,
    FALLBACK_HOME,
    ROLE_HOMES,
)
from app.modules.analytics.events import DashboardDeleted, DashboardHomeChanged, DashboardSaved
from app.modules.analytics.infra.models import (
    Dashboard,
    DashboardPreference,
    DashboardRoleDefault,
    DashboardShare,
)
from app.modules.analytics.service import dashboard_shares as shares
from app.modules.analytics.service.library import VIEW, get_report
from app.modules.identity_access import Subject, role_names
from app.modules.organization import (
    existing_unit_ids,
    led_groups,
    may_manage_group,
    require_group_manager,
)
from app.shared.db.repository import Repository
from app.shared.events import record_event
from app.shared.history import Change, Source, record_changes

CREATE = "dashboards.create"
SHARE = "dashboards.share"
MANAGE_DEFAULTS = "dashboards.manage_defaults"
# organization's group rights (D-152), named here only to offer the right groups in the picker.
GROUPS_MANAGE = "groups.manage"
GROUPS_MANAGE_OWN = "groups.manage_own"
RECORD_TYPE = "dashboard"
MAX_FAVOURITES = 200

# Checks a widget's definition against its entity as the saver sees it (422 on any problem).
Validator = Callable[[ReportDefinition], Awaitable[None]]


class DashboardRepository(Repository[Dashboard]):
    """User-made dashboards of the session's tenant."""

    model = Dashboard


@dataclass(frozen=True)
class DashboardView:
    """A dashboard as one viewer sees it: built-in (code) or user-made (row)."""

    ref: str
    builtin: str | None
    record: Dashboard | None
    body: DashboardBody
    can_edit: bool
    # D-152: its group was deleted, so it is its owner's private dashboard again.
    group_removed: bool = False
    # REQ-DSH-027: who it is shared with (the API shows them to those who may edit it).
    shares: tuple[DashboardShare, ...] = ()

    @property
    def shared(self) -> bool:
        """Built-in dashboards are everyone's; a user-made one once shared."""
        return self.record is None or self.record.shared


def _require(subject: Subject, permission: str) -> None:
    if not subject.holds(permission):
        raise PermissionDenied(params={"permission": permission})


def _visible(subject: Subject) -> Any:  # noqa: ANN401 - SQLAlchemy condition
    # REQ-DSH-027: the shares say who sees it (everyone, a role, a group, a person); one EXISTS.
    seen = [Dashboard.owner_id == subject.user_id, shares.shared_with(subject)]
    if subject.holds(MANAGE_DEFAULTS):
        seen.append(shares.any_group_share())  # including a removed group's (D-152)
    return or_(*seen)


class _Groups:
    """Per request: which groups still exist, and which the subject may manage (D-152)."""

    def __init__(self, session: AsyncSession, subject: Subject) -> None:
        self._session = session
        self._subject = subject
        self._live: frozenset[uuid.UUID] = frozenset()
        self._manages: dict[uuid.UUID, bool] = {}

    async def load(self, records: Sequence[Dashboard]) -> "_Groups":
        ids = sorted({r.group_id for r in records if r.group_id is not None})
        self._live = await existing_unit_ids(self._session, "group", ids)
        return self

    def removed(self, record: Dashboard) -> bool:
        return record.group_id is not None and record.group_id not in self._live

    async def manages(self, group_id: uuid.UUID) -> bool:
        if group_id not in self._manages:
            self._manages[group_id] = await may_manage_group(self._session, self._subject, group_id)
        return self._manages[group_id]


async def _can_edit(
    subject: Subject,
    record: Dashboard,
    groups: _Groups,
    shared: Sequence[DashboardShare] = (),
) -> bool:
    owner = record.owner_id == subject.user_id and subject.holds(CREATE)
    if record.group_id is None:
        # REQ-DSH-027 AC2: an edit share lets its people change the layout (never the shares).
        return (
            owner
            or (bool(shared) and subject.holds(MANAGE_DEFAULTS))
            or shares.may_edit_by_share(subject, shared)
        )
    if subject.holds(MANAGE_DEFAULTS) or shares.may_edit_by_share(subject, shared):
        return True
    if groups.removed(record):
        return owner  # the group is gone: its owner's private dashboard again
    # A live group's dashboard: its lead, never its owner as such (D-152).
    return await groups.manages(record.group_id)


async def _row_view(
    subject: Subject, record: Dashboard, groups: _Groups, shared: Sequence[DashboardShare]
) -> DashboardView:
    return DashboardView(
        ref=str(record.id),
        builtin=None,
        record=record,
        body=DashboardBody.model_validate(record.body),
        can_edit=await _can_edit(subject, record, groups, shared),
        group_removed=groups.removed(record),
        shares=tuple(shared),
    )


async def _row_views(
    session: AsyncSession, subject: Subject, records: Sequence[Dashboard]
) -> list[DashboardView]:
    groups = await _Groups(session, subject).load(records)
    found = await shares.shares_of(session, [r.id for r in records])
    return [await _row_view(subject, r, groups, found[r.id]) for r in records]


def _group_and_shared() -> ValidationFailed:
    # A group's dashboard is never also everyone's (ck_dashboards_group_or_shared).
    return ValidationFailed(
        errors=[
            FieldError(
                field="body.shared",
                code="group_dashboard_shared",
                message_key="errors.field.group_dashboard_shared",
            )
        ]
    )


async def group_choices(session: AsyncSession, subject: Subject) -> list[str] | None:
    """The groups `subject` may make dashboards for: None for any group, else the ones they lead."""
    if subject.holds(MANAGE_DEFAULTS) or subject.holds(GROUPS_MANAGE):
        return None
    if not subject.holds(CREATE) or not subject.holds(GROUPS_MANAGE_OWN):
        return []
    return sorted(str(g) for g in await led_groups(session, subject.user_id))


async def _check_group(
    session: AsyncSession, subject: Subject, group_id: uuid.UUID, *, shared: bool
) -> None:
    """A dashboard may go into this group: it exists, it isn't also shared, and you may."""
    if shared:
        raise _group_and_shared()
    if group_id not in await existing_unit_ids(session, "group", [group_id]):
        raise ValidationFailed(
            errors=[
                FieldError(
                    field="body.group_id",
                    code="group_not_found",
                    message_key="errors.field.group_not_found",
                )
            ]
        )
    if not subject.holds(MANAGE_DEFAULTS):
        await require_group_manager(session, subject, group_id)


def _builtin_view(code: str) -> DashboardView:
    return DashboardView(
        ref=builtin_ref(code),
        builtin=code,
        record=None,
        body=BUILTIN_DASHBOARDS[code],
        can_edit=False,
    )


def _usable(code: str, reportable: Collection[str] | None) -> bool:
    """A built-in dashboard whose entities the viewer may all report on (None: not checked).

    WP-045d S4c (lane C's review): the list, a direct link and the home all leave out a built-in
    over an entity the viewer may not report on, so nobody opens a page of failing tiles.
    """
    return reportable is None or BUILTIN_ENTITIES.get(code, frozenset()) <= set(reportable)


async def list_dashboards(
    session: AsyncSession, subject: Subject, reportable: Collection[str] | None = None
) -> list[DashboardView]:
    """Built-in dashboards, then shared ones and the subject's own (REQ-DSH-005)."""
    _require(subject, VIEW)
    rows = (
        await session.scalars(
            select(Dashboard)
            .where(Dashboard.deleted_at.is_(None), _visible(subject))
            .order_by(Dashboard.name, Dashboard.id)
        )
    ).all()
    builtins = [_builtin_view(c) for c in BUILTIN_DASHBOARDS if _usable(c, reportable)]
    return builtins + await _row_views(session, subject, rows)


async def get_dashboard(
    session: AsyncSession,
    subject: Subject,
    ref: str,
    reportable: Collection[str] | None = None,
) -> DashboardView:
    """One dashboard by reference; 404 when unknown or someone else's private one.

    A built-in over an entity the viewer may not report on reads as unknown too (WP-045d S4c).
    """
    _require(subject, VIEW)
    if ref.startswith(BUILTIN_PREFIX):
        code = ref.removeprefix(BUILTIN_PREFIX)
        if code not in BUILTIN_DASHBOARDS or not _usable(code, reportable):
            raise NotFound(code="dashboard_not_found")
        return _builtin_view(code)
    try:
        dashboard_id = uuid.UUID(ref)
    except ValueError:
        raise NotFound(code="dashboard_not_found") from None
    record = await session.scalar(
        select(Dashboard).where(
            Dashboard.id == dashboard_id, Dashboard.deleted_at.is_(None), _visible(subject)
        )
    )
    if record is None:
        raise NotFound(code="dashboard_not_found")
    return (await _row_views(session, subject, [record]))[0]


def for_viewer(definition: ReportDefinition, subject: Subject) -> ReportDefinition:
    """`definition` with `@me` and `@my_groups` as `subject` (D-114: always on the server)."""
    raw = definition.model_dump(mode="json", by_alias=True)
    return ReportDefinition.model_validate(with_viewer(raw, subject.user_id, subject.group_ids))


async def _check_body(
    session: AsyncSession, subject: Subject, body: DashboardBody, validate: Validator
) -> None:
    """Every widget's report must work for the saver (`@me` as the saver, REQ-DSH-009)."""
    for index, widget in enumerate(body.widgets):
        await _check_widget(session, subject, widget, f"body.body.widgets.{index}", validate)


async def _check_widget(
    session: AsyncSession, subject: Subject, widget: Widget, path: str, validate: Validator
) -> None:
    """One widget's report must work for the saver: shared by a whole save and an append."""
    if widget.report is not None:
        await validate(for_viewer(widget.report, subject))
        return
    if widget.records is not None:
        # The list's own filter fields and scope: checked as a report over the same filter.
        if MY_GROUPS in json.dumps(widget.records.filter_json()):
            raise ValidationFailed(
                errors=[
                    FieldError(
                        field=f"{path}.records.filter",
                        code="my_groups_in_records",
                        message_key="errors.field.my_groups_in_records",
                    )
                ]
            )
        records = ReportDefinition.model_validate(
            {"entity": widget.records.entity, "filter": widget.records.filter_json()}
        )
        await validate(for_viewer(records, subject))
        return
    ref = widget.report_ref or ""
    if ref.startswith(REPORT_BUILTIN_PREFIX):
        if ref.removeprefix(REPORT_BUILTIN_PREFIX) in BUILTIN_REPORTS:
            return
    else:
        try:
            await get_report(session, subject, uuid.UUID(ref))
        except (ValueError, NotFound):
            pass
        else:
            return
    raise ValidationFailed(
        errors=[
            FieldError(
                field=f"{path}.report_ref",
                code="report_not_found",
                message_key="errors.field.report_not_found",
            )
        ]
    )


def _snapshot(record: Dashboard) -> dict[str, Any]:
    return {
        "name": record.name,
        "names": record.names,
        "description": record.description,
        "shared": record.shared,
        "group_id": None if record.group_id is None else str(record.group_id),
        "body": record.body,
    }


async def create_dashboard(  # noqa: PLR0913 - the new dashboard's parts, explicit
    session: AsyncSession,
    subject: Subject,
    *,
    name: str,
    names: Mapping[str, str],
    description: str | None,
    shared: bool,
    body: DashboardBody,
    copied_from: str | None,
    validate: Validator,
    source: Source,
    group_id: uuid.UUID | None = None,
) -> DashboardView:
    """A new dashboard: private, shared (`dashboards.share`) or a group's (D-152).

    REQ-DSH-019, 026; a group's needs its lead or `dashboards.manage_defaults`.
    """
    _require(subject, CREATE)
    if group_id is not None:
        await _check_group(session, subject, group_id, shared=shared)
    if shared:
        _require(subject, SHARE)
    if copied_from is not None:
        await get_dashboard(session, subject, copied_from)  # 404 for a dashboard not visible
    await _check_body(session, subject, body, validate)
    record = Dashboard(
        name=name.strip(),
        names={k: v.strip() for k, v in names.items() if v.strip()},
        description=(description or "").strip() or None,
        owner_id=subject.user_id,
        shared=shared,
        group_id=group_id,
        body=body.model_dump(mode="json", by_alias=True),
        copied_from=copied_from,
    )
    await DashboardRepository(session).add(record)
    await shares.sync_from_legacy(session, record, [])  # REQ-DSH-027: the table says who sees it
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=record.id,
        version=record.version,
        kind="created",
        changes=[Change(k, None, v) for k, v in _snapshot(record).items()],
        source=source,
    )
    await record_event(
        session,
        DashboardSaved(
            dashboard_id=record.id,
            owner_id=record.owner_id,
            shared=record.shared,
            was_shared=False,
            created=True,
            changed_fields=[],
            group_id=record.group_id,
        ),
        aggregate_id=record.id,
        aggregate_version=record.version,
    )
    return (await _row_views(session, subject, [record]))[0]


async def _editable(session: AsyncSession, subject: Subject, ref: str) -> Dashboard:
    found = await get_dashboard(session, subject, ref)
    if found.record is None or not found.can_edit:
        raise PermissionDenied(code="dashboard_not_editable")
    return found.record


async def _check_legacy_share(
    session: AsyncSession, subject: Subject, record: Dashboard, columns: Mapping[str, Any]
) -> None:
    """The old `shared`/`group_id` fields follow the share rules too (lane B's #733 review).

    They can only say "everyone" and one group: on a dashboard shared in ways they cannot
    express (roles, people, edit rights, several groups) they are refused (409), so nothing is
    silently replaced; otherwise the change must be one the subject may make through the shares,
    so an edit share alone never changes who sees it (403).
    """
    current = (await shares.shares_of(session, [record.id]))[record.id]
    expressible = (
        all(
            s.principal_kind in (shares.EVERYONE, shares.GROUP) and s.access == shares.VIEW
            for s in current
        )
        and sum(1 for s in current if s.principal_kind == shares.GROUP) <= 1
    )
    if not expressible:
        raise Conflict(code="dashboard_shares_use_shares_endpoint")
    wanted: list[shares.ShareSpec] = []
    if columns.get("shared", record.shared):
        wanted.append(shares.ShareSpec(shares.EVERYONE, None, shares.VIEW))
    group = columns.get("group_id", record.group_id)
    if group is not None:
        wanted.append(shares.ShareSpec(shares.GROUP, group, shares.VIEW))
    shares.check_may_share(subject, record, current, wanted)


async def update_dashboard(  # noqa: PLR0913, C901 - the change, explicit; one branch per field
    session: AsyncSession,
    subject: Subject,
    ref: str,
    *,
    expected_version: int,
    values: Mapping[str, Any],
    validate: Validator,
    source: Source,
) -> DashboardView:
    """Rename, describe, share or un-share, or change widgets and layout (fields given only)."""
    record = await _editable(session, subject, ref)
    before = _snapshot(record)
    columns: dict[str, Any] = {}
    if "name" in values:
        columns["name"] = values["name"].strip()
    if "names" in values:
        columns["names"] = {k: v.strip() for k, v in values["names"].items() if v.strip()}
    if "description" in values:
        columns["description"] = (values["description"] or "").strip() or None
    if "group_id" in values and values["group_id"] != record.group_id:
        # Into a group: you must manage that one too; out of one: its owner's private again.
        if values["group_id"] is not None:
            await _check_group(session, subject, values["group_id"], shared=False)
        columns["group_id"] = values["group_id"]
    if "shared" in values and values["shared"] != record.shared:
        _require(subject, SHARE)
        columns["shared"] = values["shared"]
    if columns.get("shared", record.shared) and columns.get("group_id", record.group_id):
        raise _group_and_shared()
    if "shared" in columns or "group_id" in columns:
        await _check_legacy_share(session, subject, record, columns)
    if "body" in values:
        body: DashboardBody = values["body"]
        await _check_body(session, subject, body, validate)
        columns["body"] = body.model_dump(mode="json", by_alias=True)
    columns = {k: v for k, v in columns.items() if getattr(record, k) != v}
    if not columns:
        if record.version != expected_version:
            raise Conflict(
                code="version_conflict",
                params={"expected_version": expected_version, "current_version": record.version},
            )
        return (await _row_views(session, subject, [record]))[0]
    return await _save(
        session,
        subject,
        record,
        before=before,
        expected_version=expected_version,
        columns=columns,
        source=source,
    )


async def _save(  # noqa: PLR0913 - the record, its old state and the change, explicit
    session: AsyncSession,
    subject: Subject,
    record: Dashboard,
    *,
    before: dict[str, Any],
    expected_version: int,
    columns: dict[str, Any],
    source: Source,
) -> DashboardView:
    """Write a change with its history and event: shared by a change and a widget append."""
    was_shared = record.shared
    was_group = record.group_id is not None
    updated = await DashboardRepository(session).update(
        record.id, expected_version=expected_version, changes=columns
    )
    if "shared" in columns or "group_id" in columns:
        # The old fields changed (a PATCH as before 0223): the shares follow them.
        current = (await shares.shares_of(session, [updated.id]))[updated.id]
        await shares.sync_from_legacy(session, updated, current)
    after = _snapshot(updated)
    changes = [Change(k, before[k], v) for k, v in after.items() if before[k] != v]
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=updated.id,
        version=updated.version,
        kind="updated",
        changes=changes,
        source=source,
    )
    await record_event(
        session,
        DashboardSaved(
            dashboard_id=updated.id,
            owner_id=updated.owner_id,
            shared=updated.shared,
            was_shared=was_shared,
            created=False,
            changed_fields=[c.field for c in changes],
            group_id=updated.group_id,
            was_group=was_group,
        ),
        aggregate_id=updated.id,
        aggregate_version=updated.version,
    )
    return (await _row_views(session, subject, [updated]))[0]


async def set_shares(  # noqa: PLR0913 - the dashboard, its version and the new list, explicit
    session: AsyncSession,
    subject: Subject,
    ref: str,
    *,
    expected_version: int,
    wanted: Sequence[shares.ShareSpec],
    source: Source,
) -> DashboardView:
    """Replace who the dashboard is shared with (REQ-DSH-027), with If-Match on the dashboard.

    Only those who may share (owner, `dashboards.share`, `dashboards.manage_defaults`); an edit
    share is not enough (403 `dashboard_not_shareable`). Every principal must exist (422). The
    old `shared` and `group_id` columns are kept in step (lane B's condition 8).
    """
    found = await get_dashboard(session, subject, ref)
    record = found.record
    if record is None:
        raise PermissionDenied(code="dashboard_not_editable")  # a built-in is never shared
    if record.version != expected_version:
        raise Conflict(
            code="version_conflict",
            params={"expected_version": expected_version, "current_version": record.version},
        )
    before = list(found.shares)
    shares.check_may_share(subject, record, before, wanted)
    await shares.validate(session, wanted, before)
    old, new = await shares.replace(session, record, before, wanted)
    if old == new:
        return found
    was_shared = bool(before)
    updated = await DashboardRepository(session).update(
        record.id,
        expected_version=expected_version,
        changes=shares.legacy_columns(wanted),
    )
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=updated.id,
        version=updated.version,
        kind="updated",
        changes=[Change("shares", old, new)],
        source=source,
    )
    await record_event(
        session,
        DashboardSaved(
            dashboard_id=updated.id,
            owner_id=updated.owner_id,
            shared=bool(wanted),
            was_shared=was_shared,
            created=False,
            changed_fields=["shares"],
            group_id=updated.group_id,
            was_group=record.group_id is not None,
        ),
        aggregate_id=updated.id,
        aggregate_version=updated.version,
    )
    return (await _row_views(session, subject, [updated]))[0]


# REQ-RPT-040: an added report's size on the 12-column grid (width, height).
WIDGET_SIZES: Mapping[str, tuple[int, int]] = {"s": (4, 4), "m": (6, 4), "l": (12, 6)}
_MAX_Y = 500  # Placement.y's limit


async def append_widget(  # noqa: PLR0913 - the dashboard, the widget's parts, explicit
    session: AsyncSession,
    subject: Subject,
    ref: str,
    *,
    report_ref: str,
    title: str,
    size: str,
    validate: Validator,
    source: Source,
) -> tuple[DashboardView, Widget]:
    """Add a report as a widget at the bottom of a dashboard (REQ-RPT-040 AC1).

    The same edit rule as a change (built-in dashboards are never changed). Only the new
    widget's report is checked for the saver: a shared dashboard may hold widgets this editor
    cannot open (another manager's private report), which a whole-body save would refuse, so
    adding never depends on them (lane A's review). No If-Match: the dashboard row is locked
    for the append, so two appends at once both land, one below the other, without a
    lost update; the version still moves and the history and event are a change's.
    """
    found = await _editable(session, subject, ref)
    record = await session.get(Dashboard, found.id, with_for_update=True, populate_existing=True)
    if record is None:
        raise NotFound(code="dashboard_not_found")
    body = DashboardBody.model_validate(record.body)
    width, height = WIDGET_SIZES[size]
    y = max((w.place.y + w.place.h for w in body.widgets), default=0)
    if len(body.widgets) >= MAX_WIDGETS or y > _MAX_Y:
        raise ValidationFailed(
            errors=[
                FieldError(
                    field="body.report_ref",
                    code="dashboard_full",
                    message_key="errors.field.dashboard_full",
                    params={"max": MAX_WIDGETS},
                )
            ]
        )
    widget = Widget(
        id=f"report-{uuid.uuid4().hex[:12]}",
        title=title.strip(),
        report_ref=report_ref,
        place=Placement(x=0, y=y, w=min(width, GRID_COLUMNS), h=height),
    )
    await _check_widget(session, subject, widget, "body", validate)
    grown = DashboardBody(widgets=[*body.widgets, widget], filters=body.filters)
    saved = await _save(
        session,
        subject,
        record,
        before=_snapshot(record),
        expected_version=record.version,
        columns={"body": grown.model_dump(mode="json", by_alias=True)},
        source=source,
    )
    return saved, widget


async def delete_dashboard(
    session: AsyncSession,
    subject: Subject,
    ref: str,
    *,
    expected_version: int,
    source: Source,
) -> None:
    """Delete a dashboard (soft); homes and favourites pointing at it fall back by themselves."""
    record = await _editable(session, subject, ref)
    deleted = await DashboardRepository(session).soft_delete(
        record.id, expected_version=expected_version
    )
    await session.execute(
        delete(DashboardRoleDefault).where(DashboardRoleDefault.dashboard_ref == str(record.id))
    )
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=record.id,
        version=deleted.version,
        kind="deleted",
        changes=[],
        source=source,
    )
    await record_event(
        session,
        DashboardDeleted(
            dashboard_id=record.id,
            owner_id=record.owner_id,
            shared=record.shared,
            group_id=record.group_id,
        ),
        aggregate_id=record.id,
        aggregate_version=deleted.version,
    )


# --- home and favourites (one row per person) --------------------------------------------------


async def _preference(session: AsyncSession, subject: Subject) -> DashboardPreference | None:
    return await session.scalar(
        select(DashboardPreference).where(DashboardPreference.user_id == subject.user_id)
    )


async def _role_home(session: AsyncSession, subject: Subject) -> str | None:
    """The home an admin set for one of the subject's roles (first by role key), if any."""
    rows = (
        await session.scalars(
            select(DashboardRoleDefault)
            .where(DashboardRoleDefault.role_key.in_(sorted(subject.role_keys)))
            .order_by(DashboardRoleDefault.role_key)
        )
    ).all()
    return rows[0].dashboard_ref if rows else None


def _builtin_role_home(subject: Subject) -> str:
    for key in ("tenant_admin", *sorted(subject.role_keys)):
        if key in subject.role_keys and key in ROLE_HOMES:
            return builtin_ref(ROLE_HOMES[key])
    return builtin_ref(FALLBACK_HOME)


@dataclass(frozen=True)
class Home:
    """Which dashboard the home page shows, and why (own choice or the role's)."""

    ref: str
    chosen: bool


async def home(
    session: AsyncSession, subject: Subject, reportable: Collection[str] | None = None
) -> Home:
    """The subject's home dashboard (REQ-DSH-002): their choice, the role's, else built-in."""
    _require(subject, VIEW)
    preference = await _preference(session, subject)
    for ref, chosen in (
        (preference.home_ref if preference else None, True),
        (await _role_home(session, subject), False),
    ):
        if ref is None:
            continue
        try:
            await get_dashboard(session, subject, ref, reportable)
        except NotFound:
            continue  # deleted, no longer shared, or over what they may not report on
        return Home(ref, chosen=chosen)
    return Home(_builtin_role_home(subject), chosen=False)


async def set_home(
    session: AsyncSession,
    subject: Subject,
    ref: str | None,
    reportable: Collection[str] | None = None,
) -> Home:
    """Choose a home dashboard the subject can see, or None to go back to the role's."""
    if ref is not None:
        await get_dashboard(session, subject, ref, reportable)
    await session.execute(
        insert(DashboardPreference)
        .values(tenant_id=subject.tenant_id, user_id=subject.user_id, home_ref=ref)
        .on_conflict_do_update(
            index_elements=["tenant_id", "user_id"],
            set_={"home_ref": ref, "updated_at": func.now()},
        )
    )
    return await home(session, subject, reportable)


async def favourites(session: AsyncSession, subject: Subject) -> list[str]:
    """The subject's starred dashboards, newest first."""
    preference = await _preference(session, subject)
    return list(preference.favourites) if preference else []


async def set_favourite(
    session: AsyncSession, subject: Subject, ref: str, *, starred: bool
) -> list[str]:
    """Star or unstar a dashboard the subject can see (REQ-DSH-005 AC1)."""
    await get_dashboard(session, subject, ref)
    current = [r for r in await favourites(session, subject) if r != ref]
    wanted = [ref, *current] if starred else current
    if len(wanted) > MAX_FAVOURITES:
        raise ValidationFailed(code="too_many_favourites", params={"max": MAX_FAVOURITES})
    await session.execute(
        insert(DashboardPreference)
        .values(tenant_id=subject.tenant_id, user_id=subject.user_id, favourites=wanted)
        .on_conflict_do_update(
            index_elements=["tenant_id", "user_id"],
            set_={"favourites": wanted, "updated_at": func.now()},
        )
    )
    return wanted


# --- role homes (admins) ------------------------------------------------------------------------


async def role_homes(session: AsyncSession, subject: Subject) -> dict[str, str]:
    """The homes admins set, by role key."""
    _require(subject, MANAGE_DEFAULTS)
    rows = (await session.scalars(select(DashboardRoleDefault))).all()
    return {r.role_key: r.dashboard_ref for r in rows}


async def set_role_home(
    session: AsyncSession, subject: Subject, role_key: str, ref: str | None
) -> None:
    """Set (or clear, None) a role's home: a built-in or shared dashboard (REQ-DSH-002)."""
    _require(subject, MANAGE_DEFAULTS)
    if not await role_names(session, [role_key]):
        raise NotFound(code="role_not_found")
    if ref is None:
        await session.execute(
            delete(DashboardRoleDefault).where(DashboardRoleDefault.role_key == role_key)
        )
    else:
        found = await get_dashboard(session, subject, ref)
        if not found.shared:
            raise ValidationFailed(
                errors=[
                    FieldError(
                        field="body.dashboard_ref",
                        code="dashboard_not_shared",
                        message_key="errors.field.dashboard_not_shared",
                    )
                ]
            )
        await session.execute(
            insert(DashboardRoleDefault)
            .values(tenant_id=subject.tenant_id, role_key=role_key, dashboard_ref=ref)
            .on_conflict_do_update(
                index_elements=["tenant_id", "role_key"],
                set_={"dashboard_ref": ref, "updated_at": func.now()},
            )
        )
    await record_event(
        session,
        DashboardHomeChanged(role_key=role_key),
        aggregate_id=role_key,
    )
