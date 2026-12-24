"""Discovery import sources (WP-065 I1; ADR-059 on ADR-061; migration 0283). Real PostgreSQL.

Two new organisations per test (rule 5h). Covers:
- rule 5a: sources are isolated per tenant;
- add, change, remove with If-Match and Idempotency-Key; the target, mapping and schedule checks;
- the run-as identity: one per source, "Import: <name>", renamed with it, disabled on removal,
  never a person (no seat, not listed), roles only through the guarded path;
- the credential: never in an answer, event, audit detail, history value or log line; setting it
  again replaces it; reads are owner-scoped; integrations' own kinds stay refused; removing a
  source forgets it (lane B's I1 conditions);
- steering changes audited by field name only.
"""

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import update

from app.core.tenancy import TenantContext
from app.modules import integrations
from app.modules.discovery.domain import sources as rules
from app.modules.discovery.infra import rest_pull
from app.modules.discovery.infra.models import ImportSource
from app.modules.discovery.service import runs, sources
from app.modules.identity_access import rename_service_identity, set_service_identity_active
from app.modules.identity_access.service.users import count_technicians
from app.shared.files.keyring import KeyRing
from app.shared.imports import runs as core_runs
from app.shared.imports import scheduling
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_files_api import audit_actions
from tests.db.test_incidents_api import Org, World, field_codes, problem

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used

pytestmark = [pytest.mark.db, MODULE_LOOP]

BASE = "/discovery/sources"
SECRET = f"fake-epm-token-{uuid.uuid4().hex}"  # a stand-in's value, made per run
# A REST source's settings (I3): an address on a test host; an API key through the credential.
REST = {"url": "https://graph.example.test/v1.0/deviceManagement/managedDevices", "auth": "api_key"}


@pytest.fixture(autouse=True)
def key_ring(world: World) -> Any:  # noqa: ANN401 - a generator fixture
    """A key ring for the secret store, restored afterwards."""
    settings = world.app.state.settings
    world.app.state.settings = settings.model_copy(
        update={"files_keys": SecretStr(KeyRing.generate())}
    )
    yield
    world.app.state.settings = settings


