"""WP-048a S3 over HTTP and across the 0231 upgrade (REQ-ASG-013, REQ-RUL-027, REQ-RUL-031).

Real PostgreSQL and Valkey, the incidents test world (two organisations, groups GA = {A, C} and
GB = {B, C}, sites S1 and S2; the seeded requester belongs to S1). Proves:

- ASG-013: with no rule, entry point or category, a record goes to the first active group serving
  its site (by name); the run log and the history say so; a category group still wins and says
  whether it serves the site.
- RUL-031: an area right (`incidents.manage_automation`) writes its own type's definitions only,
  judged by the STORED record type whatever the body says; the cross-area set-up and
  `start_workflow` stay with `automation.manage`; routing checks its author's field access.
- Lane B's snapshot: 0230 -> 0231 changes no role's automation decisions (a throwaway database of
  its own, migrated in the test).
- RUL-027: three failures of one trigger within the hour tell its admins once.
- The run log: filtered, by area, refused without a right, tenant-isolated.

The upgrade snapshot runs synchronously (alembic drives its own event loop), so the asyncio and
Valkey marks are on the world tests only (`in_world`).
"""

import asyncio
import functools
import uuid
from collections.abc import Callable, Mapping
from typing import Any, TypeVar

import asyncpg
import pytest
from sqlalchemy import text

from app.core.database import Database, create_engine
from app.core.tenancy import TenantContext
from app.modules.automation.service.access import (
    AREA_RIGHTS,
    MANAGE,
    VIEW,
    may_manage,
    may_read,
)
from app.modules.automation.service.failure_notifications import ADMINS, FAILING, SOURCE
from app.modules.identity_access import Subject, subject_for
from app.modules.identity_access.domain import support_access
from app.shared.events import EventEnvelope
from app.shared.notifications.ports import RecordAccess
from conftest import assign_system_role, create_tenant
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_automation_api import add_routing, category, set_, switch_on
from tests.db.test_automation_triggers_api import add_trigger, drain, note
from tests.db.test_incidents_api import CONSOLE, Org, World, problem, role
from tests.db.test_users_api import seed_users
from tests.db.test_workflow_trigger_action import NOTE_THEN_END, _start, _workflow
from tooling import db_testing
from tooling.route_permissions import PERMISSION_PREFIX, access_table, build_app

pytestmark = [pytest.mark.db]
__all__ = ["module_world", "shared_world"]  # the fixtures, used by name


Test = TypeVar("Test", bound=Callable[..., Any])


def in_world(test: Test) -> Test:
    """The marks of a test on the module's shared incidents world (Valkey, the module loop)."""
    marked: Test = pytest.mark.valkey(MODULE_LOOP(test))
    return marked


INCIDENT_AREA = "incidents.manage_automation"
CHANGE_AREA = "changes.manage_automation"
RECORD_TYPES = ("incident", "service_request", "problem", "change")


def _match(version: int) -> dict[str, str]:
    return {"If-Match": f'"{version}"'}


async def _area_user(
    world: World, org: Org, user: uuid.UUID, *grants: tuple[str, str]
) -> uuid.UUID:
    """`user` gets a custom role holding exactly `grants` (on top of their technician role)."""
    made = await role(world, org, f"Area {uuid.uuid4().hex[:6]}", list(grants))
    given = await world.call("PUT", f"/users/{user}/roles/{made}", org, org.admin)
    assert given.status_code == 204, given.text
    return made


async def _incident_area_user(world: World, org: Org) -> uuid.UUID:
    """Tech B with `incidents.manage_automation` (+ incidents.view) and no automation.* right."""
    await _area_user(world, org, org.tech_b, (INCIDENT_AREA, "all"), ("incidents.view", "all"))
    return org.tech_b


def _refuse_rule(record_type: str, name: str) -> dict[str, Any]:
    """A draft business rule that is valid for every work item type (it never runs)."""
    return {
        "record_type": record_type,
        "name": name,
        "events": ["create"],
        "state": "draft",
        "actions": [{"kind": "refuse", "message": {"en": "Not now"}}],
    }


async def _made(world: World, org: Org, path: str, body: dict[str, Any]) -> dict[str, Any]:
    created = await world.call("POST", path, org, org.admin, json=body)
    assert created.status_code == 201, created.text
    return dict(created.json())


async def _definitions(world: World, org: Org, record_type: str) -> dict[str, dict[str, Any]]:
    """One draft rule, routing rule and trigger of `record_type`, made by the tenant admin."""
    return {
        "rules": await _made(
            world, org, "/automation/rules", _refuse_rule(record_type, f"{record_type} rule")
        ),
        "routing": await _made(
            world,
            org,
            "/automation/routing",
            {
                "record_type": record_type,
                "name": f"{record_type} routing",
                "group_id": str(org.ga),
                "state": "draft",
            },
        ),
        "triggers": await _made(
            world,
            org,
            "/automation/triggers",
            {
                "record_type": record_type,
                "name": f"{record_type} trigger",
                "events": ["created"],
                "state": "draft",
                "actions": [note("A note.")],
            },
        ),
    }


def _codes(response: Any) -> list[tuple[str, str, dict[str, Any]]]:  # noqa: ANN401 - httpx.Response
    assert response.status_code == 422, response.text
    return [(e["field"], e["code"], e.get("params") or {}) for e in response.json()["errors"]]


