"""Sending a survey when a record closes (survey engine SV2; ADM-073, D-191). Real PostgreSQL.

The consumer of `work_items.work_item.status_changed` is driven as the worker drives it (claim,
then the handler, in one tenant transaction): one invite per record per closure round, a resolve
and a later close of the same round make one, a reopened record's next closure makes another;
the invite keeps the record's type (lane C's report dimension) and never sends the requester of
an anonymous survey in its event. A fresh tenant per test: one enabled survey per record type.
"""

import json
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

from app.core.database import Database, create_engine
from app.core.tenancy import TenantContext
from app.modules import licensing
from app.modules.work_items.service import survey_sending
from app.shared.events import Actor, EventEnvelope, claim
from conftest import make_settings
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import CONSOLE, Org, World, make_org

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, used by name

SURVEYS = "/surveys/definitions"
MAIL = make_settings(mail_smtp_host="mail.invalid", mail_from_address="support@supportx.test")


async def _survey(world: World, org: Org, **changes: Any) -> dict[str, Any]:  # noqa: ANN401 - overrides
    """A published, enabled incident survey sent on every closure."""
    body: dict[str, Any] = {
        "names": {"en": "After closure"},
        "record_types": ["incident"],
        "scale": [
            {"code": "poor", "label": {"en": "Poor"}},
            {"code": "good", "label": {"en": "Good"}},
        ],
        "questions": [
            {
                "key": "overall",
                "kind": "rating",
                "label": {"en": "How did we do?"},
                "required": True,
            }
        ],
        "rules": {"mode": "every", "cooldown_days": 0, "expiry_days": 14},
        **changes,
    }
    made = await world.call(
        "POST", SURVEYS, org, org.admin, json=body,
        headers={"Idempotency-Key": uuid.uuid4().hex, **CONSOLE},
    )  # fmt: skip
    assert made.status_code == 201, made.text
    row = made.json()
    for action in ("publish", "enable"):
        done = await world.call(
            "POST", f"{SURVEYS}/{row['id']}/{action}", org, org.admin,
            headers={"If-Match": f'"{row["version"]}"', **CONSOLE},
        )  # fmt: skip
        assert done.status_code == 200, done.text
        row = done.json()
    return dict(row)


def _closed(org: Org, item: dict[str, Any], category: str = "resolved") -> EventEnvelope:
    """A status change as the record's own event carries it (IDs and codes)."""
    return EventEnvelope(
        event_id=uuid.uuid4(),
        event_type="work_items.work_item.status_changed",
        schema_version=1,
        tenant_id=org.tenant,
        actor=Actor.system("tests"),
        occurred_at=datetime.now(UTC),
        aggregate_type="work_item",
        aggregate_id=item["id"],
        payload={"work_item_id": item["id"], "type": "incident", "status_category": category},
    )


async def _deliver(world: World, envelope: EventEnvelope, settings: Any = None) -> bool:  # noqa: ANN401 - Settings
    """One delivery as the consumer worker makes it (False: already processed)."""
    database = Database(
        create_engine(world.db.app_url, application_name="tests", use_null_pool=True)
    )
    try:
        async with database.tenant_session(TenantContext(envelope.tenant_id)) as session:
            if not await claim(session, survey_sending.SURVEY_SENDING.name, envelope):
                return False
            await survey_sending.on_closed(envelope, session, settings)
        return True
    finally:
        await database.dispose()


async def _invites(world: World, org: Org, item: dict[str, Any]) -> list[dict[str, Any]]:
    rows = await world.sql(
        "SELECT round, record_type, requester_id, is_test FROM survey_invites"
        " WHERE tenant_id = $1 AND work_item_id = $2 ORDER BY round",
        org.tenant,
        uuid.UUID(item["id"]),
    )
    return [dict(r) for r in rows]


async def _sent_events(world: World, org: Org) -> list[dict[str, Any]]:
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1 AND event_type = $2 ORDER BY id",
        org.tenant,
        "work_items.survey.sent",
    )
    return [json.loads(r["envelope"])["payload"] for r in rows]


