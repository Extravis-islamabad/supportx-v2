"""Automation on realtime (WP-029): changed rules, settings, availability or a stopped loop.

The message names nothing: the admin tabs and availability switches refetch what they show.
Workflows (WP-048b S3): an instance or a job that moved on reaches the overview's list channel
(for `workflows.manage` holders) and an instance its record's channel, IDs only (rule c).
"""

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.automation.service.access import AREA_RIGHTS, may_read
from app.shared.events import EventEnvelope
from app.shared.files.ports import record_channel_kind
from app.shared.realtime import (
    Channel,
    ChannelAccess,
    ChannelRequest,
    ChannelSpec,
    LiveList,
    Publication,
    RealtimeEffects,
    RealtimeRoute,
    broadcast,
    queue,
    record,
)

CHANGED = "automation.changed"
INSTANCES_CHANGED = "workflow_instances.changed"
JOBS_CHANGED = "workflow_jobs.changed"
WORKFLOWS_CHANGED = "workflows.changed"  # the list and an open designer (WP-048b S4)
WORKFLOWS = LiveList("workflows", "workflows.manage")  # the overview (REQ-WF-025)
RUNS_CHANGED = "automation_runs.changed"


def run_log_list(record_type: str) -> str:
    """The list channel name of a record type's run log (REQ-RUL-027 AC2; #769).

    An underscore, never a dot: a list's name is its channel key up to the first "."
    (`Channel.list_name`), so `automation_runs.incident` matched no spec and was always refused.
    """
    return f"automation_runs_{record_type}"


class RunLogList:
    """A record type's run log, followed by whoever may read that type's automation set-up.

    `automation.view` or `automation.manage` for every type, the type's area right for its own
    (WP-048a S3): the same rule as the run log's rows, so a channel never reaches a reader the
    list itself would refuse.
    """

    def __init__(self, record_type: str) -> None:
        """One list per record type with an area right."""
        self.record_type = record_type
        self.name = run_log_list(record_type)

    def channels_for(self, subject: Any, tenant_id: uuid.UUID) -> Sequence[Channel]:  # noqa: ANN401 - the identity module's Subject
        """The one channel of this list, when the subject may read the type."""
        return [queue(tenant_id, self.name)] if may_read(subject, self.record_type) else []

    async def authorize(self, request: ChannelRequest) -> ChannelAccess | None:
        """Yes exactly when the channel is this list's and the subject may read the type."""
        wanted = request.channel.name
        if any(c.name == wanted for c in self.channels_for(request.subject, request.tenant_id)):
            return ChannelAccess()
        return None

    def spec(self) -> ChannelSpec:
        """The ChannelSpec declared for this list."""
        return ChannelSpec(
            kind="queue",
            list_name=self.name,
            authorize=self.authorize,
            channels_for=self.channels_for,
        )


RUN_LOGS = [RunLogList(record_type) for record_type in AREA_RIGHTS]
CHANNELS = [WORKFLOWS.spec(), *(run_log.spec() for run_log in RUN_LOGS)]


async def _runs_changed(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    """A failed or partly failed run: that type's run log refreshes. No IDs, coalesced."""
    del session
    record_type = str(envelope.payload["record_type"])
    if record_type not in AREA_RIGHTS:
        return RealtimeEffects(publications=[])
    channel = queue(envelope.tenant_id, run_log_list(record_type))
    return RealtimeEffects(publications=[Publication(channel, RUNS_CHANGED, coalesce=True)])


async def _changed(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    del session
    return RealtimeEffects(publications=[Publication(broadcast(envelope.tenant_id), CHANGED)])


async def _instance_changed(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    del session
    payload, tenant = envelope.payload, envelope.tenant_id
    instance = str(payload["instance_id"])
    found = [
        Publication(
            queue(tenant, WORKFLOWS.name), INSTANCES_CHANGED, ids=(instance,), coalesce=True
        )
    ]
    kind = record_channel_kind(str(payload["record_type"]))
    if kind is not None:  # the record's execution view (REQ-WF-023 AC1)
        found.append(
            Publication(
                record(tenant, kind, uuid.UUID(str(payload["record_id"]))),
                INSTANCES_CHANGED,
                ids=(instance,),
                version=int(payload["version"]),
            )
        )
    return RealtimeEffects(publications=found)


async def _workflow_changed(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    """A workflow was saved, published, switched or deleted: IDs and its version only."""
    del session
    payload = envelope.payload
    channel = queue(envelope.tenant_id, WORKFLOWS.name)
    return RealtimeEffects(
        publications=[
            Publication(
                channel,
                WORKFLOWS_CHANGED,
                ids=(str(payload["workflow_id"]),),
                version=int(payload["version"]),
            )
        ]
    )


async def _job_progressed(envelope: EventEnvelope, session: AsyncSession) -> RealtimeEffects:
    del session
    job = str(envelope.payload["job_id"])
    channel = queue(envelope.tenant_id, WORKFLOWS.name)
    return RealtimeEffects(publications=[Publication(channel, JOBS_CHANGED, ids=(job,))])


ROUTES = [
    RealtimeRoute(
        (
            "automation.definition.changed",
            "automation.availability.changed",
            # A stopped loop: the admins' banner and the record's automation panel (REQ-RUL-028).
            "automation.loop.stopped",
        ),
        _changed,
    ),
    RealtimeRoute(("automation.workflow_instance.changed",), _instance_changed),
    RealtimeRoute(("automation.runs.changed",), _runs_changed),
    RealtimeRoute(("automation.workflow_job.progressed",), _job_progressed),
    RealtimeRoute(
        (
            "automation.workflow.changed",
            "automation.workflow.deleted",
            "automation.workflow.run_as_changed",
        ),
        _workflow_changed,
    ),
]
