"""Automation over HTTP (WP-029; ADR-035). No logic here.

Business rules and routing rules per record type (`?record_type=incident`), routing settings,
auto-assignment per support group, technician availability, and a record's automation log.
Changes send If-Match, creates take an Idempotency-Key, every change is audited.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal, TypeVar

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission, require_signed_in
from app.core.database import TenantSession
from app.core.errors import NotFound, PermissionDenied, ProblemDetail
from app.modules.audit import AuditNote, audited
from app.modules.automation.domain.assignment import AssignMethod, Availability
from app.modules.automation.domain.rules import ActionMode, FieldKind, RuleEvent, RuleState
from app.modules.automation.domain.triggers import Relative, TriggerActionKind, TriggerEvent
from app.modules.automation.infra.models import (
    AssignmentSettings,
    AutomationTrigger,
    BusinessRule,
    RoutingRule,
    RoutingSettings,
    TransitionSetting,
)
from app.modules.automation.service import (
    assignment,
    business_rules,
    routing,
    run_log,
    sealed_fields,
    transitions,
    triggers,
)
from app.modules.automation.service.access import AREA_RIGHTS, may_manage, require_read
from app.modules.automation.service.assignment import shown_detail
from app.modules.automation.service.registry import offered_actions
from app.modules.automation.service.registry import record_type as registered_type
from app.modules.identity_access import Subject
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.listing import ListQuery, Page, list_query
from app.shared.api.ratelimit import rate_limit
from app.shared.history import source_of
from app.shared.history.config_api import (
    ConfigHistoryOut,
    ConfigVersionDetailOut,
    Mask,
    detail_out,
    history_out,
)

RESPONSES: dict[int | str, dict[str, Any]] = {
    401: {"model": ProblemDetail, "description": "Not signed in."},
    403: {"model": ProblemDetail, "description": "Missing permission."},
    404: {"model": ProblemDetail, "description": "No such rule, group or record."},
    409: {"model": ProblemDetail, "description": "Stale If-Match, or the order is out of date."},
    422: {"model": ProblemDetail, "description": "Problems by field (checked when saved)."},
}
RATE = [Depends(rate_limit("automation"))]
View = Annotated[Subject, Depends(require_permission("automation.view"))]
Manage = Annotated[Subject, Depends(require_permission("automation.manage"))]
# WP-048a S3 (REQ-RUL-031): a record type's own rules, routing, triggers and transitions open to
# `automation.manage` or that area's right; the service decides the area from the stored row.
# A record type's own set-up reads to `automation.view`, `automation.manage` or that type's right.
TypeReader = Annotated[
    Subject,
    Depends(require_permission("automation.view", "automation.manage", *AREA_RIGHTS.values())),
]
AreaManage = Annotated[
    Subject, Depends(require_permission("automation.manage", *AREA_RIGHTS.values()))
]
RecordType = Annotated[str, Query(min_length=1, max_length=30, description="e.g. incident")]

router = APIRouter(
    prefix="/automation", tags=["automation"], dependencies=RATE, responses=RESPONSES
)


# --- fields a rule can use ---------------------------------------------------------------------


class RuleFieldOut(BaseModel):
    """One field rules may test (and maybe set): the editor builds itself from these."""

    name: str = Field(description="e.g. priority, group_id, custom.floor, requester.vip")
    kind: FieldKind
    values: list[str] | None = Field(description="Allowed codes (code fields); null: any.")
    settable: bool
    derived: bool = Field(description="A fact about a related record (the requester's VIP).")


@router.get("/fields", summary="Fields rules may use for a record type")
async def list_fields(
    session: TenantSession, subject: TypeReader, record_type: RecordType
) -> list[RuleFieldOut]:
    """Standard and custom fields, with their operators' kind and allowed codes.

    Sealed or sensitive custom fields are left out: automation never names one (option A).
    """
    require_read(subject, record_type)
    fields = await business_rules.rule_fields(session, record_type)
    return [
        RuleFieldOut(
            name=name,
            kind=spec.kind,
            values=sorted(spec.values) if spec.values is not None else None,
            settable=spec.settable,
            derived=spec.derived,
        )
        for name, spec in sorted(fields.items())
        if not spec.sealed
    ]


class TriggerEventsOut(BaseModel):
    """The trigger events a record type offers (WP-053 S5d): the editor lists only these."""

    offered: list[TriggerEvent] = Field(description="In a stable order.")
    offered_actions: list[TriggerActionKind] = Field(
        description="The actions its triggers may take (WP-047a S4); any other is refused."
    )


@router.get("/trigger-events", summary="Trigger events a record type offers")
async def list_trigger_events(subject: TypeReader, record_type: RecordType) -> TriggerEventsOut:
    """A trigger naming another event is refused when saved and never runs."""
    require_read(subject, record_type)
    kind = registered_type(record_type)
    if kind is None:
        raise NotFound(code="unknown_record_type")
    return TriggerEventsOut(
        offered=sorted(kind.offered_events, key=lambda e: e.value),
        offered_actions=offered_actions(kind),
    )


# --- business rules ----------------------------------------------------------------------------


class RuleActionIO(BaseModel):
    """`set` a field (fill empty or overwrite), or `refuse` the save with a message."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["set", "refuse"]
    field: str | None = Field(default=None, max_length=80)
    value: Any = None
    mode: ActionMode = ActionMode.FILL_EMPTY
    message: dict[str, str] | None = Field(
        default=None, description="Refusal message per language (en required)."
    )