# --- 1. ASG-013: routing by site ------------------------------------------------------------------


async def _group(world: World, org: Org, name: str, sites: list[uuid.UUID]) -> dict[str, Any]:
    made = await world.call(
        "POST",
        "/organization/groups",
        org,
        org.admin,
        json={"name": name, "site_ids": [str(s) for s in sites]},
    )
    assert made.status_code == 201, made.text
    return dict(made.json())


def _routing_entries(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        h["automation"]
        for h in history
        if h.get("source") == "rule" and (h.get("automation") or {}).get("kind") == "routing"
    ]


async def _routing_run(world: World, org: Org, item: dict[str, Any]) -> dict[str, Any]:
    runs = await world.call(
        "GET", "/automation/runs", org, org.admin, params={"record_id": item["id"]}
    )
    assert runs.status_code == 200, runs.text
    (run,) = [r for r in runs.json() if r["kind"] == "routing"]
    return dict(run)


@in_world
async def test_req_asg_013_no_rule_or_category_routes_to_the_first_active_group_serving_the_site(
    world: World,
) -> None:
    """The site step: first active group serving the record's site by name; a disabled one is
    passed over. The run names the site and that the group serves it; history says `site`."""
    org = world.a
    disabled = await _group(world, org, "Aardvark S1 desk", [org.s1])  # first by name, but off
    off = await world.call(
        "PATCH",
        f"/organization/groups/{disabled['id']}",
        org,
        org.admin,
        json={"disabled": True},
        headers=_match(disabled["version"]),
    )
    assert off.status_code == 200, off.text
    beacon = await _group(world, org, "Beacon S1 desk", [org.s1])
    await _group(world, org, "Zephyr S1 desk", [org.s1])
    await _group(world, org, "Elsewhere desk", [org.s2])

    item = await world.create(org, org.admin)
    assert item["site_id"] == str(org.s1)  # the requester's only site
    assert item["group_id"] == beacon["id"]
    run = await _routing_run(world, org, item)
    assert run["outcome"] == "site"
    assert run["detail"] == {
        "group_id": beacon["id"],
        "site_id": str(org.s1),
        "serves_site": True,
    }
    (entry,) = _routing_entries(await world.history(org, item))
    assert entry["reason"] == "site"
    assert entry["serves_site"] is True


@in_world
async def test_req_asg_013_a_category_group_still_wins_and_says_it_does_not_serve_the_site(
    world: World,
) -> None:
    """The coordinator's Q1: the category's group is chosen even when it does not serve the
    record's site, and the explain line says so (`serves_site: false`)."""
    org = world.a
    await _group(world, org, "Beacon S1 desk", [org.s1])
    network = await category(world, org, "Network", org.gb)  # GB serves no site
    item = await world.create(org, org.admin, category_id=network)
    assert item["group_id"] == str(org.gb)
    run = await _routing_run(world, org, item)
    assert run["outcome"] == "category"
    assert run["detail"]["serves_site"] is False
    assert run["detail"]["site_id"] == str(org.s1)
    (entry,) = _routing_entries(await world.history(org, item))
    assert (entry["reason"], entry["serves_site"]) == ("category", False)
    # A category group that does serve the site says so too.
    served = await _group(world, org, "Category S1 desk", [org.s1])
    printers = await category(world, org, "Printers", uuid.UUID(served["id"]))
    other = await world.create(org, org.admin, category_id=printers)
    assert other["group_id"] == served["id"]
    (entry,) = _routing_entries(await world.history(org, other))
    assert (entry["reason"], entry["serves_site"]) == ("category", True)


# --- 2. RUL-031: an area right writes its own type's definitions only ----------------------------


