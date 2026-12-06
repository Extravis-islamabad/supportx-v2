"""Links to the same item in MonetX (REQ-INT-047): CIs to devices, incidents to problems.

- **Visible only:** a CI the reader may not see (cmdb's `visible_ci_ids`) and a work item the
  reader may not open (the incident's record facts port, `app.shared.records`: the record
  page's own view rule) are absent, never an empty entry: nothing of them is revealed.
- **No dead links (AC2):** an entry is left out when its connection has no template, is
  disabled or removed, or nothing maps to it. A device MonetX no longer reports (`ended`) is
  left out too.
- **Licensed on the server:** without `monetx_integration`, no links.
- Nothing is asked of MonetX: the links are built from the stored IDs and the templates.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.modules import cmdb, licensing
from app.modules.identity_access import Subject
from app.modules.monitoring_integrations.domain.links import device_link, problem_link
from app.modules.monitoring_integrations.domain.monitoring import DeviceState
from app.modules.monitoring_integrations.infra.models import (
    MonitoredDevice,
    MonitoringConnection,
    MonitoringProblem,
)
from app.modules.monitoring_integrations.service.connections import FEATURE
from app.shared.records.ports import UnknownRecordTypeError, record_facts

# Incidents made from MonetX problems are work items of this type (WP-053 S7a).
INCIDENT_RECORD_TYPE = "incident"


@dataclass(frozen=True)
class Links:
    """The links found, by CI and by work item."""

    cis: dict[uuid.UUID, str] = field(default_factory=dict)
    work_items: dict[uuid.UUID, str] = field(default_factory=dict)


def _live_connection() -> tuple[ColumnElement[bool], ...]:
    """A connection still read: not removed, not disabled ("stop reading this MonetX")."""
    return (MonitoringConnection.deleted_at.is_(None), MonitoringConnection.enabled.is_(True))


async def _ci_links(
    session: AsyncSession, subject: Subject, ci_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, str]:
    visible = await cmdb.visible_ci_ids(session, subject, ci_ids)
    shown = [c for c in ci_ids if c in visible]
    if not shown:
        return {}
    rows = await session.execute(
        select(MonitoredDevice.ci_id, MonitoredDevice.external_id, MonitoringConnection)
        .join(MonitoringConnection, MonitoringConnection.id == MonitoredDevice.connection_id)
        .where(
            MonitoredDevice.ci_id.in_(shown),
            MonitoredDevice.state != DeviceState.ENDED.value,
            MonitoringConnection.device_url_template.is_not(None),
            *_live_connection(),
        )
        # Several devices on one CI: the one seen most recently wins (first row per CI).
        .order_by(
            MonitoredDevice.ci_id,
            MonitoredDevice.last_seen_at.desc().nulls_last(),
            MonitoredDevice.updated_at.desc(),
        )
    )
    out: dict[uuid.UUID, str] = {}
    for ci_id, external_id, connection in rows:
        if ci_id in out:
            continue
        link = device_link(connection.device_url_template, external_id)
        if link is not None:
            out[ci_id] = link
    return out


async def _work_item_links(
    session: AsyncSession, subject: Subject, work_item_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, str]:
    try:
        facts = record_facts(INCIDENT_RECORD_TYPE)
    except UnknownRecordTypeError:  # work items not wired (some tests): nothing is visible
        return {}
    visible = await facts.visible(session, subject, work_item_ids)
    shown = [w for w in work_item_ids if w in visible]
    if not shown:
        return {}
    rows = await session.execute(
        select(MonitoringProblem.work_item_id, MonitoringProblem.external_id, MonitoringConnection)
        .join(MonitoringConnection, MonitoringConnection.id == MonitoringProblem.connection_id)
        .where(
            MonitoringProblem.work_item_id.in_(shown),
            MonitoringConnection.problem_url_template.is_not(None),
            *_live_connection(),
        )
        .order_by(MonitoringProblem.work_item_id, MonitoringProblem.seen_at.desc())
    )
    out: dict[uuid.UUID, str] = {}
    for work_item_id, external_id, connection in rows:
        if work_item_id is None or work_item_id in out:
            continue
        link = problem_link(connection.problem_url_template, external_id)
        if link is not None:
            out[work_item_id] = link
    return out


async def links_for(
    session: AsyncSession,
    subject: Subject,
    *,
    ci_ids: Sequence[uuid.UUID] = (),
    work_item_ids: Sequence[uuid.UUID] = (),
) -> Links:
    """The MonetX links of the CIs and work items the reader may see (others are absent)."""
    cis = list(dict.fromkeys(ci_ids))
    items = list(dict.fromkeys(work_item_ids))
    if not cis and not items:
        return Links()
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    if not await licensing.has_feature(tenant, FEATURE):
        return Links()
    return Links(
        cis=await _ci_links(session, subject, cis) if cis else {},
        work_items=await _work_item_links(session, subject, items) if items else {},
    )
