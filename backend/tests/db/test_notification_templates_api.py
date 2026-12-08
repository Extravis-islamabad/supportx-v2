"""A tenant's own notification templates over HTTP (WP-056 S1; REQ-NTF-011, REQ-NTF-013).

The coordinator's conditions: (1) a template reaches only the event's offered variables, so a
sealed custom field, never offered, cannot be named; (2) unsafe templates are refused at save;
(5) an edit made before an upgrade is never overwritten and is marked "new default available".
Plus RLS on the three tables, versions and restore (who did it), reset, and locked events.
"""

import httpx
import pytest
from sqlalchemy import text

from app.core.tenancy import TenantContext
from app.shared.notifications.ports import record_sources
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import World, problem

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used

EVENT = "incident.assigned"
PATH = f"/notifications/templates/{EVENT}/en"
TABLES = ("notification_templates", "notification_template_versions", "notification_layouts")


def _texts(tag: str) -> dict[str, str]:
    return {
        "subject": f"{tag}: {{{{ record.display_id }}}}",
        "body": f"{tag} body for {{{{ recipient.name }}}}",
        "in_app": f"{tag} {{{{ record.display_id }}}}",
    }


async def _etag(world: World, path: str = PATH) -> str:
    got = await world.call("GET", path, world.a, world.a.admin)
    assert got.status_code == 200, got.text
    return got.headers["ETag"]


async def _put(world: World, texts: dict[str, str], path: str = PATH) -> httpx.Response:
    return await world.call(
        "PUT",
        path,
        world.a,
        world.a.admin,
        json=texts,
        headers={"If-Match": await _etag(world, path)},
    )


async def _reset(world: World, path: str = PATH) -> None:
    gone = await world.call(
        "DELETE", path, world.a, world.a.admin, headers={"If-Match": await _etag(world, path)}
    )
    assert gone.status_code == 200, gone.text


async def test_ac1_every_event_has_its_shipped_template_with_no_set_up(world: World) -> None:
    listed = await world.call("GET", "/notifications/templates?language=ar", world.a, world.a.admin)
    assert listed.status_code == 200, listed.text
    codes = {row["event_code"] for row in listed.json()}
    assert EVENT in codes
    assert all(row["language"] == "ar" for row in listed.json())
    one = await world.call("GET", PATH, world.a, world.a.admin)
    body = one.json()
    assert body["is_default"] is True
    assert body["version"] == 0
    assert body["texts"] == body["shipped"]
    assert {"name": "requester.name", "label": "notification_variable.requester.name"} in body[
        "variables"
    ]