@in_world
async def test_req_rul_031_an_incident_area_admin_is_refused_every_write_to_a_change_definition(
    world: World,
) -> None:
    """Lane B's condition 1: the area of an existing definition is its STORED record type,
    never the body's. Every write path to a change definition is refused, the definitions stay
    as they were, and the same user writes incident definitions."""
    org = world.a
    user = await _incident_area_user(world, org)
    change = await _definitions(world, org, "change")
    refused: dict[str, tuple[int, str]] = {}
    for kind, item_id in (
        ("rules", change["rules"]["id"]),
        ("routing", change["routing"]["id"]),
        ("triggers", change["triggers"]["id"]),
    ):
        version = change[kind]["version"]
        plain = await world.call(
            "PATCH",
            f"/automation/{kind}/{item_id}",
            org,
            user,
            json={"name": "Taken over"},
            headers=_match(version),
        )
        refused[f"PATCH {kind}"] = problem(plain)
        # The body naming the user's own area changes nothing: the patch has no record type
        # (422, extra field) and the stored type decides anyway.
        claimed = await world.call(
            "PATCH",
            f"/automation/{kind}/{item_id}",
            org,
            user,
            json={"name": "Taken over", "record_type": "incident"},
            headers=_match(version),
        )
        assert claimed.status_code in {403, 422}, claimed.text
        gone = await world.call(
            "DELETE", f"/automation/{kind}/{item_id}", org, user, headers=_match(version)
        )
        refused[f"DELETE {kind}"] = problem(gone)
        ordered = await world.call(
            "PUT",
            f"/automation/{kind}-order",
            org,
            user,
            json={"record_type": "change", "ids": [item_id]},
        )
        refused[f"ORDER change {kind}"] = problem(ordered)
        # The user's own type, listing the change definition: it is not one of incident's.
        smuggled = await world.call(
            "PUT",
            f"/automation/{kind}-order",
            org,
            user,
            json={"record_type": "incident", "ids": [item_id]},
        )
        assert problem(smuggled) in {(409, "order_out_of_date"), (403, "permission_denied")}
    created = {
        "rules": _refuse_rule("change", "New change rule"),
        "routing": {
            "record_type": "change",
            "name": "New change routing",
            "group_id": str(org.ga),
            "state": "draft",
        },
        "triggers": {
            "record_type": "change",
            "name": "New change trigger",
            "events": ["created"],
            "state": "draft",
            "actions": [note("A note.")],
        },
    }
    for kind, body in created.items():
        refused[f"POST {kind}"] = problem(
            await world.call("POST", f"/automation/{kind}", org, user, json=body)
        )
    refused["PUT transition"] = problem(
        await world.call(
            "PUT",
            "/automation/transitions/close",
            org,
            user,
            params={"record_type": "change"},
            json={},
            headers=_match(0),
        )
    )
    refused["DELETE transition"] = problem(
        await world.call(
            "DELETE",
            "/automation/transitions/close",
            org,
            user,
            params={"record_type": "change"},
            headers=_match(1),
        )
    )
    assert refused == dict.fromkeys(refused, (403, "permission_denied")), refused
    # Reading another area's set-up needs automation.view (or that area's right).
    read = await world.call("GET", "/automation/rules", org, user, params={"record_type": "change"})
    assert problem(read) == (403, "permission_denied")
    # Nothing changed: same name, version and type; none removed.
    for kind, table in (
        ("rules", "business_rules"),
        ("routing", "routing_rules"),
        ("triggers", "automation_triggers"),
    ):
        (row,) = await world.sql(
            f"SELECT name, version, record_type, deleted_at FROM {table}"  # noqa: S608 - fixed table names
            " WHERE tenant_id = $1 AND id = $2",
            org.tenant,
            uuid.UUID(change[kind]["id"]),
        )
        assert (row["name"], row["version"], row["record_type"], row["deleted_at"]) == (
            change[kind]["name"],
            change[kind]["version"],
            "change",
            None,
        )
    transitions = await world.sql(
        "SELECT count(*) AS n FROM transition_settings WHERE tenant_id = $1 AND record_type = $2",
        org.tenant,
        "change",
    )
    assert transitions[0]["n"] == 0


@in_world
async def test_req_rul_031_the_incident_area_admin_writes_incident_definitions(
    world: World,
) -> None:
    """The negative control: the same area right creates, changes, orders and removes its own
    type's rules, routing, triggers and transition settings, and reads its own set-up."""
    org = world.a
    user = await _incident_area_user(world, org)
    bodies: dict[str, dict[str, Any]] = {
        "rules": _refuse_rule("incident", "Incident rule"),
        "routing": {
            "record_type": "incident",
            "name": "Incident routing",
            "group_id": str(org.ga),
            "state": "draft",
        },
        "triggers": {
            "record_type": "incident",
            "name": "Incident trigger",
            "events": ["created"],
            "state": "draft",
            "actions": [note("A note.")],
        },
    }
    for kind, body in bodies.items():
        listed = await world.call(
            "GET", f"/automation/{kind}", org, user, params={"record_type": "incident"}
        )
        assert listed.status_code == 200, (kind, listed.text)
        made = await world.call("POST", f"/automation/{kind}", org, user, json=body)
        assert made.status_code == 201, (kind, made.text)
        item = made.json()
        renamed = await world.call(
            "PATCH",
            f"/automation/{kind}/{item['id']}",
            org,
            user,
            json={"name": f"{body['name']} renamed"},
            headers=_match(item["version"]),
        )
        assert renamed.status_code == 200, (kind, renamed.text)
        ordered = await world.call(
            "PUT",
            f"/automation/{kind}-order",
            org,
            user,
            json={"record_type": "incident", "ids": [item["id"]]},
        )
        assert ordered.status_code == 200, (kind, ordered.text)
        gone = await world.call(
            "DELETE",
            f"/automation/{kind}/{item['id']}",
            org,
            user,
            headers=_match(renamed.json()["version"]),
        )
        assert gone.status_code == 204, (kind, gone.text)
    saved = await world.call(
        "PUT",
        "/automation/transitions/close",
        org,
        user,
        params={"record_type": "incident"},
        json={"roles": ["tenant_admin"]},
        headers=_match(0),
    )
    assert saved.status_code == 200, saved.text
    reset = await world.call(
        "DELETE",
        "/automation/transitions/close",
        org,
        user,
        params={"record_type": "incident"},
        headers=_match(saved.json()["version"]),
    )
    assert reset.status_code == 204, reset.text


@in_world
async def test_req_rul_031_a_patch_never_changes_a_definitions_record_type(world: World) -> None:
    """Lane B's condition 2 is met by never moving a definition between areas: even
    `automation.manage` cannot PATCH a record type (422), and the stored type stays."""
    org = world.a
    change = await _definitions(world, org, "change")
    for kind, table in (
        ("rules", "business_rules"),
        ("routing", "routing_rules"),
        ("triggers", "automation_triggers"),
    ):
        moved = await world.call(
            "PATCH",
            f"/automation/{kind}/{change[kind]['id']}",
            org,
            org.admin,
            json={"record_type": "incident"},
            headers=_match(change[kind]["version"]),
        )
        assert moved.status_code == 422, (kind, moved.text)
        (row,) = await world.sql(
            f"SELECT record_type FROM {table} WHERE tenant_id = $1 AND id = $2",  # noqa: S608 - fixed table names
            org.tenant,
            uuid.UUID(change[kind]["id"]),
        )
        assert row["record_type"] == "change"


