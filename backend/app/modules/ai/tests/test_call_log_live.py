"""The AI log follows calls and outcomes live, on a channel only its readers join (#667)."""

import uuid
from datetime import UTC, datetime

from app.modules.ai.events import AiCallLogged
from app.modules.ai.service.realtime import CALLS_CHANGED, CHANNELS, ROUTES, calls_channels
from app.modules.identity_access import Subject
from app.shared.events import Actor, EventEnvelope
from app.shared.realtime import ChannelRequest, queue


def _subject(*grants: tuple[str, str]) -> Subject:
    return Subject.from_dict(
        {
            "tenant_id": str(uuid.uuid4()),
            "user_id": str(uuid.uuid4()),
            "role_keys": [],
            "is_tenant_admin": False,
            "grants": {p: [{"scope": scope, "condition": None}] for p, scope in grants},
            "site_ids": [],
            "group_ids": [],
            "not_entitled": [],
        }
    )


def _envelope(tenant: uuid.UUID, call: uuid.UUID) -> EventEnvelope:
    return EventEnvelope(
        event_id=uuid.uuid4(),
        event_type=AiCallLogged.event_type,
        schema_version=1,
        tenant_id=tenant,
        actor=Actor.system("ai"),
        occurred_at=datetime.now(UTC),
        aggregate_type="ai_call",
        aggregate_id=str(call),
        aggregate_version=None,
        payload=AiCallLogged(call_id=call).model_dump(mode="json"),
    )


async def test_a_logged_call_refreshes_the_log_with_no_ids_coalesced() -> None:
    tenant = uuid.uuid4()
    envelope = _envelope(tenant, uuid.uuid4())
    (route,) = [r for r in ROUTES if AiCallLogged.event_type in r.event_types]
    effects = await route.route(envelope, None)  # type: ignore[arg-type]  # the session is unused
    assert [
        (p.channel.name, p.type, p.ids, p.fields, p.coalesce) for p in effects.publications
    ] == [(f"t:{tenant}:queue:ai_calls", CALLS_CHANGED, (), (), True)]
    assert set(envelope.payload) == {"call_id"}  # the ID only: never text, a person or a feature


async def test_only_log_readers_follow_the_log_at_any_scope() -> None:
    tenant = uuid.uuid4()
    channel = f"t:{tenant}:queue:ai_calls"
    for scope in ("all", "site", "group", "own"):  # the list reads tenant-wide at any scope
        reader = _subject(("ai.view_logs", scope))
        assert [c.name for c in calls_channels(reader, tenant)] == [channel]
    for other in (_subject(("ai.manage", "all")), _subject(("ai.use_writing", "all")), _subject()):
        assert calls_channels(other, tenant) == []
    (spec,) = CHANNELS
    assert spec.list_name == "ai_calls"


async def test_the_log_channel_admits_only_a_holder_of_its_own_tenant() -> None:
    """Lane B's #667 review: the authorize hook itself, not only the channel list."""
    (spec,) = CHANNELS
    tenant, other_tenant = uuid.uuid4(), uuid.uuid4()

    def ask(subject: Subject, channel_tenant: uuid.UUID) -> ChannelRequest:
        return ChannelRequest(
            channel=queue(channel_tenant, "ai_calls"),
            tenant_id=tenant,
            user_id=uuid.uuid4(),
            subject=subject,
            session=None,  # type: ignore[arg-type]  # the hook reads no data
        )

    reader = _subject(("ai.view_logs", "own"))
    assert await spec.authorize(ask(reader, tenant)) is not None
    assert await spec.authorize(ask(reader, other_tenant)) is None  # another tenant's log
    assert await spec.authorize(ask(_subject(("ai.manage", "all")), tenant)) is None
