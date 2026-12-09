"""Configuration items linked to a record (WP-053 S5; REQ-CMDB-019): list, link and unlink.

    GET    /{record_id}/cis              the record's CIs, as the reader may see them
    POST   /{record_id}/cis              link CIs (Idempotency-Key)
    DELETE /{record_id}/cis/{link_id}    unlink one (If-Match on the link)

For incidents, service requests, problems, changes and releases. A CI that was removed, or that
the reader may not see, is listed marked (`gone` / `hidden`) without its ID label or name (lane
B's `cmdb.ci_refs`).
"""

import time
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal, cast

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.entitlements import requires_feature
from app.modules import cmdb
from app.modules.identity_access import Subject
from app.modules.licensing import Feature
from app.modules.work_items.domain.types import WorkItemType, WorkItemTypeCode
from app.modules.work_items.infra.models import WorkItemCi
from app.modules.work_items.service import ci_links as service
from app.shared.api.concurrency import ExpectedVersion
from app.shared.api.idempotency import Created, Idempotency
from app.shared.history import source_of

CONFLICT_409: dict[int | str, dict[str, object]] = {
    409: {"description": "Someone changed the link meanwhile (RFC 9457 problem)."}
}


class WorkItemCiOut(BaseModel):
    """One linked CI; never more than the reader may see of it."""

    id: uuid.UUID = Field(description="The link (for unlinking).")
    ci_id: uuid.UUID
    display_id: str | None = Field(description="CI-12; none when gone or hidden.")
    name: str | None = Field(description="None when gone or hidden.")
    type_label_key: str | None = Field(description="A built-in type's label key.")
    type_names: dict[str, str] = Field(description="A tenant's own type, its name per language.")
    state_category: str | None = Field(description="The state's category code.")
    gone: bool = Field(description="The CI was removed.")
    hidden: bool = Field(description="You may not see this CI.")
    at_creation: bool = Field(description="Linked as the record was raised.")
    source: str = Field(description="How it was linked: ui, api, portal, system.")
    version: int
    created_at: datetime

    @classmethod
    def of(cls, row: WorkItemCi, ref: cmdb.CiRef) -> "WorkItemCiOut":
        """The link with the CI as the reader may see it."""
        return cls(
            id=row.id,
            ci_id=row.ci_id,
            display_id=ref.display_id,
            name=ref.name,
            type_label_key=ref.type_label_key,
            type_names=dict(ref.type_names),
            state_category=ref.state_category,
            gone=ref.gone,
            hidden=ref.hidden,
            at_creation=row.at_creation,
            source=row.source,
            version=row.version,
            created_at=row.created_at,
        )


class WorkItemCisOut(BaseModel):
    """A record's linked CIs, in the order they were linked."""

    items: list[WorkItemCiOut]


ImpactWay = Literal["down", "up", "both"]
IMPACT_DEADLINE_SECONDS = 5.0  # lane B: a large graph answers partial (`truncated`), never hangs


class ChangeImpactCiOut(BaseModel):
    """An affected CI as the reader may see it; a hidden one is a placeholder (key only)."""

    key: str = Field(description="The CI's ID, or a placeholder key valid in this answer only.")
    depth: int
    via: str | None = Field(description="The key it was reached from; null for a change's CI.")
    visible: bool
    display_id: str | None = None
    name: str | None = None
    type_label_key: str | None = None
    type_names: dict[str, str] = Field(default_factory=dict)


class ChangeImpactServiceOut(BaseModel):
    """An affected business service the reader may see."""

    id: uuid.UUID
    name: str


class ImpactRecordOut(BaseModel):
    """An open incident or change on a CI in the view, which the reader may see (REQ-PRB-007)."""

    ci_key: str = Field(description="The CI it is linked to (a key in `starts` or `cis`).")
    id: uuid.UUID
    display_id: str
    type: Literal["incident", "change"]
    subject: str
    status: str = Field(description="A status code of the record's type.")


class ChangeImpactOut(BaseModel):
    """What the change's CIs reach (REQ-CHG-082 AC1, AC2), through cmdb's one impact service.

    `restricted`: affected CIs the reader may not see (placeholders above). `affected_users`:
    the people the affected services reach (of the services the reader can see when
    `affected_users_partial`); null with `affected_users_reason` when none has subscribers.
    `truncated`: the walk was cut (its CI cap or the time limit).
    """

    direction: ImpactWay
    depth: int
    starts: list[ChangeImpactCiOut]
    cis: list[ChangeImpactCiOut]
    services: list[ChangeImpactServiceOut]
    restricted: int
    affected_users: int | None
    affected_users_partial: bool = False
    affected_users_reason: str | None
    truncated: bool
    as_of: datetime
    # REQ-PRB-007 AC2 (and a change's): open incidents and changes on the CIs the reader can see.
    records: list[ImpactRecordOut]
    records_more: bool = Field(description="Over 50 of a type: some are not listed.")


def _impact_ci(item: cmdb.ImpactCi) -> ChangeImpactCiOut:
    info = item.info
    return ChangeImpactCiOut(
        key=item.key,
        depth=item.depth,
        via=item.via,
        visible=info.visible,
        display_id=info.display_id,
        name=info.name,
        type_label_key=info.type_label_key,
        type_names=dict(info.type_names),
    )


class WorkItemCisIn(BaseModel):
    """CIs to link; ones already linked are left as they are."""

    model_config = ConfigDict(extra="forbid")
    ci_ids: list[uuid.UUID] = Field(min_length=1, max_length=service.MAX_LINKS)