# --- 3. Cross-area set-up stays with automation.manage --------------------------------------------


@in_world
async def test_req_rul_031_cross_area_settings_need_automation_manage(world: World) -> None:
    """Routing settings (the fallback group) and a group's auto-assignment are not one type's:
    an area right is refused both; `automation.manage` saves both."""
    org = world.a
    user = await _incident_area_user(world, org)
    settings = await world.call(
        "GET", "/automation/routing-settings", org, user, params={"record_type": "incident"}
    )
    assert settings.status_code == 200, settings.text  # its own type's set-up reads
    refused = await world.call(
        "PUT",
        "/automation/routing-settings",
        org,
        user,
        params={"record_type": "incident"},
        json={"fallback_group_id": str(org.ga)},
        headers={"If-Match": settings.headers["ETag"]},
    )
    assert problem(refused) == (403, "permission_denied")
    current = await world.call("GET", f"/automation/groups/{org.ga}/assignment", org, org.admin)
    assignment = await world.call(
        "PUT",
        f"/automation/groups/{org.ga}/assignment",
        org,
        user,
        json={"enabled": True},
        headers={"If-Match": current.headers["ETag"]},
    )
    assert problem(assignment) == (403, "permission_denied")

    saved = await world.call(
        "PUT",
        "/automation/routing-settings",
        org,
        org.admin,
        params={"record_type": "incident"},
        json={"fallback_group_id": str(org.ga)},
        headers={"If-Match": settings.headers["ETag"]},
    )
    assert saved.status_code == 200, saved.text
    await switch_on(world, org, org.ga)  # asserts 200 for the tenant admin


# --- 4. start_workflow needs automation.manage ---------------------------------------------------


@in_world
async def test_req_rul_031_only_automation_manage_saves_a_start_workflow_action(
    world: World,
) -> None:
    """Lane B's condition 3: a workflow can call out, so an area right may not save a trigger
    that starts one, on create or on update (422 `automation_action_needs_manage`)."""
    org = world.a
    user = await _incident_area_user(world, org)
    flow = await _workflow(world, org, NOTE_THEN_END, run_as=org.tech_a)
    expected = ("body.actions", "automation_action_needs_manage", {"action": "start_workflow"})
    body = {
        "record_type": "incident",
        "name": "Starts a flow",
        "events": ["created"],
        "state": "draft",
        "actions": [_start(flow)],
    }
    created = await world.call("POST", "/automation/triggers", org, user, json=body)
    assert expected in _codes(created)
    mine = await world.call(
        "POST",
        "/automation/triggers",
        org,
        user,
        json={**body, "name": "Notes only", "actions": [note("A note.")]},
    )
    assert mine.status_code == 201, mine.text
    updated = await world.call(
        "PATCH",
        f"/automation/triggers/{mine.json()['id']}",
        org,
        user,
        json={"actions": [note("A note."), _start(flow)]},
        headers=_match(mine.json()["version"]),
    )
    assert expected in _codes(updated)
    # automation.manage may.
    allowed = await world.call("POST", "/automation/triggers", org, org.admin, json=body)
    assert allowed.status_code == 201, allowed.text
    assert [a["kind"] for a in allowed.json()["actions"]] == ["start_workflow"]


# --- 5. Routing checks its author's field access -------------------------------------------------


async def _custom_field(world: World, org: Org, name: str) -> str:
    made = await world.call(
        "POST",
        "/custom-fields",
        org,
        org.admin,
        json={"entity": "incident", "field_type": "text", "labels": {"en": name}},
        headers=CONSOLE,
    )
    assert made.status_code == 201, made.text
    return f"custom.{made.json()['key']}"


async def _withhold(world: World, org: Org, role_id: uuid.UUID, field: str, mode: str) -> None:
    """An ADR-047 field rule on `role_id` (written directly, as the field-access tests do)."""
    await world.sql(
        "INSERT INTO role_field_access (id, tenant_id, role_id, record_type, field, mode)"
        " VALUES (gen_random_uuid(), $1, $2, 'incident', $3, $4)",
        org.tenant,
        role_id,
        field,
        mode,
    )
    await world.app.state.policy.invalidate(org.tenant)
    # The compiled subjects are also kept in Valkey (as test_field_access_api clears them).
    client = world.app.state.policy.cache.client
    prefix = world.app.state.settings.valkey_key_prefix
    keys = [k async for k in client.scan_iter(match=f"{prefix}*")]
    if keys:
        await client.delete(*keys)


