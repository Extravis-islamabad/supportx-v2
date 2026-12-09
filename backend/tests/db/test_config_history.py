"""Configuration history and restore (REQ-RUL-026, Release 1 slice 1). Real PostgreSQL.

- AC1: changing a rule's condition shows a difference with the old and the new condition.
- AC2: restoring the previous version brings it back and records the restore; If-Match as for
  any change (a stale version is a 409); a version that no longer passes today's checks is
  refused with its labelled reason and nothing is saved.
- AC3: each change has an audit entry with the actor, the time and the object.
- A rule saved before its history was recorded starts with a baseline at its first change.
- A gap (a save written without its history) is never bridged; a reorder keeps the chain.
- Another tenant's rule is not found.
"""

import json
import uuid
from typing import Any

import pytest

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_automation_api import add_rule, set_
from tests.db.test_incidents_api import CONSOLE, Org, World, problem

pytestmark = [pytest.mark.db, pytest.mark.valkey, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, used by name

RULES = "/automation/rules"


def _contains(word: str) -> dict[str, Any]:
    return {"field": "subject", "op": "contains", "value": word}


async def _patch(world: World, org: Org, rule: str, version: int, **body: Any) -> Any:  # noqa: ANN401 - response
    return await world.call(
        "PATCH",
        f"{RULES}/{rule}",
        org,
        org.admin,
        json=body,
        headers={"If-Match": f'"{version}"', **CONSOLE},
    )


async def _restore(world: World, org: Org, rule: str, version: int, current: int) -> Any:  # noqa: ANN401 - response
    return await world.call(
        "POST",
        f"{RULES}/{rule}/history/{version}/restore",
        org,
        org.admin,
        headers={"If-Match": f'"{current}"', **CONSOLE},
    )


async def test_req_rul_026_a_rule_s_versions_difference_and_restore(world: World) -> None:
    a = world.a
    rule = await add_rule(
        world,
        a,
        name=f"History {uuid.uuid4().hex[:6]}",
        conditions=_contains("laptop"),
        actions=[set_("priority", "p2")],
    )
    changed = await _patch(world, a, rule["id"], rule["version"], conditions=_contains("printer"))
    assert changed.status_code == 200, changed.text
    listed = await world.call("GET", f"{RULES}/{rule['id']}/history", a, a.admin)
    assert listed.status_code == 200, listed.text
    versions = listed.json()["versions"]
    assert [(v["kind"], v["changed"]) for v in versions] == [
        ("updated", ["conditions"]),
        ("created", []),
    ]
    assert versions[0]["actor_id"] == str(a.admin)
    # AC1: the first version against today's: the old and the new condition.
    first = versions[-1]["version"]
    shown = await world.call("GET", f"{RULES}/{rule['id']}/history/{first}", a, a.admin)
    assert shown.status_code == 200, shown.text
    differences = {d["field"]: d for d in shown.json()["differences"]}
    assert set(differences) == {"conditions"}
    assert differences["conditions"]["version_value"]["value"] == "laptop"
    assert differences["conditions"]["current_value"]["value"] == "printer"
    # AC2: If-Match as for any change, then the restore, recorded as one.
    stale = await _restore(world, a, rule["id"], first, rule["version"])
    assert problem(stale)[0] == 409
    back = await _restore(world, a, rule["id"], first, changed.json()["version"])
    assert back.status_code == 200, back.text
    assert back.json()["conditions"]["value"] == "laptop"
    newest = (await world.call("GET", f"{RULES}/{rule['id']}/history", a, a.admin)).json()[
        "versions"
    ][0]
    assert (newest["kind"], newest["restored_from"], newest["changed"]) == (
        "restored",
        first,
        ["conditions"],
    )
    # AC3: an audit entry for each change, with the actor and the rule.
    audited = await world.sql(
        "SELECT action, actor_id::text AS actor, details FROM audit_entries"
        " WHERE tenant_id = $1 AND object_type = 'business_rule' AND object_id = $2"
        " AND outcome = 'done' ORDER BY occurred_at, id",  # the refused 409 is logged as refused
        a.tenant,
        rule["id"],
    )
    assert [(r["action"], r["actor"]) for r in audited] == [
        ("automation.rule_created", str(a.admin)),
        ("automation.rule_changed", str(a.admin)),
        ("automation.rule_restored", str(a.admin)),
    ]
    details = audited[-1]["details"]
    details = json.loads(details) if isinstance(details, str) else details
    assert details["restored_version"] == first


async def test_a_version_that_no_longer_passes_is_refused_and_nothing_is_saved(
    world: World,
) -> None:
    a = world.a
    rule = await add_rule(
        world,
        a,
        name=f"Outdated {uuid.uuid4().hex[:6]}",
        conditions=_contains("laptop"),
        actions=[set_("priority", "p2")],
    )
    changed = await _patch(world, a, rule["id"], rule["version"], conditions=_contains("printer"))
    assert changed.status_code == 200, changed.text
    # As if version 1 named a field removed since (this test's own rule's history).
    await world.sql(
        "UPDATE field_changes SET old_value = $3::jsonb WHERE tenant_id = $1 AND record_id = $2"
        " AND kind = 'updated' AND field = 'conditions'",
        a.tenant,
        uuid.UUID(rule["id"]),
        json.dumps({"field": "gone_field", "op": "eq", "value": 1}),
    )
    current = changed.json()["version"]
    refused = await _restore(world, a, rule["id"], rule["version"], current)
    assert refused.status_code == 422, refused.text
    listed = await world.call("GET", RULES, a, a.admin, params={"record_type": "incident"})
    fresh = next(r for r in listed.json() if r["id"] == rule["id"])
    assert (fresh["version"], fresh["conditions"]["value"]) == (current, "printer")  # unchanged
    missing = await _restore(world, a, rule["id"], 999, current)
    assert problem(missing) == (404, "config_version_not_found")


async def test_a_rule_saved_before_history_starts_with_a_baseline(world: World) -> None:
    a = world.a
    rule = await add_rule(
        world,
        a,
        name=f"Older {uuid.uuid4().hex[:6]}",
        conditions=_contains("laptop"),
        actions=[set_("priority", "p2")],
    )
    # As if made before this release: no history at all (this test's own rule).
    await world.sql(
        "DELETE FROM field_changes WHERE tenant_id = $1 AND record_id = $2",
        a.tenant,
        uuid.UUID(rule["id"]),
    )
    changed = await _patch(world, a, rule["id"], rule["version"], conditions=_contains("mouse"))
    assert changed.status_code == 200, changed.text
    versions = (await world.call("GET", f"{RULES}/{rule['id']}/history", a, a.admin)).json()[
        "versions"
    ]
    assert [v["kind"] for v in versions] == ["updated", "baseline"]
    assert versions[1]["version"] == rule["version"]
    back = await _restore(world, a, rule["id"], rule["version"], changed.json()["version"])
    assert back.status_code == 200, back.text
    assert back.json()["conditions"]["value"] == "laptop"


async def test_another_tenant_s_rule_history_is_not_found(world: World) -> None:
    a, b = world.a, world.b
    rule = await add_rule(
        world, a, name=f"Mine {uuid.uuid4().hex[:6]}", actions=[set_("priority", "p2")]
    )
    other = await world.call("GET", f"{RULES}/{rule['id']}/history", b, b.admin)
    assert other.status_code == 404
    taken = await _restore(world, b, rule["id"], rule["version"], rule["version"])
    assert taken.status_code == 404


async def test_a_save_without_history_is_a_gap_never_bridged(world: World) -> None:
    a = world.a
    rule = await add_rule(
        world,
        a,
        name=f"Gap {uuid.uuid4().hex[:6]}",
        conditions=_contains("laptop"),
        actions=[set_("priority", "p2")],
    )
    changed = await _patch(world, a, rule["id"], rule["version"], conditions=_contains("mouse"))
    assert changed.status_code == 200, changed.text
    # A write some other way (as a bulk change or a migration would): no history for it.
    await world.sql(
        "UPDATE business_rules SET version = version + 1, conditions = $3::jsonb"
        " WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(rule["id"]),
        json.dumps(_contains("keyboard")),
    )
    got = (await world.call("GET", f"{RULES}/{rule['id']}/history", a, a.admin)).json()
    assert (got["versions"], got["gap"]) == ([], True)  # nothing rebuilt across the gap
    unknown = await _restore(world, a, rule["id"], rule["version"], changed.json()["version"] + 1)
    assert problem(unknown) == (404, "config_version_not_found")


async def test_a_reorder_keeps_the_versions_contiguous(world: World) -> None:
    a = world.a
    first = await add_rule(
        world, a, name=f"One {uuid.uuid4().hex[:6]}", actions=[set_("priority", "p2")]
    )
    second = await add_rule(
        world, a, name=f"Two {uuid.uuid4().hex[:6]}", actions=[set_("priority", "p3")]
    )
    listed = await world.call("GET", RULES, a, a.admin, params={"record_type": "incident"})
    ids = [r["id"] for r in listed.json()]
    ids.remove(second["id"])
    ids.insert(ids.index(first["id"]), second["id"])
    moved = await world.call(
        "PUT",
        f"{RULES}-order",
        a,
        a.admin,
        json={"record_type": "incident", "ids": ids},
        headers=CONSOLE,
    )
    assert moved.status_code == 200, moved.text
    got = (await world.call("GET", f"{RULES}/{first['id']}/history", a, a.admin)).json()
    assert (got["gap"], [v["kind"] for v in got["versions"]]) == (False, ["created"])


async def test_a_redacted_secret_is_never_restored_as_its_placeholder(world: World) -> None:
    """The coordinator: restore refuses a version holding a redacted value, never writes it."""
    a = world.a
    rule = await add_rule(
        world,
        a,
        name=f"Secret {uuid.uuid4().hex[:6]}",
        conditions=_contains("laptop"),
        actions=[set_("priority", "p2")],
    )
    changed = await _patch(world, a, rule["id"], rule["version"], conditions=_contains("printer"))
    assert changed.status_code == 200, changed.text
    # As if version 1 had held a secret (history keeps only the placeholder).
    await world.sql(
        "UPDATE field_changes SET old_value = $3::jsonb WHERE tenant_id = $1 AND record_id = $2"
        " AND kind = 'updated' AND field = 'conditions'",
        a.tenant,
        uuid.UUID(rule["id"]),
        json.dumps(
            {"field": "subject", "op": "contains", "value": "x", "api_key": {"redacted": True}}
        ),
    )
    refused = await _restore(world, a, rule["id"], rule["version"], changed.json()["version"])
    assert problem(refused) == (422, "config_version_redacted")
    listed = await world.call("GET", RULES, a, a.admin, params={"record_type": "incident"})
    fresh = next(r for r in listed.json() if r["id"] == rule["id"])
    assert fresh["version"] == changed.json()["version"]  # nothing written
    assert "redacted" not in json.dumps(fresh)