class RuleOut(BaseModel):
    """A business rule; `state` draft rules never run (REQ-RUL-029)."""

    id: uuid.UUID
    record_type: str
    name: str
    description: str | None
    events: list[RuleEvent]
    site_id: uuid.UUID | None
    conditions: dict[str, Any] | None = Field(description="Filter grammar plus change operators.")
    actions: list[RuleActionIO]
    stop_after: bool = Field(description="When it matches, later rules do not run.")
    position: int
    state: RuleState
    owner_id: uuid.UUID | None
    updated_at: datetime
    version: int


class RuleIn(BaseModel):
    """A new business rule (saved as a draft unless `state` says otherwise)."""

    model_config = ConfigDict(extra="forbid")

    record_type: str = Field(max_length=30)
    name: str = Field(max_length=400)
    description: str | None = Field(default=None, max_length=4000)
    events: list[RuleEvent] = Field(min_length=1)
    site_id: uuid.UUID | None = None
    conditions: dict[str, Any] | None = None
    actions: list[RuleActionIO] = Field(max_length=40)
    stop_after: bool = False
    state: RuleState = RuleState.DRAFT


class RulePatch(BaseModel):
    """What to change (only what is sent)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=400)
    description: str | None = Field(default=None, max_length=4000)
    events: list[RuleEvent] | None = None
    site_id: uuid.UUID | None = None
    conditions: dict[str, Any] | None = None
    actions: list[RuleActionIO] | None = Field(default=None, max_length=40)
    stop_after: bool | None = None
    state: RuleState | None = None


class OrderIn(BaseModel):
    """Every rule of the type, in the new order."""

    model_config = ConfigDict(extra="forbid")

    record_type: str = Field(max_length=30)
    ids: list[uuid.UUID] = Field(max_length=200)


Out = TypeVar("Out", bound=BaseModel)


def _masked(out: Out, hidden: frozenset[str], *action_fields: str) -> Out:
    """`out` with the values on `hidden` fields replaced by None (conditions and actions)."""
    if not hidden:
        return out
    data = out.model_dump()
    for name in ("conditions", *action_fields):
        data[name] = sealed_fields.masked(data.get(name), hidden)
    return type(out).model_validate(data)


def _rule_out(rule: BusinessRule) -> RuleOut:
    return RuleOut.model_validate(rule, from_attributes=True)


def _dump(body: BaseModel) -> dict[str, Any]:
    data = body.model_dump(mode="json", include=body.model_fields_set)
    if "actions" in data:
        data["actions"] = [
            {k: v for k, v in action.items() if v is not None or k == "value"}
            for action in data["actions"]
        ]
    for name in ("site_id",):
        if data.get(name) is not None:
            data[name] = uuid.UUID(str(data[name]))
    return data


@router.get("/rules", summary="Business rules of a record type, in order")
async def list_rules(
    session: TenantSession, subject: TypeReader, record_type: RecordType
) -> list[RuleOut]:
    """Drafts and disabled rules included (marked).

    Values on fields the reader may not see in clear, and on sealed fields, are masked.
    """
    require_read(subject, record_type)
    hidden = await sealed_fields.hidden_for(session, subject, record_type)
    return [
        _masked(_rule_out(r), hidden, "actions")
        for r in await business_rules.list_rules(session, record_type)
    ]


@router.post(
    "/rules",
    summary="Add a business rule",
    status_code=status.HTTP_201_CREATED,
    response_model=RuleOut,
    responses={201: {"model": RuleOut, "description": "Created (or replayed)."}},
)
async def create_rule(
    body: RuleIn,
    session: TenantSession,
    subject: AreaManage,
    idempotency: Idempotency,
    note: Annotated[AuditNote, audited("automation.rule_created", object_type="business_rule")],
) -> Response:
    """Checked against the record type when saved; last in the order."""
    note.skip = True

    async def operation() -> Created:
        rule = await business_rules.create_rule(
            session, _dump(body) | {"record_type": body.record_type}, author=subject
        )
        note.skip = False
        note.object_id = str(rule.id)
        out = _masked(
            _rule_out(rule),
            await sealed_fields.hidden_for(session, subject, rule.record_type),
            "actions",
        )
        return Created(out, {"ETag": f'"{rule.version}"'})

    return await idempotency.run(body, operation)


@router.patch(
    "/rules/{rule_id}",
    summary="Change a business rule",
    dependencies=[
        audited("automation.rule_changed", object_type="business_rule", object_param="rule_id")
    ],
)
async def update_rule(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    rule_id: uuid.UUID,
    body: RulePatch,
    version: ExpectedVersion,
    response: Response,
    session: TenantSession,
    subject: AreaManage,
) -> RuleOut:
    """Checked again as a whole; switching a draft on is a change like any other."""
    rule = await business_rules.update_rule(
        session, rule_id, _dump(body), expected_version=version, author=subject
    )
    set_etag(response, rule.version)
    # Never the value of a sealed or withheld field, even in the saved definition (lane B, #770).
    hidden = await sealed_fields.hidden_for(session, subject, rule.record_type)
    return _masked(_rule_out(rule), hidden, "actions")


@router.delete(
    "/rules/{rule_id}",
    summary="Remove a business rule",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        audited("automation.rule_deleted", object_type="business_rule", object_param="rule_id")
    ],
)
async def delete_rule(
    rule_id: uuid.UUID, version: ExpectedVersion, session: TenantSession, subject: AreaManage
) -> Response:
    """Records' history keeps naming it."""
    await business_rules.delete_rule(session, rule_id, expected_version=version, actor=subject)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _rule_mask(hidden: frozenset[str]) -> Mask:
    """A rule version's values as the reader sees the rule itself (sealed fields hidden)."""

    def mask(key: str, value: Any) -> Any:  # noqa: ANN401 - any JSON value
        if not hidden or key not in {"conditions", "actions"}:
            return value
        return sealed_fields.masked(value, hidden)

    return mask