@in_world
async def test_req_rul_031_routing_refuses_a_field_its_author_may_not_see(world: World) -> None:
    """Lane B's gap: routing now checks its author like rules and triggers (ADR-047 §8).

    A plain custom field the author's role hides: 422 `field_not_permitted` {field} on create
    and on update; the admin, who sees the field in clear, saves the same conditions. A sealed
    field is no longer a case here: since option A (2026-12-06) no automation definition may
    name one, for any author (`automation_field_sealed`, test_automation_sealed_fields.py).
    """
    org = world.a
    field = await _custom_field(world, org, "Codename")
    await _area_user(world, org, org.tech_b, (INCIDENT_AREA, "all"), ("incidents.view", "all"))
    # Clearest wins (ADR-047 §3): a field is withheld only when EVERY role the author holds has
    # a rule for it, so the technician role tech B also holds gets the same rule.
    held = await world.sql(
        "SELECT role_id FROM user_roles WHERE tenant_id = $1 AND user_id = $2",
        org.tenant,
        org.tech_b,
    )
    for row in held:
        await _withhold(world, org, row["role_id"], field, "hidden")
    body = {
        "record_type": "incident",
        "name": "By the field",
        "conditions": {"field": field, "op": "eq", "value": "Z9"},
        "group_id": str(org.ga),
        "state": "draft",
    }
    expected = ("body.conditions", "field_not_permitted", {"field": field})
    created = await world.call("POST", "/automation/routing", org, org.tech_b, json=body)
    assert _codes(created) == [expected]
    # Made by the admin, who sees the field: the author may not change it either (the merged
    # conditions still name the field), not even its name alone.
    rule = await add_routing(world, org, **{k: v for k, v in body.items() if k != "record_type"})
    renamed = await world.call(
        "PATCH",
        f"/automation/routing/{rule['id']}",
        org,
        org.tech_b,
        json={"name": "Renamed"},
        headers=_match(rule["version"]),
    )
    assert _codes(renamed) == [expected]
    by_admin = await world.call(
        "PATCH",
        f"/automation/routing/{rule['id']}",
        org,
        org.admin,
        json={"name": "Renamed"},
        headers=_match(rule["version"]),
    )
    assert by_admin.status_code == 200, by_admin.text
    # Without the field the area author saves fine.
    plain = await world.call(
        "POST",
        "/automation/routing",
        org,
        org.tech_b,
        json={**body, "conditions": {"field": "urgency", "op": "eq", "value": "high"}},
    )
    assert plain.status_code == 201, plain.text


# --- 6. Lane B's snapshot: 0230 -> 0231 changes no role's automation decisions -------------------

BEFORE_UPGRADE = "0230"
UPGRADE = "0231"
PREFIX = "/api/v1/automation"
# The automation routes by what the service decides after the route's permission check.
AREA_WRITES = frozenset(
    {
        *(
            f"{method} {PREFIX}/{kind}{suffix}"
            for kind, param in (
                ("rules", "rule_id"),
                ("routing", "rule_id"),
                ("triggers", "trigger_id"),
            )
            for method, suffix in (
                ("POST", ""),
                ("PATCH", f"/{{{param}}}"),
                ("DELETE", f"/{{{param}}}"),
                # REQ-RUL-026: history, a version and its restore need the area's manage right.
                ("GET", f"/{{{param}}}/history"),
                ("GET", f"/{{{param}}}/history/{{version}}"),
                ("POST", f"/{{{param}}}/history/{{version}}/restore"),
            )
        ),
        *(f"PUT {PREFIX}/{kind}-order" for kind in ("rules", "routing", "triggers")),
        f"PUT {PREFIX}/transitions/{{action}}",
        f"DELETE {PREFIX}/transitions/{{action}}",
    }
)
AREA_READS = frozenset(
    f"GET {PREFIX}/{path}"
    for path in (
        "fields",
        "trigger-events",
        "rules",
        "routing",
        "routing-settings",
        "triggers",
        "transitions",
        "run-log",
    )
)
CROSS_WRITES = frozenset(
    {f"PUT {PREFIX}/routing-settings", f"PUT {PREFIX}/groups/{{group_id}}/assignment"}
)
PLAIN_READS = frozenset(
    {
        f"GET {PREFIX}/groups/{{group_id}}/assignment",
        f"GET {PREFIX}/loop-stops",
        f"GET {PREFIX}/runs",
    }
)
WRITES = AREA_WRITES | CROSS_WRITES
# Before S3 (the committed map at 0230): every write `automation.manage`, every read
# `automation.view`. The run log is new in S3; its old counterpart is the per-record log
# (`GET /automation/runs`, automation.view), so that is its "before".
BEFORE_S3 = {
    route: MANAGE if route in WRITES else VIEW for route in WRITES | AREA_READS | PLAIN_READS
}
AUTOMATION_KEYS = (MANAGE, VIEW, *AREA_RIGHTS.values())
# (role label, technician-scope answer); the custom role holds automation.view only.
CAST = ("service_desk_manager", "tenant_admin", "technician", "automation_view_only")


@functools.cache
def _route_keys() -> dict[str, tuple[str, ...]]:
    """Every automation route but workflows and availability, with the keys it accepts now."""
    found: dict[str, tuple[str, ...]] = {}
    for route, access in access_table(build_app()).items():
        if not route.split(" ", 1)[1].startswith(PREFIX + "/") or "/workflows" in route:
            continue
        if "/availability" in route:
            assert access == "signed_in", route  # one's own availability: no automation right
            continue
        assert access.startswith(PERMISSION_PREFIX), (route, access)
        found[route] = tuple(access.removeprefix(PERMISSION_PREFIX).split(","))
    return found