def _body(**overrides: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
    return {
        "name": f"Bank EPM {uuid.uuid4().hex[:6]}",
        "connector": "rest",
        "target": "assets.asset",
        "mode": "add_update",
        "match_key": "serial_number",
        "mapping": ["serial_number", "name"],
        "settings": REST,
        "schedule_minutes": 60,
    } | overrides


async def _add(world: World, org: Org, **overrides: Any) -> httpx.Response:  # noqa: ANN401 - JSON
    return await world.call(
        "POST", BASE, org, org.admin, json=_body(**overrides),
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )  # fmt: skip


async def _source(world: World, org: Org, **overrides: Any) -> dict[str, Any]:  # noqa: ANN401
    made = await _add(world, org, **overrides)
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _set_secret(world: World, org: Org, row: dict[str, Any], value: str) -> httpx.Response:
    return await world.call(
        "PUT", f"{BASE}/{row['id']}/credential", org, org.admin,
        json={"secret_type": "api_token", "value": value},
        headers={"If-Match": f'"{row["version"]}"'},
    )  # fmt: skip


async def _asset_rights(world: World, org: Org, row: dict[str, Any]) -> str:
    """The admin gives the source's identity a role that may manage assets, never see money."""
    made = await world.call(
        "POST", "/roles", org, org.admin,
        json={
            "name": f"EPM import {uuid.uuid4().hex[:6]}",
            "permissions": [
                {"permission": "assets.view", "scope": "all"},
                {"permission": "assets.manage", "scope": "all"},
            ],
        },
    )  # fmt: skip
    assert made.status_code == 201, made.text
    role = str(made.json()["id"])
    given = await world.call("PUT", f"{BASE}/{row['id']}/run-as/roles/{role}", org, org.admin)
    assert given.status_code in {200, 204}, given.text
    return role


async def _identity(world: World, org: Org, row: dict[str, Any]) -> dict[str, Any]:
    found = await world.sql(
        "SELECT id, display_name, user_type, status, can_sign_in FROM users"
        " WHERE tenant_id = $1 AND id = $2",
        org.tenant,
        uuid.UUID(row["service_identity_id"]),
    )
    assert len(found) == 1
    return dict(found[0])


# --- tenant isolation (rule a) --------------------------------------------------------------------


async def test_tenant_b_neither_sees_nor_changes_tenant_as_sources(world: World) -> None:
    a, b = world.a, world.b
    row = await _source(world, a)
    assert (await world.call("GET", f"{BASE}/{row['id']}", b, b.admin)).status_code == 404
    listed = await world.call("GET", BASE, b, b.admin)
    assert listed.status_code == 200, listed.text
    assert row["id"] not in listed.text
    changed = await world.call(
        "PUT", f"{BASE}/{row['id']}", b, b.admin, json=_body(),
        headers={"If-Match": f'"{row["version"]}"'},
    )  # fmt: skip
    assert changed.status_code == 404, changed.text
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        assert row["id"] not in {str(v.id) for v in await sources.list_sources(session)}


# --- add, change, remove --------------------------------------------------------------------------


async def test_a_source_is_checked_against_its_target_and_versioned(world: World) -> None:
    a = world.a
    row = await _source(world, a)
    assert row["has_credential"] is False
    assert row["next_run_at"] is not None  # scheduled hourly
    assert field_codes(await _add(world, a, target="nowhere.thing")) == {
        "target": "import_target_unknown"
    }
    assert field_codes(await _add(world, a, mapping=["serial_number", "colour"])) == {
        "colour": "unknown_value"
    }
    assert (await _add(world, a, schedule_minutes=59)).status_code == 422
    taken = await _add(world, a, name=row["name"].upper())
    assert problem(taken)[0] == 409
    manual = await world.call(
        "PUT", f"{BASE}/{row['id']}", a, a.admin,
        json=_body(name=row["name"], schedule_minutes=None),
        headers={"If-Match": f'"{row["version"]}"'},
    )  # fmt: skip
    assert manual.status_code == 200, manual.text
    assert manual.json()["next_run_at"] is None
    stale = await world.call(
        "PUT", f"{BASE}/{row['id']}", a, a.admin, json=_body(name=row["name"]),
        headers={"If-Match": f'"{row["version"]}"'},
    )  # fmt: skip
    assert problem(stale)[0] == 409


async def test_settings_stay_closed_and_scope_is_bounded(world: World) -> None:
    """Lane B's #1069 review: a token pasted into settings would live on in field history."""
    a = world.a
    pasted = await _add(
        world, a, settings=REST | {"headers": {"Authorization": "Bearer e2e-not-real"}}
    )
    assert pasted.status_code == 422, pasted.text
    assert field_codes(pasted) == {"settings": "import_source_settings_not_allowed"}
    big = await _add(world, a, scope={"x": "y" * 5000})
    assert field_codes(big) == {"scope": "import_source_scope_too_large"}
    deep = await _add(world, a, scope={"a": {"b": {"c": {"d": {"e": 1}}}}})
    assert field_codes(deep) == {"scope": "import_source_scope_too_large"}
    row = await _source(world, a, scope={"site": "HQ"})
    changed = await world.call(
        "PUT", f"{BASE}/{row['id']}", a, a.admin,
        json=_body(name=row["name"], settings=REST | {"token": "e2e-not-real"}),
        headers={"If-Match": f'"{row["version"]}"'},
    )  # fmt: skip
    assert field_codes(changed) == {"settings": "import_source_settings_not_allowed"}
    stored = await world.sql(
        "SELECT settings FROM import_sources WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(row["id"]),
    )
    kept = stored[0]["settings"]
    assert (json.loads(kept) if isinstance(kept, str) else kept) == REST  # nothing new was kept


async def test_only_source_managers_reach_sources(world: World) -> None:
    """Tenant admins by default; a technician has neither right (lane B's condition 2)."""
    a = world.a
    row = await _source(world, a)
    assert (await world.call("GET", BASE, a, a.tech_a)).status_code == 403
    assert (await world.call("GET", f"{BASE}/{row['id']}", a, a.requester)).status_code == 403
    refused = await world.call(
        "POST", BASE, a, a.tech_a, json=_body(), headers={"Idempotency-Key": uuid.uuid4().hex}
    )
    assert refused.status_code == 403, refused.text


# --- the run-as identity --------------------------------------------------------------------------


async def test_each_source_acts_as_its_own_identity_never_a_person(world: World) -> None:
    """Lane B's conditions a and b, and the "import" source value (user_type keeps it out)."""
    a = world.a
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        seats = await count_technicians(session)
    one, two = await _source(world, a), await _source(world, a)
    assert one["service_identity_id"] != two["service_identity_id"]
    identity = await _identity(world, a, one)
    assert identity["display_name"] == rules.identity_name(one["name"])
    assert (identity["user_type"], identity["status"], identity["can_sign_in"]) == (
        "service",
        "active",
        False,
    )
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        assert await count_technicians(session) == seats  # no seat
    people = await world.call("GET", "/users?limit=200", a, a.admin)
    assert people.status_code == 200, people.text
    assert one["service_identity_id"] not in people.text
    invited = await world.sql(
        "SELECT count(*) AS n FROM invitations WHERE tenant_id = $1 AND user_id = $2",
        a.tenant,
        uuid.UUID(one["service_identity_id"]),
    )
    assert invited[0]["n"] == 0
    renamed = await world.call(
        "PUT", f"{BASE}/{one['id']}", a, a.admin, json=_body(name="Bank EPM renamed"),
        headers={"If-Match": f'"{one["version"]}"'},
    )  # fmt: skip
    assert renamed.status_code == 200, renamed.text
    assert (await _identity(world, a, one))["display_name"] == "Import: Bank EPM renamed"
    updated = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'identity_access.user.updated'",
        a.tenant,
    )
    payloads = [json.loads(r["envelope"])["payload"] for r in updated]
    assert any(
        p.get("user_id") == one["service_identity_id"]
        and p.get("changed_fields") == ["display_name"]
        for p in payloads
    ), payloads
    shown = await world.call("GET", f"{BASE}/{one['id']}/run-as", a, a.admin)
    assert shown.status_code == 200, shown.text
    assert shown.json()["roles"] == []  # none until an admin gives one