@router.get("/rules/{rule_id}/history", summary="A business rule's versions, newest first")
async def rule_history(
    rule_id: uuid.UUID, session: TenantSession, subject: AreaManage
) -> ConfigHistoryOut:
    """Who changed it, when, and which parts (REQ-RUL-026)."""
    _, history = await business_rules.rule_versions(session, rule_id, reader=subject)
    return history_out(history)


@router.get(
    "/rules/{rule_id}/history/{version}", summary="A version of a business rule, against today's"
)
async def rule_history_version(
    rule_id: uuid.UUID, version: int, session: TenantSession, subject: AreaManage
) -> ConfigVersionDetailOut:
    """Its content, and each part where today's rule differs (REQ-RUL-026 AC1)."""
    rule, history = await business_rules.rule_versions(session, rule_id, reader=subject)
    hidden = await sealed_fields.hidden_for(session, subject, rule.record_type)
    return detail_out(
        history,
        version,
        current=business_rules.snapshot(rule),
        current_version=rule.version,
        mask=_rule_mask(hidden),
    )


@router.post(
    "/rules/{rule_id}/history/{version}/restore",
    summary="Bring back a version of a business rule",
)
async def restore_rule(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    rule_id: uuid.UUID,
    version: int,
    expected: ExpectedVersion,
    response: Response,
    session: TenantSession,
    subject: AreaManage,
    request: Request,
    note: Annotated[
        AuditNote,
        audited("automation.rule_restored", object_type="business_rule", object_param="rule_id"),
    ],
) -> RuleOut:
    """Checked as any change is today; If-Match on the rule (REQ-RUL-026 AC2)."""
    rule = await business_rules.restore_rule(
        session,
        rule_id,
        version,
        expected_version=expected,
        author=subject,
        source=source_of(request),
    )
    note.details = {"restored_version": version, "version": rule.version}
    set_etag(response, rule.version)
    hidden = await sealed_fields.hidden_for(session, subject, rule.record_type)
    return _masked(_rule_out(rule), hidden, "actions")


@router.put(
    "/rules-order",
    summary="Order the business rules of a record type",
    dependencies=[audited("automation.rules_reordered", object_type="business_rule")],
)
async def order_rules(body: OrderIn, session: TenantSession, subject: AreaManage) -> list[RuleOut]:
    """409 `order_out_of_date` if the list does not name every rule exactly once."""
    rules = await business_rules.reorder_rules(session, body.record_type, body.ids, actor=subject)
    # Masked as the list is: a reorder answers with every definition (lane B's #769 review).
    hidden = await sealed_fields.hidden_for(session, subject, body.record_type)
    return [_masked(_rule_out(r), hidden, "actions") for r in rules]


# --- routing ------------------------------------------------------------------------------------


class RoutingOut(BaseModel):
    """A routing rule: conditions → a group (REQ-ASG-001)."""

    id: uuid.UUID
    record_type: str
    name: str
    conditions: dict[str, Any] | None
    site_id: uuid.UUID | None
    group_id: uuid.UUID
    overwrite: bool = Field(description="Also replaces a group a person chose.")
    position: int
    state: RuleState
    version: int


class RoutingIn(BaseModel):
    """A new routing rule."""

    model_config = ConfigDict(extra="forbid")

    record_type: str = Field(max_length=30)
    name: str = Field(max_length=400)
    conditions: dict[str, Any] | None = None
    site_id: uuid.UUID | None = None
    group_id: uuid.UUID
    overwrite: bool = False
    state: RuleState = RuleState.DRAFT


