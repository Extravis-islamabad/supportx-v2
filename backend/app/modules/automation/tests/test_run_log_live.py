"""The run log follows failed runs live, on a channel only its readers join (#769). Pure."""

import uuid
from datetime import UTC, datetime

from app.modules.automation.events import AutomationRunsChanged
from app.modules.automation.service.realtime import ROUTES, RUN_LOGS, RUNS_CHANGED
from app.modules.identity_access import Subject
from app.shared.events import Actor, EventEnvelope


def _subject(*grants: str) -> Subject:
    return Subject.from_dict(
        {
            "tenant_id": str(uuid.uuid4()),
            "user_id": str(uuid.uuid4()),
            "role_keys": [],
            "is_tenant_admin": False,
            "grants": {p: [{"scope": "all", "condition": None}] for p in grants},
            "site_ids": [],
            "group_ids": [],
            "not_entitled": [],
        }
    )


def _envelope(tenant: uuid.UUID, record_type: str) -> EventEnvelope:
    return EventEnvelope(
        event_id=uuid.uuid4(),
        event_type=AutomationRunsChanged.event_type,
        schema_version=1,
        tenant_id=tenant,
        actor=Actor.system("automation"),
        occurred_at=datetime.now(UTC),
        aggregate_type="automation_trigger",
        aggregate_id=str(uuid.uuid4()),
        aggregate_version=1,
        payload=AutomationRunsChanged(record_type=record_type).model_dump(mode="json"),
    )


async def test_a_failed_run_refreshes_that_types_run_log_with_no_ids() -> None:
    tenant = uuid.uuid4()
    envelope = _envelope(tenant, "incident")
    (route,) = [r for r in ROUTES if AutomationRunsChanged.event_type in r.event_types]
    effects = await route.route(envelope, None)  # type: ignore[arg-type]  # the session is unused
    assert [(p.channel.name, p.type, p.ids, p.coalesce) for p in effects.publications] == [
        (f"t:{tenant}:queue:automation_runs_incident", RUNS_CHANGED, (), True)
    ]
    assert set(envelope.payload) == {"record_type"}  # never an ID or a value
    # A type without a run log (CI rules): nothing published.
    other = await route.route(_envelope(tenant, "ci"), None)  # type: ignore[arg-type]
    assert other.publications == []


def test_only_its_readers_follow_a_run_log() -> None:
    tenant = uuid.uuid4()
    lists = {run_log.record_type: run_log for run_log in RUN_LOGS}
    assert set(lists) == {"incident", "service_request", "problem", "change"}
    channel = f"t:{tenant}:queue:automation_runs_incident"
    for reader in (_subject("automation.view"), _subject("automation.manage")):
        assert [c.name for c in lists["incident"].channels_for(reader, tenant)] == [channel]
    area = _subject("incidents.manage_automation")
    assert [c.name for c in lists["incident"].channels_for(area, tenant)] == [channel]
    assert lists["change"].channels_for(area, tenant) == []  # another area's log
    assert lists["incident"].channels_for(_subject("incidents.view"), tenant) == []
