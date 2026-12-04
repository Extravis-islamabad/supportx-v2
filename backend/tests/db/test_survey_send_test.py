"""Sending yourself a test of a survey (REQ-ADM-074; lane B's conditions). Real PostgreSQL.

The test goes only to the signed-in sender's own address (the request carries no address or
person), as a record-less test invite whose answer counts nowhere; a few per sender per hour.
A fresh tenant per test, with outgoing mail set up on the app for the test's length.
"""

import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio

from app.modules.work_items.service import survey_sending
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import CONSOLE, Org, World, make_org
from tests.db.test_survey_sending import SURVEYS, _survey

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, used by name


@pytest_asyncio.fixture
async def mailing(world: World) -> AsyncIterator[World]:
    """The world with outgoing mail set up (an address never contacted: mail is only queued)."""
    original = world.app.state.settings
    world.app.state.settings = original.model_copy(
        update={"mail_smtp_host": "mail.invalid", "mail_from_address": "support@supportx.test"}
    )
    try:
        yield world
    finally:
        world.app.state.settings = original


async def _send(world: World, org: Org, user: uuid.UUID, survey: str, **body: Any) -> Any:  # noqa: ANN401 - JSON, httpx
    return await world.call(
        "POST", f"{SURVEYS}/{survey}/send-test", org, user, json=body or None, headers=CONSOLE
    )


async def _mails(world: World, org: Org) -> list[dict[str, Any]]:
    rows = await world.sql(
        "SELECT recipients, subject, text_body FROM mail_messages"
        " WHERE tenant_id = $1 AND kind = 'survey_invite'",
        org.tenant,
    )
    return [dict(r) for r in rows]


async def _address(world: World, org: Org, user: uuid.UUID) -> str:
    rows = await world.sql(
        "SELECT email FROM users WHERE tenant_id = $1 AND id = $2", org.tenant, user
    )
    return str(rows[0]["email"])


async def test_a_test_goes_only_to_the_sender_and_is_a_record_less_test(mailing: World) -> None:
    world = mailing
    org = await make_org(world, f"Survey test {uuid.uuid4().hex[:6]}")
    survey = await _survey(world, org)
    # An address or a person in the body is not part of the request: it changes nothing.
    sent = await _send(
        world, org, org.admin, survey["id"], to="someone@else.test", requester_id=str(org.lead)
    )
    assert sent.status_code == 201, sent.text
    invite = uuid.UUID(sent.json()["invite_id"])
    rows = await world.sql(
        "SELECT is_test, work_item_id, requester_id, token_hash FROM survey_invites"
        " WHERE tenant_id = $1 AND id = $2",
        org.tenant,
        invite,
    )
    assert rows[0]["is_test"] is True
    assert rows[0]["work_item_id"] is None
    assert rows[0]["requester_id"] == org.admin
    mails = await _mails(world, org)
    assert len(mails) == 1
    recipients = str(mails[0]["recipients"])
    assert await _address(world, org, org.admin) in recipients
    assert "someone@else.test" not in recipients
    assert str(mails[0]["subject"]).startswith("[Test]")
    body = str(mails[0]["text_body"])
    assert "&level=good#" in body
    assert str(rows[0]["token_hash"]) not in body  # only the token, in the fragment
    audit = await world.sql(
        "SELECT object_id FROM audit_entries WHERE tenant_id = $1 AND action = 'surveys.test_sent'",
        org.tenant,
    )
    assert [str(r["object_id"]) for r in audit] == [survey["id"]]
    # Nobody's pending list shows a test (the portal's channel is for real sendings only).
    pending = await world.call("GET", "/portal/surveys", org, org.admin)
    assert pending.status_code == 200, pending.text
    assert pending.json() == []


async def test_a_retried_click_with_the_same_key_mails_once(mailing: World) -> None:
    world = mailing
    org = await make_org(world, f"Survey retry {uuid.uuid4().hex[:6]}")
    survey = await _survey(world, org)
    key = {"Idempotency-Key": uuid.uuid4().hex, **CONSOLE}
    path = f"{SURVEYS}/{survey['id']}/send-test"
    first = await world.call("POST", path, org, org.admin, headers=key)
    again = await world.call("POST", path, org, org.admin, headers=key)
    assert first.status_code == again.status_code == 201, again.text
    assert first.json() == again.json()
    assert len(await _mails(world, org)) == 1


async def test_a_sender_has_a_few_tests_per_hour(mailing: World) -> None:
    world = mailing
    org = await make_org(world, f"Survey budget {uuid.uuid4().hex[:6]}")
    survey = await _survey(world, org)
    for _ in range(survey_sending.TEST_SENDS_PER_HOUR):
        sent = await _send(world, org, org.admin, survey["id"])
        assert sent.status_code == 201, sent.text
    refused = await _send(world, org, org.admin, survey["id"])
    assert refused.status_code == 429, refused.text
    assert refused.json()["code"] == "rate_limited"
    assert 0 < refused.json()["params"]["retry_after_seconds"] <= 3601
    assert len(await _mails(world, org)) == survey_sending.TEST_SENDS_PER_HOUR


async def test_only_surveys_manage_and_only_a_published_survey(mailing: World) -> None:
    world = mailing
    org = await make_org(world, f"Survey test rights {uuid.uuid4().hex[:6]}")
    survey = await _survey(world, org)
    refused = await _send(world, org, org.requester, survey["id"])
    assert refused.status_code == 403, refused.text
    draft = await world.call(
        "POST", SURVEYS, org, org.admin,
        json={
            "names": {"en": "Draft only"},
            "record_types": ["service_request"],
            "scale": [{"code": "good", "label": {"en": "Good"}}],
            "questions": [
                {"key": "overall", "kind": "rating", "label": {"en": "How?"}, "required": True}
            ],
        },
        headers={"Idempotency-Key": uuid.uuid4().hex, **CONSOLE},
    )  # fmt: skip
    assert draft.status_code == 201, draft.text
    unpublished = await _send(world, org, org.admin, draft.json()["id"])
    assert unpublished.status_code == 409, unpublished.text
    assert unpublished.json()["code"] == survey_sending.TEST_NOT_PUBLISHED
    missing = await _send(world, org, org.admin, str(uuid.uuid4()))
    assert missing.status_code == 404, missing.text
    assert await _mails(world, org) == []


async def test_without_outgoing_mail_no_test_is_made(world: World) -> None:
    org = await make_org(world, f"Survey test nomail {uuid.uuid4().hex[:6]}")
    survey = await _survey(world, org)
    refused = await _send(world, org, org.admin, survey["id"])  # the default settings: no mail
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == survey_sending.TEST_MAIL_OFF
    rows = await world.sql(
        "SELECT count(*) AS n FROM survey_invites WHERE tenant_id = $1 AND is_test", org.tenant
    )
    assert rows[0]["n"] == 0