class RoutingPatch(BaseModel):
    """What to change."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=400)
    conditions: dict[str, Any] | None = None
    site_id: uuid.UUID | None = None
    group_id: uuid.UUID | None = None
    overwrite: bool | None = None
    state: RuleState | None = None


class RoutingSettingsOut(BaseModel):
    """The fallback group (none until an admin picks one, D-097) and the category switch."""

    record_type: str
    fallback_group_id: uuid.UUID | None
    use_category_group: bool
    version: int


class RoutingSettingsIn(BaseModel):
    """Change the routing settings."""

    model_config = ConfigDict(extra="forbid")

    fallback_group_id: uuid.UUID | None = None
    use_category_group: bool | None = None


def _routing_out(rule: RoutingRule) -> RoutingOut:
    return RoutingOut.model_validate(rule, from_attributes=True)


def _routing_values(body: BaseModel) -> dict[str, Any]:
    return body.model_dump(include=body.model_fields_set)


@router.get("/routing", summary="Routing rules of a record type, in order")
async def list_routing(
    session: TenantSession, subject: TypeReader, record_type: RecordType
) -> list[RoutingOut]:
    """Drafts and disabled ones included; values on hidden or sealed fields masked."""
    require_read(subject, record_type)
    hidden = await sealed_fields.hidden_for(session, subject, record_type)
    return [
        _masked(_routing_out(r), hidden) for r in await routing.list_routing(session, record_type)
    ]


@router.post(
    "/routing",
    summary="Add a routing rule",
    status_code=status.HTTP_201_CREATED,
    response_model=RoutingOut,
    responses={201: {"model": RoutingOut, "description": "Created (or replayed)."}},
)
async def create_routing(
    body: RoutingIn,
    session: TenantSession,
    subject: AreaManage,
    idempotency: Idempotency,
    note: Annotated[AuditNote, audited("automation.routing_created", object_type="routing_rule")],
) -> Response:
    """Last in the order."""
    note.skip = True

    async def operation() -> Created:
        rule = await routing.create_routing(
            session, _routing_values(body) | {"record_type": body.record_type}, author=subject
        )
        note.skip = False
        note.object_id = str(rule.id)
        out = _masked(
            _routing_out(rule), await sealed_fields.hidden_for(session, subject, rule.record_type)
        )
        return Created(out, {"ETag": f'"{rule.version}"'})

    return await idempotency.run(body, operation)


@router.patch(
    "/routing/{rule_id}",
    summary="Change a routing rule",
    dependencies=[
        audited("automation.routing_changed", object_type="routing_rule", object_param="rule_id")
    ],
)
async def update_routing(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    rule_id: uuid.UUID,
    body: RoutingPatch,
    version: ExpectedVersion,
    response: Response,
    session: TenantSession,
    subject: AreaManage,
) -> RoutingOut:
    """Checked again as a whole."""
    rule = await routing.update_routing(
        session, rule_id, _routing_values(body), expected_version=version, author=subject
    )
    set_etag(response, rule.version)
    hidden = await sealed_fields.hidden_for(session, subject, rule.record_type)
    return _masked(_routing_out(rule), hidden)


@router.delete(
    "/routing/{rule_id}",
    summary="Remove a routing rule",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        audited("automation.routing_deleted", object_type="routing_rule", object_param="rule_id")
    ],
)
async def delete_routing(
    rule_id: uuid.UUID, version: ExpectedVersion, session: TenantSession, subject: AreaManage
) -> Response:
    """Records' history keeps naming it."""
    await routing.delete_routing(session, rule_id, expected_version=version, actor=subject)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/routing/{rule_id}/history", summary="A routing rule's versions, newest first")
async def routing_history(
    rule_id: uuid.UUID, session: TenantSession, subject: AreaManage
) -> ConfigHistoryOut:
    """Who changed it, when, and which parts (REQ-RUL-026)."""
    _, history = await routing.routing_versions(session, rule_id, reader=subject)
    return history_out(history)


@router.get(
    "/routing/{rule_id}/history/{version}",
    summary="A version of a routing rule, against today's",
)
async def routing_history_version(
    rule_id: uuid.UUID, version: int, session: TenantSession, subject: AreaManage
) -> ConfigVersionDetailOut:
    """Its content, and each part where today's rule differs (REQ-RUL-026 AC1)."""
    rule, history = await routing.routing_versions(session, rule_id, reader=subject)
    hidden = await sealed_fields.hidden_for(session, subject, rule.record_type)
    return detail_out(
        history,
        version,
        current=routing.snapshot(rule),
        current_version=rule.version,
        mask=_rule_mask(hidden),
    )


@router.post(
    "/routing/{rule_id}/history/{version}/restore",
    summary="Bring back a version of a routing rule",
)
async def restore_routing(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    rule_id: uuid.UUID,
    version: int,
    expected: ExpectedVersion,
    response: Response,
    session: TenantSession,
    subject: AreaManage,
    request: Request,
    note: Annotated[
        AuditNote,
        audited("automation.routing_restored", object_type="routing_rule", object_param="rule_id"),
    ],
) -> RoutingOut:
    """Checked as any change is today; If-Match on the rule (REQ-RUL-026 AC2)."""
    rule = await routing.restore_routing(
        session,
        rule_id,
        version,
        expected_version=expected,
        author=subject,
        source=source_of(request),
    )
    note.details = {"restored_version": version, "version": rule.version}
    set_etag(response, rule.version)
    hidden = await sealed_fields.hidden_for(session, subject, rule.record_type)
    return _masked(_routing_out(rule), hidden)


@router.put(
    "/routing-order",
    summary="Order the routing rules of a record type",
    dependencies=[audited("automation.routing_reordered", object_type="routing_rule")],
)
async def order_routing(
    body: OrderIn, session: TenantSession, subject: AreaManage
) -> list[RoutingOut]:
    """409 `order_out_of_date` if the list does not name every rule exactly once."""
    rules = await routing.reorder_routing(session, body.record_type, body.ids, actor=subject)
    hidden = await sealed_fields.hidden_for(session, subject, body.record_type)  # as the list
    return [_masked(_routing_out(r), hidden) for r in rules]


def _settings_out(settings: RoutingSettings) -> RoutingSettingsOut:
    return RoutingSettingsOut.model_validate(settings, from_attributes=True)