def _decisions(subject: Subject) -> dict[tuple[str, str], tuple[bool, bool]]:
    """(route, record type) -> (allowed by the old rule, allowed now) for one compiled subject.

    Now: the route's own permission check (the route-permission map), then the service's check
    (`may_manage` on an area write, `may_read` on an area read; the cross-area writes and the
    other reads have only the route's). Before: the one key the route declared at 0230.
    """
    table: dict[tuple[str, str], tuple[bool, bool]] = {}
    for route, keys in _route_keys().items():
        for record_type in RECORD_TYPES:
            now = any(subject.holds(k) for k in keys)
            if route in AREA_WRITES:
                now = now and may_manage(subject, record_type)
            elif route in AREA_READS:
                now = now and may_read(subject, record_type)
            table[route, record_type] = (subject.holds(BEFORE_S3[route]), now)
    return table


async def _sql(url: str, statement: str, *args: Any) -> None:  # noqa: ANN401 - asyncpg args
    conn = await asyncpg.connect(url)
    try:
        await conn.execute(statement, *args)
    finally:
        await conn.close()


async def _snapshot_cast(
    database: db_testing.ThrowawayDatabase,
) -> dict[tuple[str, str], tuple[uuid.UUID, uuid.UUID]]:
    """Two tenants, one per technician-scope answer, each with one person per role in CAST."""
    cast: dict[tuple[str, str], tuple[uuid.UUID, uuid.UUID]] = {}
    for answer in ("group", "all"):
        tenant = await create_tenant(database.migrator_url, f"Snapshot {answer}")
        if answer == "all":
            await _sql(
                database.admin_url,
                "INSERT INTO access_settings (tenant_id, technician_scope, answered_at)"
                " VALUES ($1, 'all', now())",
                tenant,
            )
        people = await seed_users(
            database,
            tenant,
            [{"user_type": "technician", "display_name": f"{label} {answer}"} for label in CAST],
        )
        for label, person in zip(CAST, people, strict=True):
            cast[label, answer] = (tenant, person)
            if label != "automation_view_only":
                await assign_system_role(database.admin_url, tenant, person, label)
                continue
            role_id = uuid.uuid4()
            await _sql(
                database.admin_url,
                "INSERT INTO roles (id, tenant_id, key, name) VALUES ($1, $2, 'viewer', 'Viewer')",
                role_id,
                tenant,
            )
            await _sql(
                database.admin_url,
                "INSERT INTO role_permissions (tenant_id, role_id, permission, scope)"
                " VALUES ($1, $2, 'automation.view', 'all')",
                tenant,
                role_id,
            )
            await _sql(
                database.admin_url,
                "INSERT INTO user_roles (tenant_id, user_id, role_id) VALUES ($1, $2, $3)",
                tenant,
                person,
                role_id,
            )
            await _sql(
                database.admin_url,
                "UPDATE users SET roles_mapped_at = now() WHERE id = $1",
                person,
            )
    return cast


Snapshot = dict[
    tuple[str, str], tuple[dict[str, list[str]], dict[tuple[str, str], tuple[bool, bool]]]
]


async def _snapshot(
    database: db_testing.ThrowawayDatabase,
    cast: Mapping[tuple[str, str], tuple[uuid.UUID, uuid.UUID]],
) -> Snapshot:
    """Each person's compiled automation grants (with scopes) and route decisions, read now."""
    db = Database(create_engine(database.app_url, application_name="tests", use_null_pool=True))
    found: Snapshot = {}
    try:
        for key, (tenant, person) in cast.items():
            async with db.tenant_session(TenantContext(tenant)) as session:
                subject = await subject_for(session, tenant, person)
            grants = {
                k: sorted(str(g.scope) for g in subject.grants[k])
                for k in AUTOMATION_KEYS
                if k in subject.grants
            }
            found[key] = (grants, _decisions(subject))
    finally:
        await db.dispose()
    return found