async def test_the_run_as_identity_never_gets_tenant_administration(world: World) -> None:
    """Lane B's rule 3: only the guarded path, with its refusals."""
    a = world.a
    row = await _source(world, a)
    roles = await world.sql(
        "SELECT id FROM roles WHERE tenant_id = $1 AND name = 'tenant_admin'", a.tenant
    )
    refused = await world.call(
        "PUT", f"{BASE}/{row['id']}/run-as/roles/{roles[0]['id']}", a, a.admin
    )  # fmt: skip
    assert refused.status_code == 403, refused.text


# --- the credential -------------------------------------------------------------------------------


async def test_the_credential_goes_in_and_never_comes_out(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """Lane B's condition 3 and the coordinator's condition 5: nowhere but the sealed store."""
    a = world.a
    row = await _source(world, a)
    caplog.set_level(logging.DEBUG)
    put = await _set_secret(world, a, row, SECRET)
    assert put.status_code == 200, put.text
    assert put.json()["has_credential"] is True
    info = await world.call("GET", f"{BASE}/{row['id']}/credential", a, a.admin)
    assert info.status_code == 200, info.text
    assert set(info.json()) == {"secret_type", "set_at"}
    replaced = await _set_secret(world, a, put.json(), f"{SECRET}-rotated")
    assert replaced.status_code == 200, replaced.text
    answers = [
        put.text,
        info.text,
        replaced.text,
        (await world.call("GET", f"{BASE}/{row['id']}", a, a.admin)).text,
        (await world.call("GET", BASE, a, a.admin)).text,
    ]
    assert not any(SECRET in text for text in answers)
    for table, column in (
        ("outbox_events", "envelope"),
        ("field_changes", "new_value"),
        ("field_changes", "old_value"),
        ("audit_entries", "details"),
    ):
        found = await world.sql(
            f"SELECT count(*) AS n FROM {table} WHERE tenant_id = $1"  # noqa: S608 - fixed names
            f" AND {column}::text LIKE '%' || $2 || '%'",
            a.tenant,
            SECRET,
        )
        assert found[0]["n"] == 0, table
    assert SECRET not in caplog.text
    history = await world.sql(
        "SELECT old_value::text AS old, new_value::text AS new FROM field_changes"
        " WHERE tenant_id = $1 AND record_id = $2 AND field = 'credential' ORDER BY record_version",
        a.tenant,
        uuid.UUID(row["id"]),
    )
    assert [(h["old"], h["new"]) for h in history] == [("null", '"set"'), ('"set"', '"replaced"')]
    live = await world.sql(
        "SELECT count(*) AS n FROM connector_secrets WHERE tenant_id = $1"
        " AND owner_kind = 'import_source' AND owner_id = $2 AND deleted_at IS NULL",
        a.tenant,
        uuid.UUID(row["id"]),
    )
    assert live[0]["n"] == 1  # rotated in place: never a second live secret (condition 5)
    assert "discovery.source_credential_set" in await audit_actions(world, a)


async def test_another_sources_reference_opens_nothing(world: World) -> None:
    """Lane B's condition 2: owner-scoped, tested through discovery's own reads."""
    a = world.a
    mine, theirs = await _source(world, a), await _source(world, a)
    assert (await _set_secret(world, a, theirs, SECRET)).status_code == 200
    theirs_ref = (
        await world.sql(
            "SELECT credential_ref FROM import_sources WHERE tenant_id = $1 AND id = $2",
            a.tenant,
            uuid.UUID(theirs["id"]),
        )
    )[0]["credential_ref"]
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        await session.execute(
            update(ImportSource)
            .where(ImportSource.id == uuid.UUID(mine["id"]))
            .values(credential_ref=theirs_ref)
        )
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        settings = world.app.state.settings
        assert await sources.credential_for_run(session, settings, uuid.UUID(mine["id"])) is None
        assert await sources.credential_info(session, uuid.UUID(mine["id"])) is None
        assert (
            await sources.credential_for_run(session, settings, uuid.UUID(theirs["id"])) == SECRET
        )


async def test_integrations_own_owner_kinds_stay_refused(world: World) -> None:
    """Lane B's condition 1: "import_source" is accepted; a mailbox's kind still is not."""
    a = world.a
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        settings = world.app.state.settings
        for kind in ("mailbox", "directory"):
            with pytest.raises(ValueError, match="not an external connector"):
                await integrations.store_connector_secret(
                    session, settings, owner_kind=kind, owner_id=uuid.uuid4(),
                    role="credential", secret_type="api_token", value="x",
                )  # fmt: skip
        ref = await integrations.store_connector_secret(
            session, settings, owner_kind="import_source", owner_id=uuid.uuid4(),
            role="credential", secret_type="api_token", value="x",
        )  # fmt: skip
        assert ref is not None


# --- removal --------------------------------------------------------------------------------------


async def test_removing_a_source_disables_its_identity_and_forgets_its_credential(
    world: World,
) -> None:
    """Lane B's condition b and 4: both in the removal's own transaction."""
    a = world.a
    row = (await _set_secret(world, a, await _source(world, a), SECRET)).json()
    gone = await world.call(
        "DELETE", f"{BASE}/{row['id']}", a, a.admin, headers={"If-Match": f'"{row["version"]}"'}
    )
    assert gone.status_code == 204, gone.text
    assert (await _identity(world, a, row))["status"] == "disabled"
    live = await world.sql(
        "SELECT count(*) AS n FROM connector_secrets WHERE tenant_id = $1"
        " AND owner_kind = 'import_source' AND owner_id = $2 AND deleted_at IS NULL",
        a.tenant,
        uuid.UUID(row["id"]),
    )
    assert live[0]["n"] == 0
    assert (await world.call("GET", f"{BASE}/{row['id']}", a, a.admin)).status_code == 404
    assert "discovery.source_removed" in await audit_actions(world, a)


# --- the audit of steering changes ----------------------------------------------------------------


async def test_a_steering_change_is_audited_by_field_name_only(world: World) -> None:
    """Lane B's condition 2: who, which fields; never a value."""
    a = world.a
    row = await _source(world, a)
    changed = await world.call(
        "PUT", f"{BASE}/{row['id']}", a, a.admin,
        json=_body(name=row["name"], mapping=["serial_number", "name", "tag"]),
        headers={"If-Match": f'"{row["version"]}"'},
    )  # fmt: skip
    assert changed.status_code == 200, changed.text
    entries = await world.sql(
        "SELECT details FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'discovery.source_changed'",
        a.tenant,
    )
    assert len(entries) == 1
    raw = entries[0]["details"]
    details = json.loads(raw) if isinstance(raw, str) else raw
    assert details["fields"] == ["mapping"]
    assert "tag" not in json.dumps(details)  # the new mapping's value is not in the audit


async def test_a_restored_source_acts_again_but_its_credential_stays_forgotten(
    world: World,
) -> None:
    """Lane B's condition b: restore enables the identity again; the secret was dropped."""
    a = world.a
    row = (await _set_secret(world, a, await _source(world, a), SECRET)).json()
    gone = await world.call(
        "DELETE", f"{BASE}/{row['id']}", a, a.admin, headers={"If-Match": f'"{row["version"]}"'}
    )
    assert gone.status_code == 204, gone.text
    back = await world.call("POST", f"{BASE}/{row['id']}/restore", a, a.admin)
    assert back.status_code == 200, back.text
    assert back.json()["has_credential"] is False  # forgotten with the removal: set it again
    assert (await _identity(world, a, row))["status"] == "active"
    again = await world.call("POST", f"{BASE}/{row['id']}/restore", a, a.admin)
    assert again.status_code == 404, again.text  # only a removed source comes back
    assert "discovery.source_restored" in await audit_actions(world, a)


async def test_a_persons_identity_is_never_renamed_as_a_service(world: World) -> None:
    """Lane B's (1): rename_service_identity refuses a person and leaves their row as it was."""
    a = world.a
    before = await world.sql(
        "SELECT display_name, version FROM users WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        a.tech_a,
    )
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        with pytest.raises(ValueError, match="not a service identity"):
            await rename_service_identity(session, a.tech_a, name="Import: x", source="import")
    after = await world.sql(
        "SELECT display_name, version FROM users WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        a.tech_a,
    )
    assert [dict(r) for r in after] == [dict(r) for r in before]


# --- runs: run now, the schedule, and the checks at run start -------------------------------------


async def _run_now(world: World, org: Org, row: dict[str, Any]) -> httpx.Response:
    return await world.call("POST", f"{BASE}/{row['id']}/runs", org, org.admin)


async def _process(world: World, org: Org, run_id: str) -> dict[str, Any]:
    """One pass of the core's run loop over this run, through discovery's reader."""
    await core_runs.process(world.app.state.db, org.tenant, uuid.UUID(run_id), runs.read_source)
    found = await world.sql(
        "SELECT status, failure, actor_type, actor_id, trigger, source_kind FROM import_runs"
        " WHERE tenant_id = $1 AND id = $2",
        org.tenant,
        uuid.UUID(run_id),
    )
    return dict(found[0])


async def test_run_now_acts_as_the_source_once_at_a_time(world: World) -> None:
    """The run is the core's, as the source's identity; a second start meets a busy source."""
    a = world.a
    row = await _source(world, a)
    first = await _run_now(world, a, row)
    assert first.status_code == 202, first.text
    assert first.json()["status"] == "queued"
    run = await world.sql(
        "SELECT actor_type, actor_id, trigger, source_kind, source_id FROM import_runs"
        " WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(first.json()["id"]),
    )
    assert dict(run[0]) == {
        "actor_type": "system",
        "actor_id": uuid.UUID(row["service_identity_id"]),
        "trigger": "scheduled",
        "source_kind": "rest",
        "source_id": uuid.UUID(row["id"]),
    }
    busy = await _run_now(world, a, row)
    assert problem(busy)[:2] == (409, "import_source_busy")
    listed = await world.call("GET", f"{BASE}/{row['id']}/runs", a, a.admin)
    assert listed.status_code == 200, listed.text
    assert [r["id"] for r in listed.json()["items"]] == [first.json()["id"]]
    assert "discovery.source_run_requested" in await audit_actions(world, a)


async def test_a_paused_source_does_not_run_and_a_technician_cannot_run_one(world: World) -> None:
    a = world.a
    row = await _source(world, a, enabled=False)
    assert row["next_run_at"] is None
    assert problem(await _run_now(world, a, row))[:2] == (409, "import_source_paused")
    live = await _source(world, a)
    refused = await world.call("POST", f"{BASE}/{live['id']}/runs", a, a.tech_a)
    assert refused.status_code == 403, refused.text


async def test_a_run_rechecks_its_identity_at_start_and_applies_nothing(world: World) -> None:
    """Lane B's I1 condition 1: the identity's current status, not the one at save."""
    a = world.a
    row = await _source(world, a)
    run_id = (await _run_now(world, a, row)).json()["id"]
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        await set_service_identity_active(
            session, uuid.UUID(row["service_identity_id"]), active=False, source="import"
        )
    done = await _process(world, a, run_id)
    assert (done["status"], done["failure"]) == ("failed", rules.IDENTITY_INACTIVE)


async def test_a_rest_run_with_no_credential_fails_labelled_and_never_calls_out(
    world: World,
) -> None:
    """Every connector kind has a reader (I2, I3); a REST pull with no credential set fails
    labelled before any call (the reader's own tests cover the calls)."""
    a = world.a
    row = await _source(world, a)
    run_id = (await _run_now(world, a, row)).json()["id"]
    done = await _process(world, a, run_id)
    assert (done["status"], done["failure"]) == ("failed", rest_pull.CREDENTIAL_MISSING)
    assert scheduling.reader_of("rest") is runs.read_source
    assert scheduling.reader_of("file_drop") is runs.read_source


async def test_a_removed_sources_queued_run_stops_at_start(world: World) -> None:
    a = world.a
    row = await _source(world, a)
    run_id = (await _run_now(world, a, row)).json()["id"]
    gone = await world.call(
        "DELETE", f"{BASE}/{row['id']}", a, a.admin, headers={"If-Match": f'"{row["version"]}"'}
    )
    assert gone.status_code == 204, gone.text
    done = await _process(world, a, run_id)
    # Removal asks the queued run to stop (WP-065 I2): it ends cancelled before reading anything.
    assert (done["status"], done["failure"]) == ("cancelled", None)


async def test_the_schedule_queues_due_sources_once_and_moves_them_on(world: World) -> None:
    a = world.a
    due = await _source(world, a)
    later = datetime.now(UTC) + timedelta(hours=2)
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        # Due an hour ago: the schedule queues it at its next tick.
        await session.execute(
            update(ImportSource)
            .where(ImportSource.id == uuid.UUID(due["id"]))
            .values(next_run_at=datetime.now(UTC) - timedelta(hours=1))
        )
        assert await runs.queue_due(session, datetime.now(UTC)) >= 1
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        assert await runs.queue_due(session, datetime.now(UTC)) == 0  # moved on: not due again
        row = await session.get(ImportSource, uuid.UUID(due["id"]))
        assert row is not None
        assert row.next_run_at is not None
        assert row.next_run_at > datetime.now(UTC)
        assert row.next_run_at < later
        assert row.version == due["version"]  # bookkeeping: an admin's open edit stays valid
    queued = await world.sql(
        "SELECT count(*) AS n FROM import_runs WHERE tenant_id = $1 AND source_id = $2",
        a.tenant,
        uuid.UUID(due["id"]),
    )
    assert queued[0]["n"] == 1