@router.get("/routing-settings", summary="Routing settings of a record type")
async def get_routing_settings(
    response: Response, session: TenantSession, subject: TypeReader, record_type: RecordType
) -> RoutingSettingsOut:
    """Created with the defaults on first read."""
    require_read(subject, record_type)
    settings = await routing.routing_settings(session, record_type)
    set_etag(response, settings.version)
    return _settings_out(settings)


@router.put(
    "/routing-settings",
    summary="Change the routing settings of a record type",
    dependencies=[audited("automation.routing_settings_changed", object_type="routing_settings")],
)
async def put_routing_settings(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    body: RoutingSettingsIn,
    version: ExpectedVersion,
    response: Response,
    session: TenantSession,
    subject: Manage,
    record_type: RecordType,
) -> RoutingSettingsOut:
    """The fallback group must be an active group (cross-area: `automation.manage` only)."""
    settings = await routing.save_routing_settings(
        session, record_type, _routing_values(body), expected_version=version, actor=subject
    )
    set_etag(response, settings.version)
    return _settings_out(settings)


# --- auto-assignment and availability ----------------------------------------------------------


class AssignmentSettingsOut(BaseModel):
    """A group's auto-assignment (off by default, D-097). Version 0: never set up."""

    group_id: uuid.UUID
    enabled: bool
    method: AssignMethod
    record_types: list[str] = Field(description="Empty: every record type.")
    on_create: bool
    on_move: bool = Field(description="Also when a record is moved to the group.")
    unassigned_only: bool
    count_paused: bool = Field(description="Paused records count as load.")
    load_cap: int | None = Field(description="Most open records per technician; none: no cap.")
    version: int


class AssignmentSettingsIn(BaseModel):
    """Switch auto-assignment on or off and set it up."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool | None = None
    method: AssignMethod | None = None
    record_types: list[str] | None = Field(default=None, max_length=10)
    on_create: bool | None = None
    on_move: bool | None = None
    unassigned_only: bool | None = None
    count_paused: bool | None = None
    load_cap: int | None = None


def _assignment_out(group_id: uuid.UUID, row: AssignmentSettings | None) -> AssignmentSettingsOut:
    if row is None:
        return AssignmentSettingsOut(
            group_id=group_id,
            enabled=False,
            method=AssignMethod.ROUND_ROBIN,
            record_types=[],
            on_create=True,
            on_move=True,
            unassigned_only=True,
            count_paused=False,
            load_cap=None,
            version=0,
        )
    return AssignmentSettingsOut.model_validate(row, from_attributes=True)


@router.get("/groups/{group_id}/assignment", summary="A group's auto-assignment")
async def get_assignment(
    group_id: uuid.UUID, response: Response, session: TenantSession, subject: View
) -> AssignmentSettingsOut:
    """The defaults (off, round robin) until set up."""
    del subject
    out = _assignment_out(group_id, await assignment.group_settings(session, group_id))
    set_etag(response, out.version)
    return out


@router.put(
    "/groups/{group_id}/assignment",
    summary="Set up a group's auto-assignment",
    dependencies=[
        audited(
            "automation.assignment_changed", object_type="support_group", object_param="group_id"
        )
    ],
)
async def put_assignment(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    group_id: uuid.UUID,
    body: AssignmentSettingsIn,
    version: ExpectedVersion,
    response: Response,
    session: TenantSession,
    subject: Manage,
) -> AssignmentSettingsOut:
    """If-Match "0" for the first set-up (cross-area: `automation.manage` only)."""
    values = {
        k: (v.value if hasattr(v, "value") else v)
        for k, v in body.model_dump(include=body.model_fields_set).items()
    }
    row = await assignment.save_group_settings(
        session, group_id, values, expected_version=version, actor=subject
    )
    set_etag(response, row.version)
    return _assignment_out(group_id, row)


class AvailabilityOut(BaseModel):
    """Someone's state (REQ-ASG-006): Away is never auto-assigned. Who set it, and when."""

    user_id: uuid.UUID
    state: Availability
    changed_at: datetime | None = None
    changed_by: str | None = Field(default=None, description="Display name of who set it.")


class AvailabilityChangeOut(BaseModel):
    """One availability change: the state set, by whom, when."""

    state: Availability
    changed_at: datetime | None
    changed_by: str | None


class AvailabilityIn(BaseModel):
    """Set Available or Away."""

    model_config = ConfigDict(extra="forbid")

    state: Availability


SignedIn = Annotated[Subject, Depends(require_signed_in())]


def _availability_out(user_id: uuid.UUID, found: assignment.AvailabilityState) -> AvailabilityOut:
    return AvailabilityOut(
        user_id=user_id,
        state=found.state,
        changed_at=found.changed_at,
        changed_by=found.changed_by,
    )


@router.get("/availability", summary="Availability of technicians")
async def get_availability(
    session: TenantSession,
    subject: SignedIn,
    user_ids: Annotated[list[uuid.UUID], Query(max_length=200)],
) -> list[AvailabilityOut]:
    """Anyone signed in may see who is available (the assign picker shows it)."""
    del subject
    found = await assignment.availability_states(session, user_ids)
    return [_availability_out(u, s) for u, s in found.items()]