def add_ci_routes(router: APIRouter, wtype: WorkItemType) -> None:
    """The record's CIs (and, for a change, their impact)."""
    View = Annotated[Subject, Depends(require_permission(wtype.permission("view")))]  # noqa: N806 - type alias
    # REQ-CHG-082 for changes; REQ-PRB-007 for problems: the same walk from the record's CIs.
    if wtype.code in {WorkItemTypeCode.CHANGE, WorkItemTypeCode.PROBLEM}:
        _add_impact_route(router, wtype)

    @router.get("/{record_id}/cis", summary="CIs linked to a record")
    async def list_cis(
        record_id: uuid.UUID, session: TenantSession, subject: View
    ) -> WorkItemCisOut:
        """In the order they were linked; removed or hidden CIs marked, never named."""
        found = await service.linked(session, subject, wtype, record_id)
        return WorkItemCisOut(items=[WorkItemCiOut.of(row, ref) for row, ref in found])

    @router.post(
        "/{record_id}/cis",
        summary="Link CIs to a record",
        status_code=status.HTTP_201_CREATED,
        response_model=WorkItemCisOut,
        # The route's own licence check (lane C's #619 Feature column); the service keeps its.
        dependencies=[requires_feature(Feature.CMDB)],
    )
    async def link_cis(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
        record_id: uuid.UUID,
        body: WorkItemCisIn,
        session: TenantSession,
        subject: View,
        idempotency: Idempotency,
        request: Request,
    ) -> Response:
        """Link CIs: the record's edit right, the cmdb feature, each one you may link."""

        async def run() -> Created:
            await service.link(
                session, subject, wtype, record_id, body.ci_ids, source=source_of(request)
            )
            found = await service.linked(session, subject, wtype, record_id)
            return Created(
                body=WorkItemCisOut(items=[WorkItemCiOut.of(row, ref) for row, ref in found])
            )

        return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)

    @router.delete(
        "/{record_id}/cis/{link_id}",
        summary="Unlink a CI",
        status_code=status.HTTP_204_NO_CONTENT,
        responses=CONFLICT_409,
    )
    async def unlink_ci(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
        record_id: uuid.UUID,
        link_id: uuid.UUID,
        version: ExpectedVersion,
        session: TenantSession,
        subject: View,
        request: Request,
    ) -> Response:
        """Needs If-Match on the link."""
        await service.unlink(
            session,
            subject,
            wtype,
            record_id,
            link_id,
            expected_version=version,
            source=source_of(request),
        )
        return Response(status_code=status.HTTP_204_NO_CONTENT)


__all__ = ["add_ci_routes"]


def _add_impact_route(router: APIRouter, wtype: WorkItemType) -> None:
    """A change's (REQ-CHG-082) or problem's (REQ-PRB-007) impact, through cmdb's `impact_of`."""
    View = Annotated[Subject, Depends(require_permission(wtype.permission("view")))]  # noqa: N806 - type alias

    # A problem's own "/impact" is its incident figures (REQ-PRB-033), so its CMDB view is apart.
    path = (
        "/{record_id}/impact" if wtype.code is WorkItemTypeCode.CHANGE else "/{record_id}/ci-impact"
    )

    @router.get(
        path,
        summary="What the record's CIs reach",
        dependencies=[requires_feature(Feature.CMDB)],
    )
    async def change_impact(
        record_id: uuid.UUID,
        session: TenantSession,
        subject: View,
        direction: ImpactWay = "down",
        depth: Annotated[int, Query(ge=1, le=10)] = 3,
    ) -> ChangeImpactOut:
        """From the record's linked CIs, by depth and direction: services, CIs and people.

        The reader's own subject goes to cmdb, so the walk shows only what they may see (hidden
        CIs as placeholders, lane B); a time limit answers a large graph partly (`truncated`).
        """
        linked = await service.linked(session, subject, wtype, record_id)
        ci_ids = [row.ci_id for row, _ in linked]
        if not ci_ids:
            return ChangeImpactOut(
                direction=direction,
                depth=depth,
                starts=[],
                cis=[],
                services=[],
                restricted=0,
                affected_users=None,
                affected_users_reason=None,
                truncated=False,
                as_of=datetime.now(UTC),
                records=[],
                records_more=False,
            )
        found = await cmdb.impact_of(
            session,
            subject,
            ci_ids,
            direction=direction,
            depth=depth,
            deadline=time.monotonic() + IMPACT_DEADLINE_SECONDS,
        )
        users = found.affected_users
        # The open records on the CIs the reader can see; a placeholder's key is not a CI ID.
        seen = {uuid.UUID(c.key): c.key for c in (*found.starts, *found.cis) if c.info.visible}
        open_records, more = await service.open_on(session, subject, list(seen), besides=record_id)
        return ChangeImpactOut(
            direction=direction,
            depth=depth,
            starts=[_impact_ci(c) for c in found.starts],
            cis=[_impact_ci(c) for c in found.cis],
            services=[ChangeImpactServiceOut(id=s.id, name=s.name) for s in found.services],
            restricted=sum(1 for c in found.cis if c.restricted),
            affected_users=None if users is None else users.count,
            affected_users_partial=users is not None and users.partial,
            affected_users_reason=found.affected_users_reason,
            truncated=found.truncated,
            as_of=found.as_of,
            records=[
                ImpactRecordOut(
                    ci_key=seen[r.ci_id],
                    id=r.id,
                    display_id=r.display_id,
                    type=cast("Literal['incident', 'change']", r.type_code),
                    subject=r.subject,
                    status=r.status,
                )
                for r in open_records
            ],
            records_more=more,
        )