async def test_ac2_versions_restore_records_who_and_reset_keeps_history(world: World) -> None:
    first = await _put(world, _texts("First"))
    assert first.status_code == 200, first.text
    second = await _put(world, _texts("Second"))
    assert second.json()["version"] == 2
    versions = await world.call("GET", f"{PATH}/versions", world.a, world.a.admin)
    numbers = [v["number"] for v in versions.json()]
    assert numbers[:2] == sorted(numbers[:2], reverse=True)
    oldest_of_mine = numbers[1]
    restored = await world.call(
        "POST",
        f"{PATH}/versions/{oldest_of_mine}/restore",
        world.a,
        world.a.admin,
        headers={"If-Match": await _etag(world)},
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["texts"]["subject"].startswith("First:")
    newest = (await world.call("GET", f"{PATH}/versions", world.a, world.a.admin)).json()[0]
    assert newest["restored_from"] == oldest_of_mine
    assert newest["created_by"] == str(world.a.admin)
    audited = await world.sql(
        "SELECT actor_id FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'notification.template_restored' ORDER BY occurred_at DESC LIMIT 1",
        world.a.tenant,
    )
    assert audited
    assert audited[0]["actor_id"] == world.a.admin
    await _reset(world)
    back = (await world.call("GET", PATH, world.a, world.a.admin)).json()
    assert back["is_default"] is True
    assert back["texts"] == back["shipped"]
    kept = await world.call("GET", f"{PATH}/versions", world.a, world.a.admin)
    assert len(kept.json()) >= 3  # the history stays after a reset


@pytest.mark.parametrize(
    ("body", "code", "params"),
    [
        (
            "{{ record.secret_note }}",
            "template_variable_unknown",
            {"variable": "record.secret_note"},
        ),
        ("{{ record.__class__ }}", "template_private_name", {"name": "__class__"}),
        ("{{ cycler('a').next() }}", "template_call_not_allowed", {}),
        ("{{ '%s' % record.display_id }}", "template_format_not_allowed", {}),
        ("{% include 'x' %}", "template_tag_not_allowed", {"tag": "include"}),
    ],
)
async def test_condition_2_unsafe_or_unknown_templates_are_refused_at_save(
    world: World, body: str, code: str, params: dict[str, str]
) -> None:
    refused = await _put(world, {**_texts("Bad"), "body": body})
    assert problem(refused) == (422, "validation_failed")
    errors = refused.json()["errors"]
    assert {"field": "body.body", "code": code} == {k: errors[0][k] for k in ("field", "code")}
    assert errors[0]["params"] == params
    still = (await world.call("GET", PATH, world.a, world.a.admin)).json()
    assert "Bad" not in still["texts"]["body"]


async def test_condition_1_a_sealed_custom_field_is_never_offered_nor_saved(world: World) -> None:
    """No source offers custom fields as variables: a sealed one cannot reach any recipient."""
    one = (await world.call("GET", PATH, world.a, world.a.admin)).json()
    assert not any(v["name"].startswith("custom.") for v in one["variables"])
    refused = await _put(world, {**_texts("Sealed"), "body": "{{ custom.salary_grade }}"})
    assert problem(refused) == (422, "validation_failed")
    assert refused.json()["errors"][0]["code"] == "template_variable_unknown"


async def test_condition_5_an_edit_is_kept_and_marked_when_the_default_improves(
    world: World,
) -> None:
    saved = await _put(world, _texts("Mine"))
    assert saved.status_code == 200, saved.text
    assert saved.json()["new_default_available"] is False
    # An upgrade improves the shipped default: the edit was made over the old one.
    await world.sql(
        "UPDATE notification_templates SET default_hash = repeat('0', 64)"
        " WHERE tenant_id = $1 AND event_code = $2 AND language = 'en' AND deleted_at IS NULL",
        world.a.tenant,
        EVENT,
    )
    after = (await world.call("GET", PATH, world.a, world.a.admin)).json()
    assert after["new_default_available"] is True
    assert after["texts"]["subject"].startswith("Mine:")  # never overwritten
    listed = await world.call("GET", "/notifications/templates?language=en", world.a, world.a.admin)
    row = next(r for r in listed.json() if r["event_code"] == EVENT)
    assert row["new_default_available"] is True
    # Saving again acknowledges the new default.
    again = await _put(world, _texts("Mine again"))
    assert again.json()["new_default_available"] is False
    await _reset(world)


async def test_a_security_notice_keeps_its_shipped_text(world: World) -> None:
    locked = next(e.code for s in record_sources() for e in s.events if e.locked)
    path = f"/notifications/templates/{locked}/en"
    refused = await world.call(
        "PUT", path, world.a, world.a.admin, json=_texts("Mine"), headers={"If-Match": '"0"'}
    )
    assert problem(refused) == (409, "notification_template_locked")
    assert (await world.call("GET", path, world.a, world.a.admin)).json()["locked"] is True


async def test_only_notification_admins_see_or_change_templates(world: World) -> None:
    looked = await world.call("GET", PATH, world.a, world.a.tech_b)
    assert looked.status_code == 403, looked.text
    changed = await world.call(
        "PUT", PATH, world.a, world.a.tech_b, json=_texts("Tech"), headers={"If-Match": '"0"'}
    )
    assert changed.status_code == 403, changed.text


async def test_ac4_the_shared_footer_is_saved_per_language_and_checked(world: World) -> None:
    path = "/notifications/layout/en"
    saved = await _put(world, {"header": "Acme IT", "footer": "Hello {{ recipient.name }}"}, path)
    assert saved.status_code == 200, saved.text
    refused = await _put(world, {"header": "", "footer": "{{ record.title }}"}, path)
    assert problem(refused) == (422, "validation_failed")


async def test_the_three_tables_are_isolated_by_rls(world: World) -> None:
    a, b = world.a, world.b
    saved = await _put(world, _texts("Tenant A"))
    assert saved.status_code == 200, saved.text
    await _put(world, {"header": "A only", "footer": ""}, "/notifications/layout/en")
    seen_by_b = (await world.call("GET", PATH, b, b.admin)).json()
    assert seen_by_b["is_default"] is True
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        for table in TABLES:
            assert await session.scalar(text(f"SELECT count(*) FROM {table}")) == 0  # noqa: S608 - fixed names
        assert (
            await session.execute(text("UPDATE notification_templates SET body = 'x'"))
        ).rowcount == 0
        assert (
            await session.execute(text("UPDATE notification_layouts SET footer = 'x'"))
        ).rowcount == 0
    with pytest.raises(Exception, match="row-level security"):
        async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
            await session.execute(
                text(
                    "INSERT INTO notification_templates (id, tenant_id, event_code, language,"
                    " subject, body, in_app, default_hash) VALUES (gen_random_uuid(), :t,"
                    " 'incident.assigned', 'en', 's', 'b', 'i', repeat('0', 64))"
                ),
                {"t": a.tenant},
            )
    await _reset(world)