@router.put(
    "/availability/{user_id}",
    summary="Set a technician Available or Away",
    dependencies=[
        audited("automation.availability_changed", object_type="user", object_param="user_id")
    ],
)
async def put_availability(
    user_id: uuid.UUID,
    body: AvailabilityIn,
    request: Request,
    session: TenantSession,
    subject: SignedIn,
) -> AvailabilityOut:
    """Yourself always; a member of your group as its lead; anyone with `users.manage`."""
    if not await assignment.may_set_availability(
        session, subject, user_id, manages_people=subject.holds("users.manage")
    ):
        if subject.holds("groups.manage_own"):  # a team lead, not one of its groups (D-152)
            raise PermissionDenied(code="group_not_led")
        raise PermissionDenied(params={"permission": "users.manage"})
    await assignment.set_availability(session, user_id, body.state, source_of(request))
    found = await assignment.availability_states(session, [user_id])
    return _availability_out(user_id, found[user_id])


@router.get("/availability/{user_id}/history", summary="Availability changes of one person")
async def get_availability_history(
    user_id: uuid.UUID, session: TenantSession, subject: SignedIn
) -> list[AvailabilityChangeOut]:
    """Newest first: who set them Available or Away, and when (yourself, leads, admins)."""
    del subject
    return [
        AvailabilityChangeOut(state=c.state, changed_at=c.changed_at, changed_by=c.changed_by)
        for c in await assignment.availability_history(session, user_id)
    ]


# --- the run log --------------------------------------------------------------------------------


class RunOut(BaseModel):
    """One automation step on one record (names, codes and loads, never record values)."""

    id: uuid.UUID
    kind: str
    automation_id: uuid.UUID | None
    automation_name: str | None
    outcome: str
    detail: dict[str, Any]
    occurred_at: datetime


def _run_out(row: Any, subject: Subject) -> RunOut:  # noqa: ANN401 - an AutomationRun row
    """A run as this reader sees it: who assignment considered only for automation admins."""
    out = RunOut.model_validate(row, from_attributes=True)
    out.detail = shown_detail(out.detail, considered=may_manage(subject, row.record_type))
    return out


@router.get("/runs", summary="Automation log of one record")
async def list_runs(
    session: TenantSession,
    subject: View,
    record_id: Annotated[uuid.UUID, Query()],
) -> list[RunOut]:
    """The latest 200 steps, newest first (kept 30 days)."""
    rows = await business_rules.record_runs(session, record_id)
    return [_run_out(r, subject) for r in rows]


class RunPage(Page[RunOut]):
    """One page of the tenant-wide run log."""


RunLogQuery = Annotated[ListQuery, Depends(list_query(run_log.RUN_FIELDS))]
# REQ-RUL-027 AC2: the log reads to `automation.view`, `automation.manage` or an area's right
# (that area's runs only).
LogReader = Annotated[
    Subject,
    Depends(require_permission("automation.view", "automation.manage", *AREA_RIGHTS.values())),
]


@router.get("/run-log", summary="The automation run log, filtered")
async def run_log_page(session: TenantSession, subject: LogReader, query: RunLogQuery) -> RunPage:
    """Newest first (kept 30 days): one rule, a kind, an outcome ("failed"), a type, a time.

    Rows of the record types the reader may see only (an area right: its own type).
    """
    page = await run_log.list_runs(session, subject, query)
    return RunPage(
        items=[_run_out(r, subject) for r in page.rows],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
        estimated_total=page.estimated_total,
    )


# --- triggers (WP-029 part 2) ------------------------------------------------------------------


class ApprovalApproversIO(BaseModel):
    """Who an approval asks: named people, groups (each member) and the record's roles."""

    model_config = ConfigDict(extra="forbid")

    user_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)
    group_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)
    roles: list[str] = Field(default_factory=list, max_length=20)


class TriggerActionIO(BaseModel):
    """A trigger's action: `set` a field, add a private `note`, `start_workflow` or ask.

    `set` fills empty or overwrites and `note` is private (REQ-RUL-010); `start_workflow`
    starts a workflow on the record and is a trigger's only (WP-048b).
    """

    model_config = ConfigDict(extra="forbid")

    kind: Literal["set", "note", "start_workflow", "start_approval"]
    field: str | None = Field(default=None, max_length=80)
    value: Any = None
    mode: ActionMode = ActionMode.FILL_EMPTY
    text: str | None = Field(default=None, max_length=10000, description="The note (note only).")
    workflow_id: uuid.UUID | None = Field(
        default=None, description="The workflow to start (start_workflow only)."
    )
    # WP-047a S4 (REQ-SR-044): an ad hoc ask of named approvers (start_approval only).
    approvers: ApprovalApproversIO | None = Field(
        default=None, description="Who is asked (start_approval only): people, groups, roles."
    )
    rule: Literal["any", "all", "majority"] | None = Field(
        default=None, description="How they decide (start_approval only); any by default."
    )


class TriggerOut(BaseModel):
    """A trigger: runs after a change is committed, from its event (REQ-RUL-009)."""

    id: uuid.UUID
    record_type: str
    name: str
    description: str | None
    events: list[TriggerEvent]
    site_id: uuid.UUID | None
    conditions: dict[str, Any] | None
    actions: list[TriggerActionIO]
    fire_on_own_change: bool = Field(
        description="Also runs on the change its own action made (loop guard still applies)."
    )
    position: int
    state: RuleState
    owner_id: uuid.UUID | None
    updated_at: datetime
    version: int