async def test_one_invite_per_closure_round_with_the_record_type(world: World) -> None:
    org = await make_org(world, f"Survey send {uuid.uuid4().hex[:6]}")
    await _survey(world, org)
    item = await world.create(org, org.admin)

    assert await _deliver(world, _closed(org, item, "resolved"))
    assert await _deliver(world, _closed(org, item, "open"))  # not a closure: no invite
    assert await _deliver(world, _closed(org, item, "closed"))  # the same round: still one
    invites = await _invites(world, org, item)
    assert [(i["round"], i["record_type"], i["is_test"]) for i in invites] == [
        (0, "incident", False)
    ]
    assert invites[0]["requester_id"] == org.requester

    # Reopened and closed again: the next round gets its own invite.
    await world.sql(
        "UPDATE work_items SET reopen_count = 1 WHERE tenant_id = $1 AND id = $2",
        org.tenant,
        uuid.UUID(item["id"]),
    )
    assert await _deliver(world, _closed(org, item, "closed"))
    assert [i["round"] for i in await _invites(world, org, item)] == [0, 1]

    sent = await _sent_events(world, org)
    assert len(sent) == 2
    assert {s["requester_id"] for s in sent} == {str(org.requester)}  # not anonymous: named


async def test_an_anonymous_survey_never_names_the_requester_in_its_event(world: World) -> None:
    org = await make_org(world, f"Survey anon {uuid.uuid4().hex[:6]}")
    await _survey(world, org, anonymous=True)
    item = await world.create(org, org.admin)
    assert await _deliver(world, _closed(org, item))
    invites = await _invites(world, org, item)
    assert len(invites) == 1
    assert invites[0]["requester_id"] == org.requester  # kept internally (erasure finds by it)
    sent = await _sent_events(world, org)
    assert [s["requester_id"] for s in sent] == [None]


async def test_no_serving_survey_and_another_type_send_nothing(world: World) -> None:
    org = await make_org(world, f"Survey none {uuid.uuid4().hex[:6]}")
    item = await world.create(org, org.admin)
    assert await _deliver(world, _closed(org, item))  # no survey at all
    await _survey(world, org, record_types=["service_request"])
    assert await _deliver(world, _closed(org, item))  # a survey, but not for incidents
    assert await _invites(world, org, item) == []
    assert await _sent_events(world, org) == []


async def test_d201_a_read_only_licence_sends_nothing(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    org = await make_org(world, f"Survey ro {uuid.uuid4().hex[:6]}")
    await _survey(world, org)
    item = await world.create(org, org.admin)

    async def read_only(_tenant: uuid.UUID) -> SimpleNamespace:
        return SimpleNamespace(allows_writes=False)

    monkeypatch.setattr(licensing, "current_state", read_only)
    assert await _deliver(world, _closed(org, item))
    assert await _invites(world, org, item) == []
    counters = await world.sql(
        "SELECT count(*) AS n FROM survey_counters WHERE tenant_id = $1", org.tenant
    )
    assert counters[0]["n"] == 0  # counts toward no Nth rule


async def test_the_invite_mail_carries_level_links_with_the_token_only_in_the_fragment(
    world: World,
) -> None:
    org = await make_org(world, f"Survey mail {uuid.uuid4().hex[:6]}")
    await _survey(world, org)
    item = await world.create(org, org.admin)
    assert await _deliver(world, _closed(org, item), MAIL)
    mails = await world.sql(
        "SELECT recipients, subject, text_body FROM mail_messages"
        " WHERE tenant_id = $1 AND kind = 'survey_invite'",
        org.tenant,
    )
    assert len(mails) == 1
    body = str(mails[0]["text_body"])
    assert item["display_id"] in body
    assert "&level=poor#" in body
    assert "&level=good#" in body
    hashes = await world.sql(
        "SELECT token_hash FROM survey_invites WHERE tenant_id = $1", org.tenant
    )
    assert str(hashes[0]["token_hash"]) not in body  # the stored hash is never mailed
    token = body.split("&level=good#", 1)[1].split(maxsplit=1)[0]
    from app.modules.work_items.domain import survey_sending as sending  # noqa: PLC0415 - one use

    assert sending.token_hash(token) == hashes[0]["token_hash"]  # the fragment holds the token


async def test_no_mail_without_outgoing_mail_the_portal_list_stays(world: World) -> None:
    org = await make_org(world, f"Survey nomail {uuid.uuid4().hex[:6]}")
    await _survey(world, org)
    item = await world.create(org, org.admin)
    assert await _deliver(world, _closed(org, item))  # the default test settings: no mail
    assert len(await _invites(world, org, item)) == 1
    mails = await world.sql(
        "SELECT count(*) AS n FROM mail_messages WHERE tenant_id = $1 AND kind = 'survey_invite'",
        org.tenant,
    )
    assert mails[0]["n"] == 0
