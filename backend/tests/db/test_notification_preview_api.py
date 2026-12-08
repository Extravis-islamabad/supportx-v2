"""A template's preview and test e-mail (WP-056 S2b; REQ-NTF-012).

AC1: against a real record, in Arabic, right to left, with the record's values. AC2: a test
e-mail reaches only the admin, marked as a test. AC3: a variable with no value is marked.
Condition 1: the preview renders under the previewing person's own access, never more; a record
they may not see answers like one that does not exist (lane B).
"""

import pytest

from app.core.errors import NotFound
from app.core.tenancy import ANY_SOURCE, TenantContext
from app.modules.identity_access import subject_for
from app.modules.notifications.service import preview as previews
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import World, problem

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used

EVENT = "incident.assigned"


def _path(language: str, action: str = "preview") -> str:
    return f"/notifications/templates/{EVENT}/{language}/{action}"


async def test_ac1_arabic_preview_against_a_real_incident_right_to_left(world: World) -> None:
    a = world.a
    item = await world.create(a, a.admin, subject="QA-1209 preview", technician_id=str(a.tech_a))
    shown = await world.call(
        "POST", _path("ar"), a, a.admin, json={"record": item["display_id"].lower()}
    )
    assert shown.status_code == 200, shown.text
    body = shown.json()
    assert body["display_id"] == item["display_id"]
    assert (body["language"], body["direction"]) == ("ar", "rtl")
    assert item["display_id"] in body["subject"] + body["body"] + body["in_app"]


async def test_ac3_a_variable_with_no_value_is_marked_and_the_draft_is_not_saved(
    world: World,
) -> None:
    a = world.a
    item = await world.create(a, a.admin, subject="QA-1209 no assignee")
    draft = {"body": "{{ record.title }} for {{ assignee.name }}"}
    shown = await world.call(
        "POST", _path("en"), a, a.admin, json={"record": item["id"], "texts": draft}
    )
    assert shown.status_code == 200, shown.text
    body = shown.json()
    assert "assignee.name" in body["missing"]
    assert f"{previews.MISSING}assignee.name{previews.MISSING}" in body["body"]
    assert "QA-1209 no assignee" in body["body"]
    saved = await world.call("GET", f"/notifications/templates/{EVENT}/en", a, a.admin)
    assert saved.json()["version"] == 0  # a preview saves nothing


async def test_an_unsafe_draft_is_refused_as_a_save_would_be(world: World) -> None:
    a = world.a
    item = await world.create(a, a.admin, subject="QA-1209 unsafe")
    refused = await world.call(
        "POST",
        _path("en"),
        a,
        a.admin,
        json={"record": item["id"], "texts": {"body": "{{ record.__class__ }}"}},
    )
    assert problem(refused) == (422, "validation_failed")


async def test_condition_1_the_preview_shows_only_what_the_previewing_person_may_see(
    world: World,
) -> None:
    """The requester reads the incident's public side; someone unrelated gets "not found"."""
    a = world.a
    item = await world.create(a, a.admin, subject="QA-1209 sides", requester_id=str(a.requester))
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        requester = await subject_for(session, a.tenant, a.requester, source=ANY_SOURCE)
        public = await previews.preview(
            session,
            world.app.state.settings,
            requester,
            code=EVENT,
            language="en",
            record=item["display_id"],
            draft={"body": "{{ record.status }}"},
        )
        staff = await subject_for(session, a.tenant, a.admin, source=ANY_SOURCE)
        full = await previews.preview(
            session,
            world.app.state.settings,
            staff,
            code=EVENT,
            language="en",
            record=item["display_id"],
            draft={"body": "{{ record.status }}"},
        )
        stranger = await subject_for(session, a.tenant, a.requester2, source=ANY_SOURCE)
        with pytest.raises(NotFound) as hidden:
            await previews.preview(
                session,
                world.app.state.settings,
                stranger,
                code=EVENT,
                language="en",
                record=item["display_id"],
            )
        with pytest.raises(NotFound) as missing:
            await previews.preview(
                session,
                world.app.state.settings,
                staff,
                code=EVENT,
                language="en",
                record="INC-999999",
            )
    assert public.body == "Received"  # the portal's word for a new incident (its public side)
    assert full.body != "Received"  # staff read the incident's own status
    found = (hidden.value.instance_code, missing.value.instance_code)
    assert found == ("notification_record_not_found",) * 2  # the same answer both ways


async def test_ac2_a_test_email_goes_only_to_the_admin_marked_as_a_test(world: World) -> None:
    a = world.a
    item = await world.create(a, a.admin, subject="QA-1209 test send")
    before = await world.sql(
        "SELECT count(*) AS n FROM notification_deliveries WHERE tenant_id = $1", a.tenant
    )
    sent = await world.call(
        "POST", _path("en", "test-send"), a, a.admin, json={"record": item["id"]}
    )
    if sent.status_code == 409:  # no outgoing mail in this world: said plainly, nothing queued
        assert problem(sent) == (409, "mail_not_configured")
        return
    assert sent.status_code == 202, sent.text
    mails = await world.sql(
        "SELECT recipients, subject FROM mail_messages WHERE tenant_id = $1"
        " AND kind = 'notification_test' ORDER BY created_at DESC LIMIT 1",
        a.tenant,
    )
    admin_mail = await world.sql("SELECT email FROM users WHERE id = $1", a.admin)
    assert list(mails[0]["recipients"]) == [admin_mail[0]["email"]]
    assert mails[0]["subject"].startswith("[Test]")
    after = await world.sql(
        "SELECT count(*) AS n FROM notification_deliveries WHERE tenant_id = $1", a.tenant
    )
    assert after[0]["n"] == before[0]["n"]  # no delivery row, no in-app entry
    audited = await world.sql(
        "SELECT count(*) AS n FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'notification.template_test_sent'",
        a.tenant,
    )
    assert audited[0]["n"] >= 1


async def test_a_test_email_never_takes_an_address_from_the_request(world: World) -> None:
    a = world.a
    item = await world.create(a, a.admin, subject="QA-1209 no address field")
    sent = await world.call(
        "POST",
        _path("en", "test-send"),
        a,
        a.admin,
        json={"record": item["id"], "to": "someone@example.org"},
    )
    assert sent.status_code == 422, sent.text  # the body has no address field at all


async def test_condition_1_a_sealed_custom_field_never_reaches_a_preview(world: World) -> None:
    """No source offers custom fields, so a draft naming a sealed one is refused before render."""
    a = world.a
    item = await world.create(a, a.admin, subject="QA-1209 sealed")
    refused = await world.call(
        "POST",
        _path("en"),
        a,
        a.admin,
        json={"record": item["id"], "texts": {"body": "{{ custom.salary_grade }}"}},
    )
    assert problem(refused) == (422, "validation_failed")
    assert refused.json()["errors"][0]["code"] == "template_variable_unknown"