class TriggerIn(BaseModel):
    """A new trigger (a draft unless `state` says otherwise)."""

    model_config = ConfigDict(extra="forbid")

    record_type: str = Field(max_length=30)
    name: str = Field(max_length=400)
    description: str | None = Field(default=None, max_length=4000)
    events: list[TriggerEvent] = Field(min_length=1)
    site_id: uuid.UUID | None = None
    conditions: dict[str, Any] | None = None
    actions: list[TriggerActionIO] = Field(max_length=40)
    fire_on_own_change: bool = False
    state: RuleState = RuleState.DRAFT


class TriggerPatch(BaseModel):
    """What to change (only what is sent)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=400)
    description: str | None = Field(default=None, max_length=4000)
    events: list[TriggerEvent] | None = None
    site_id: uuid.UUID | None = None
    conditions: dict[str, Any] | None = None
    actions: list[TriggerActionIO] | None = Field(default=None, max_length=40)
    fire_on_own_change: bool | None = None
    state: RuleState | None = None


def _trigger_out(trigger: AutomationTrigger) -> TriggerOut:
    return TriggerOut.model_validate(trigger, from_attributes=True)


@router.get("/triggers", summary="Triggers of a record type, in order")
async def list_triggers(
    session: TenantSession, subject: TypeReader, record_type: RecordType
) -> list[TriggerOut]:
    """Drafts and disabled triggers included (marked); values on hidden or sealed fields masked."""
    require_read(subject, record_type)
    hidden = await sealed_fields.hidden_for(session, subject, record_type)
    return [
        _masked(_trigger_out(t), hidden, "actions")
        for t in await triggers.list_triggers(session, record_type)
    ]


@router.post(
    "/triggers",
    summary="Add a trigger",
    status_code=status.HTTP_201_CREATED,
    response_model=TriggerOut,
    responses={201: {"model": TriggerOut, "description": "Created (or replayed)."}},
)
async def create_trigger(
    body: TriggerIn,
    session: TenantSession,
    subject: AreaManage,
    idempotency: Idempotency,
    note: Annotated[AuditNote, audited("automation.trigger_created", object_type="trigger")],
) -> Response:
    """Checked against the record type when saved; last in the order."""
    note.skip = True

    async def operation() -> Created:
        trigger = await triggers.create_trigger(
            session, _dump(body) | {"record_type": body.record_type}, author=subject
        )
        note.skip = False
        note.object_id = str(trigger.id)
        out = _masked(
            _trigger_out(trigger),
            await sealed_fields.hidden_for(session, subject, trigger.record_type),
            "actions",
        )
        return Created(out, {"ETag": f'"{trigger.version}"'})

    return await idempotency.run(body, operation)


@router.patch(
    "/triggers/{trigger_id}",
    summary="Change a trigger",
    dependencies=[
        audited("automation.trigger_changed", object_type="trigger", object_param="trigger_id")
    ],
)
async def update_trigger(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    trigger_id: uuid.UUID,
    body: TriggerPatch,
    version: ExpectedVersion,
    response: Response,
    session: TenantSession,
    subject: AreaManage,
) -> TriggerOut:
    """Checked again as a whole."""
    trigger = await triggers.update_trigger(
        session, trigger_id, _dump(body), expected_version=version, author=subject
    )
    set_etag(response, trigger.version)
    hidden = await sealed_fields.hidden_for(session, subject, trigger.record_type)
    return _masked(_trigger_out(trigger), hidden, "actions")


@router.delete(
    "/triggers/{trigger_id}",
    summary="Remove a trigger",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        audited("automation.trigger_deleted", object_type="trigger", object_param="trigger_id")
    ],
)
async def delete_trigger(
    trigger_id: uuid.UUID, version: ExpectedVersion, session: TenantSession, subject: AreaManage
) -> Response:
    """Records' history and the log keep naming it."""
    await triggers.delete_trigger(session, trigger_id, expected_version=version, actor=subject)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/triggers/{trigger_id}/history", summary="A trigger's versions, newest first")
async def trigger_history(
    trigger_id: uuid.UUID, session: TenantSession, subject: AreaManage
) -> ConfigHistoryOut:
    """Who changed it, when, and which parts (REQ-RUL-026)."""
    _, history = await triggers.trigger_versions(session, trigger_id, reader=subject)
    return history_out(history)


@router.get(
    "/triggers/{trigger_id}/history/{version}", summary="A version of a trigger, against today's"
)
async def trigger_history_version(
    trigger_id: uuid.UUID, version: int, session: TenantSession, subject: AreaManage
) -> ConfigVersionDetailOut:
    """Its content, and each part where today's trigger differs (REQ-RUL-026 AC1)."""
    trigger, history = await triggers.trigger_versions(session, trigger_id, reader=subject)
    hidden = await sealed_fields.hidden_for(session, subject, trigger.record_type)
    return detail_out(
        history,
        version,
        current=triggers.snapshot(trigger),
        current_version=trigger.version,
        mask=_rule_mask(hidden),
    )