@MODULE_LOOP
async def test_req_rul_031_upgrade_to_0231_changes_no_roles_automation_decisions(
    db_config: db_testing.DbTestConfig,
    world: World,
) -> None:
    """Lane B's blocking snapshot (#757 S3, condition "the snapshot").

    A throwaway database at 0230 with two tenants (technician scope "group" and "all"), each with
    a service desk manager, a tenant admin, a technician and a custom role holding only
    `automation.view`. Each person's subject is compiled at 0230 and again after the upgrade to
    0231; for every automation route (taken from the live route-permission map) and each R1
    record type the test records two decisions: the old rule (the route's single 0230 key) and
    the new one (the route's keys, then `may_manage` / `may_read` as the services check).

    Asserted: the compiled grants and decisions are the same before and after the upgrade (0231
    writes no role data), and for every person old == new (the area rights change nobody's
    access). The code is the same at both revisions, so the before/after comparison proves the
    migration touches no grants, and the old-vs-new comparison proves the rights themselves are
    a no-op for the built-in roles and a view-only custom role.
    """
    # The module's app is up, so the licensing module's entitlement service is installed: the
    # snapshot compiles subjects outside any request (alone, the test found none installed).
    del world
    # On the module's loop, as the other tests: shared caches bind to the loop that made them.
    database = await asyncio.to_thread(db_testing.create, db_config, migrate_to=BEFORE_UPGRADE)
    try:
        cast = await _snapshot_cast(database)
        before = await _snapshot(database, cast)
        await asyncio.to_thread(db_testing.migrate, database.migrator_url, UPGRADE)
        after = await _snapshot(database, cast)
    finally:
        await asyncio.to_thread(db_testing.destroy, db_config, database)

    # The classification covers the map's automation routes exactly (a new route fails here).
    assert set(_route_keys()) == set(BEFORE_S3), sorted(set(_route_keys()) ^ set(BEFORE_S3))
    assert before == after
    for key, (_, decisions) in after.items():
        changed = {d: v for d, v in decisions.items() if v[0] != v[1]}
        assert changed == {}, (key, changed)

    def now(label: str, answer: str) -> dict[tuple[str, str], bool]:
        return {d: v[1] for d, v in after[label, answer][1].items()}

    for answer in ("group", "all"):
        # The two service desk manager rows: everything, every area, as before.
        manager = now("service_desk_manager", answer)
        assert all(manager.values()), (answer, manager)
        held = after["service_desk_manager", answer][0]
        assert held[MANAGE] == held[VIEW] == ["all"], (answer, held)
        assert all(now("tenant_admin", answer).values()), answer
        assert not any(now("technician", answer).values()), answer
        # automation.view only: reads everywhere, writes nowhere.
        viewer = now("automation_view_only", answer)
        assert all(v for (route, _), v in viewer.items() if route not in WRITES), answer
        assert not any(v for (route, _), v in viewer.items() if route in WRITES), answer
        assert after["automation_view_only", answer][0] == {VIEW: ["all"]}, answer

    # Vendor support never holds an area right, as never automation.manage (no draft path).
    for right in (MANAGE, *AREA_RIGHTS.values()):
        decision = support_access.SUPPORT_ACCESS[right]
        assert decision == support_access.Never("no_draft_path"), right
        for access in ("view", "view_and_change"):
            assert right not in support_access.permissions_for(access), (right, access)


# --- 7. RUL-027: a trigger that keeps failing tells its admins once an hour ----------------------


async def _failing_trigger(world: World, org: Org, name: str) -> dict[str, Any]:
    """A trigger on `created` whose only action sets a group made inactive since: it fails."""
    spare = await world.call(
        "POST", "/organization/groups", org, org.admin, json={"name": f"{name} spare"}
    )
    assert spare.status_code == 201, spare.text
    trigger = await add_trigger(
        world,
        org,
        name=name,
        events=["created"],
        actions=[set_("group_id", spare.json()["id"], "overwrite")],
    )
    off = await world.call(
        "PATCH",
        f"/organization/groups/{spare.json()['id']}",
        org,
        org.admin,
        json={"disabled": True},
        headers=_match(spare.json()["version"]),
    )
    assert off.status_code == 200, off.text
    return trigger


async def _fail(world: World, org: Org, times: int) -> None:
    for n in range(times):
        await world.create(org, org.admin, subject=f"Failure {n}")
    await drain(world, org)


async def _alerts(world: World, org: Org, trigger_id: str) -> tuple[int, list[asyncpg.Record]]:
    runs = await world.sql(
        "SELECT count(*) AS n FROM automation_runs WHERE tenant_id = $1"
        " AND kind = 'failure_alert' AND automation_id = $2",
        org.tenant,
        uuid.UUID(trigger_id),
    )
    told = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'automation.rule.failing' ORDER BY id",
        org.tenant,
    )
    return int(runs[0]["n"]), list(told)


@in_world
async def test_req_rul_027_three_failures_in_an_hour_tell_the_admins_once(world: World) -> None:
    """Three failed runs of one trigger: one `automation.rule.failing` event and one
    `failure_alert` run naming the rule and its area only; a fourth failure within the hour
    tells nobody again. In the other tenant, a trigger failing twice tells nobody."""
    org = world.a
    trigger = await _failing_trigger(world, org, "Breaks")
    await _fail(world, org, 2)
    assert await _alerts(world, org, trigger["id"]) == (0, [])
    await _fail(world, org, 1)
    failed = await world.sql(
        "SELECT count(*) AS n FROM automation_runs WHERE tenant_id = $1 AND kind = 'trigger'"
        " AND outcome = 'failed' AND automation_id = $2",
        org.tenant,
        uuid.UUID(trigger["id"]),
    )
    assert failed[0]["n"] == 3
    runs, told = await _alerts(world, org, trigger["id"])
    assert (runs, len(told)) == (1, 1)
    envelope = EventEnvelope.model_validate_json(told[0]["envelope"])
    assert envelope.payload == {
        "automation_id": trigger["id"],
        "record_type": "incident",
        "failures": 3,
        "window_minutes": 60,
    }
    await _fail(world, org, 1)
    runs, told = await _alerts(world, org, trigger["id"])
    assert (runs, len(told)) == (1, 1)

    other = await _failing_trigger(world, world.b, "Breaks twice")
    await _fail(world, world.b, 2)
    assert await _alerts(world, world.b, other["id"]) == (0, [])