@router.post(
    "/triggers/{trigger_id}/history/{version}/restore", summary="Bring back a version of a trigger"
)
async def restore_trigger(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    trigger_id: uuid.UUID,
    version: int,
    expected: ExpectedVersion,
    response: Response,
    session: TenantSession,
    subject: AreaManage,
    request: Request,
    note: Annotated[
        AuditNote,
        audited("automation.trigger_restored", object_type="trigger", object_param="trigger_id"),
    ],
) -> TriggerOut:
    """Checked as any change is today; If-Match on the trigger (REQ-RUL-026 AC2)."""
    trigger = await triggers.restore_trigger(
        session,
        trigger_id,
        version,
        expected_version=expected,
        author=subject,
        source=source_of(request),
    )
    note.details = {"restored_version": version, "version": trigger.version}
    set_etag(response, trigger.version)
    hidden = await sealed_fields.hidden_for(session, subject, trigger.record_type)
    return _masked(_trigger_out(trigger), hidden, "actions")


@router.put(
    "/triggers-order",
    summary="Order the triggers of a record type",
    dependencies=[audited("automation.triggers_reordered", object_type="trigger")],
)
async def order_triggers(
    body: OrderIn, session: TenantSession, subject: AreaManage
) -> list[TriggerOut]:
    """409 `order_out_of_date` if the list does not name every trigger exactly once."""
    ordered = await triggers.reorder_triggers(session, body.record_type, body.ids, actor=subject)
    hidden = await sealed_fields.hidden_for(session, subject, body.record_type)  # as the list
    return [_masked(_trigger_out(t), hidden, "actions") for t in ordered]


class LoopStopOut(BaseModel):
    """A loop the guard stopped (REQ-RUL-028), for the admins' banner and log."""

    id: uuid.UUID
    record_type: str
    record_id: uuid.UUID
    cap: str = Field(description="chain_depth or per_minute")
    triggers: list[str]
    occurred_at: datetime


@router.get("/loop-stops", summary="Loops the guard stopped in the last 24 hours")
async def list_loop_stops(session: TenantSession, subject: View) -> list[LoopStopOut]:
    """Newest first, at most 50: the admins' banner until notifications arrive (WP-023)."""
    del subject
    return [
        LoopStopOut(
            id=row.id,
            record_type=row.record_type,
            record_id=row.record_id,
            cap=row.outcome,
            triggers=list((row.detail or {}).get("triggers", [])),
            occurred_at=row.occurred_at,
        )
        for row in await triggers.recent_loop_stops(session)
    ]


# --- transition settings (WP-029 part 2) --------------------------------------------------------


class TransitionSettingsOut(BaseModel):
    """Who may run a life-cycle action, when it is offered, its confirmation and "after"."""

    record_type: str
    action: str
    roles: list[str]
    group_ids: list[uuid.UUID]
    relatives: list[Relative]
    conditions: dict[str, Any] | None
    confirmation: dict[str, str] | None
    after_actions: list[TriggerActionIO]
    version: int = Field(description="0: no settings yet (permission only).")


class TransitionSettingsIn(BaseModel):
    """The whole settings of one action (empty lists: anyone with the permission)."""

    model_config = ConfigDict(extra="forbid")

    roles: list[str] = Field(default_factory=list, max_length=100)
    group_ids: list[uuid.UUID] = Field(default_factory=list, max_length=100)
    relatives: list[Relative] = Field(default_factory=list, max_length=10)
    conditions: dict[str, Any] | None = None
    confirmation: dict[str, str] | None = None
    after_actions: list[TriggerActionIO] = Field(default_factory=list, max_length=40)


def _transition_out(row: TransitionSetting) -> TransitionSettingsOut:
    return TransitionSettingsOut.model_validate(row, from_attributes=True)


@router.get("/transitions", summary="Transition settings of a record type")
async def list_transitions(
    session: TenantSession, subject: TypeReader, record_type: RecordType
) -> list[TransitionSettingsOut]:
    """Only actions that have settings; values on hidden or sealed fields masked."""
    require_read(subject, record_type)
    hidden = await sealed_fields.hidden_for(session, subject, record_type)
    return [
        _masked(_transition_out(r), hidden, "after_actions")
        for r in await transitions.list_settings(session, record_type)
    ]


@router.put(
    "/transitions/{action}",
    summary="Save one action's transition settings",
    dependencies=[
        audited("automation.transition_saved", object_type="transition", object_param="action")
    ],
)
async def save_transition(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    action: Annotated[str, Path(max_length=40)],
    body: TransitionSettingsIn,
    version: ExpectedVersion,
    response: Response,
    session: TenantSession,
    subject: AreaManage,
    record_type: RecordType,
) -> TransitionSettingsOut:
    """If-Match "0" the first time. 404 `transition_not_found` for an unknown action."""
    data = body.model_dump(mode="json")
    data["after_actions"] = [
        {k: v for k, v in a.items() if v is not None or k == "value"} for a in data["after_actions"]
    ]
    row = await transitions.save_setting(
        session, record_type, action, data, expected_version=version, actor=subject
    )
    set_etag(response, row.version)
    hidden = await sealed_fields.hidden_for(session, subject, record_type)
    return _masked(_transition_out(row), hidden, "after_actions")


@router.delete(
    "/transitions/{action}",
    summary="Back to permission only for one action",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        audited("automation.transition_reset", object_type="transition", object_param="action")
    ],
)
async def reset_transition(
    action: str,
    version: ExpectedVersion,
    session: TenantSession,
    subject: AreaManage,
    record_type: RecordType,
) -> Response:
    """Removes the settings; the action is again offered to everyone permitted."""
    await transitions.reset_setting(
        session, record_type, action, expected_version=version, actor=subject
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