@in_world
async def test_req_rul_027_the_alert_goes_to_area_and_manage_holders_only(world: World) -> None:
    """Recipients: holders of the trigger's area right and of `automation.manage`, de-duplicated
    and checked again at send time. A holder of another area's right is not told. Vendor support
    holds neither right (the snapshot test asserts their decisions), so is never a holder."""
    org = world.a
    await _incident_area_user(world, org)  # tech B: incidents' area
    await _area_user(world, org, org.tech_c, (CHANGE_AREA, "all"))  # tech C: changes' area
    trigger = await _failing_trigger(world, org, "Breaks")
    await _fail(world, org, 3)
    _, told = await _alerts(world, org, trigger["id"])
    (row,) = told
    envelope = EventEnvelope.model_validate_json(row["envelope"])
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        context = await SOURCE.context(session, FAILING, envelope)
        assert context is not None
        assert context.relatives[ADMINS] == frozenset({org.admin, org.tech_b})
        assert context.variables["rule.name"] == "Breaks"
        assert "/admin/automation?type=incident&tab=runs" in str(context.link)
        access = {
            person: await SOURCE.access(session, person, uuid.UUID(trigger["id"]))
            for person in (org.admin, org.tech_b, org.tech_c, org.tech_a, org.requester)
        }
    assert access == {
        org.admin: RecordAccess.FULL,
        org.tech_b: RecordAccess.FULL,
        org.tech_c: RecordAccess.NONE,
        org.tech_a: RecordAccess.NONE,
        org.requester: RecordAccess.NONE,
    }


@in_world
async def test_rule_step_notices_reach_the_areas_admins_too(world: World) -> None:
    """WP-048a S3 (coordinator, 12-06): a rule or trigger that could not assign its person tells
    whoever manages that record type's automation, the area's own right included; an SLA or a
    workflow step keeps its own right; another area is never told."""
    from app.modules.work_items.service.rule_step_notifications import (  # noqa: PLC0415
        step_recipients,
    )

    org = world.a
    await _incident_area_user(world, org)  # tech B: incidents' area
    await _area_user(world, org, org.tech_c, (CHANGE_AREA, "all"))  # tech C: changes' area
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        for step in ("trigger", "business_rule"):
            told = await step_recipients(session, {"step": step, "type": "incident"})
            assert {org.admin, org.tech_b} <= told, step
            assert org.tech_c not in told, step
        on_change = await step_recipients(session, {"step": "trigger", "type": "change"})
        assert org.tech_c in on_change
        assert org.tech_b not in on_change
        sla = await step_recipients(session, {"step": "sla_escalation", "type": "incident"})
        assert org.tech_b not in sla


# --- 8. The run log ------------------------------------------------------------------------------


async def _run(world: World, org: Org, record_type: str, automation_id: uuid.UUID) -> str:
    """A failed trigger run of `record_type`, written directly (tenant named explicitly)."""
    run_id = uuid.uuid4()
    await world.sql(
        "INSERT INTO automation_runs (id, tenant_id, record_type, record_id, kind, automation_id,"
        " automation_name, outcome) VALUES ($1, $2, $3, $4, 'trigger', $5, 'Seeded', 'failed')",
        run_id,
        org.tenant,
        record_type,
        uuid.uuid4(),
        automation_id,
    )
    return str(run_id)


async def _log(world: World, org: Org, user: uuid.UUID, **params: str) -> set[str]:
    page = await world.call("GET", "/automation/run-log", org, user, params=params)
    assert page.status_code == 200, page.text
    return {r["id"] for r in page.json()["items"]}


@in_world
async def test_req_rul_027_ac2_the_run_log_filters_by_rule_and_outcome_and_by_area(
    world: World,
) -> None:
    """Filters by `automation_id` and `outcome`; an area right reads its own type's runs only;
    no automation right is 403; tenant B never sees tenant A's runs (RLS)."""
    org = world.a
    incident_rule, change_rule = uuid.uuid4(), uuid.uuid4()
    incident_run = await _run(world, org, "incident", incident_rule)
    change_run = await _run(world, org, "change", change_rule)
    applied = await _made(
        world,
        org,
        "/automation/rules",
        {
            "record_type": "incident",
            "name": "Tags",
            "events": ["create"],
            "state": "enabled",
            "actions": [set_("tags", ["x"])],
        },
    )
    await world.create(org, org.admin)

    assert await _log(world, org, org.admin, automation_id=str(incident_rule)) == {incident_run}
    failed = await _log(world, org, org.admin, outcome="failed")
    assert {incident_run, change_run} <= failed
    by_rule = await world.call(
        "GET", "/automation/run-log", org, org.admin, params={"automation_id": applied["id"]}
    )
    assert [(r["kind"], r["outcome"]) for r in by_rule.json()["items"]] == [
        ("business_rule", "applied")
    ]

    user = await _incident_area_user(world, org)
    mine = await _log(world, org, user, outcome="failed")
    assert incident_run in mine
    assert change_run not in mine
    assert await _log(world, org, user, automation_id=str(change_rule)) == set()

    refused = await world.call("GET", "/automation/run-log", org, org.tech_a)
    assert problem(refused) == (403, "permission_denied")

    b = world.b
    theirs = await _run(world, b, "incident", incident_rule)
    assert await _log(world, b, b.admin, automation_id=str(incident_rule)) == {theirs}
    assert await _log(world, org, org.admin, automation_id=str(incident_rule)) == {incident_run}
    database = Database(
        create_engine(world.db.app_url, application_name="test", use_null_pool=True)
    )
    try:
        async with database.tenant_session(TenantContext(b.tenant)) as session:
            seen = await session.scalar(
                text("SELECT count(*) FROM automation_runs WHERE tenant_id = :a"),
                {"a": org.tenant},
            )
            assert seen == 0
    finally:
        await database.dispose()
