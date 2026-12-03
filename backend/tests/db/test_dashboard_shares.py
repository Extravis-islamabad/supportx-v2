"""Dashboards shared by role, group and user, with view or edit rights (REQ-DSH-027, 0223).

The incident world of test_reports_api.py: org A's admin owns and shares (dashboards.share);
tech A is in group GA, tech B in GB, tech C in both; org B for isolation. Lane B's conditions:
an edit share is not a right to share, everyone only views, principals must exist, a share gives
the layout and never the owner's data, and losing access closes the dashboard (404).
"""

import uuid
from typing import Any

import pytest
from sqlalchemy import text

from app.core.tenancy import TenantContext
from tests.db import test_reports_api
from tests.db.test_dashboards_api import BASE, OPEN, _create, _kpi, _patch
from tests.db.test_incidents_api import CONSOLE, Org, World, role

pytestmark = pytest.mark.db
world = test_reports_api.world
reports = test_reports_api.reports


async def _share(
    world: World, org: Org, user: uuid.UUID, dashboard: dict[str, Any], *shares: dict[str, Any]
) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(
        "PUT",
        f"{BASE}/{dashboard['ref']}/shares",
        org,
        user,
        json={"shares": list(shares)},
        headers={**CONSOLE, "If-Match": f'"{dashboard["version"]}"'},
    )


async def _shared(
    world: World, org: Org, dashboard: dict[str, Any], *shares: dict[str, Any]
) -> dict[str, Any]:
    response = await _share(world, org, org.admin, dashboard, *shares)
    assert response.status_code == 200, response.text
    return dict(response.json())


async def _get(world: World, org: Org, user: uuid.UUID, dashboard: dict[str, Any]) -> Any:  # noqa: ANN401 - httpx response
    return await world.call("GET", f"{BASE}/{dashboard['ref']}", org, user)


async def _legacy(world: World, dashboard: dict[str, Any]) -> tuple[bool, Any]:
    rows = await world.sql(
        "SELECT shared, group_id FROM dashboards WHERE id = $1", uuid.UUID(dashboard["ref"])
    )
    return rows[0]["shared"], rows[0]["group_id"]


def _group(group: uuid.UUID, access: str = "view") -> dict[str, Any]:
    return {"kind": "group", "principal_id": str(group), "access": access}


async def test_req_dsh_027_ac1_a_group_sees_it_and_cannot_edit_it(reports: World) -> None:
    world = reports
    a = world.a
    board = await _create(world, a, a.admin)
    board = await _shared(world, a, board, _group(a.ga))
    found = await _get(world, a, a.tech_a, board)  # GA
    assert found.status_code == 200, found.text
    assert found.json()["can_edit"] is False
    assert found.json()["shares"] == []  # only those who may edit see who it is shared with
    refused = await _patch(world, a, a.tech_a, found.json(), name="Mine now")
    assert refused.status_code == 403
    assert (await _get(world, a, a.tech_b, board)).status_code == 404  # GB: never knows of it
    assert await _legacy(world, board) == (False, a.ga)  # kept in step (lane B's condition 8)


async def test_req_dsh_027_ac2_an_editor_changes_the_layout_but_not_the_shares(
    reports: World,
) -> None:
    world = reports
    a = world.a
    board = await _create(world, a, a.admin)
    board = await _shared(
        world, a, board, {"kind": "user", "principal_id": str(a.tech_b), "access": "edit"}
    )
    seen = (await _get(world, a, a.tech_b, board)).json()
    assert seen["can_edit"] is True
    moved = await _patch(world, a, a.tech_b, seen, body={"widgets": [_kpi("moved")]})
    assert moved.status_code == 200, moved.text
    history = await world.sql(
        "SELECT actor_id FROM field_changes WHERE record_type = 'dashboard' AND record_id = $1"
        " AND field = 'body'",
        uuid.UUID(board["ref"]),
    )
    assert str(a.tech_b) in {h["actor_id"] for h in history}  # versioned, with its author
    # An edit share is never a right to share (lane B's condition 3).
    reshare = await _share(world, a, a.tech_b, moved.json(), _group(a.gb))
    assert (reshare.status_code, reshare.json()["code"]) == (403, "dashboard_not_shareable")
    assert await _legacy(world, board) == (False, None)


async def test_a_role_share_reaches_its_holders_only_and_keeps_the_old_columns_in_step(
    reports: World,
) -> None:
    world = reports
    a = world.a
    made = await role(world, a, f"Board readers {uuid.uuid4().hex[:6]}", [("reports.view", "all")])
    granted = await world.call("PUT", f"/users/{a.tech_c}/roles/{made}", a, a.admin)
    assert granted.status_code == 204, granted.text
    board = await _create(world, a, a.admin)
    board = await _shared(
        world, a, board, {"kind": "role", "principal_id": str(made), "access": "view"}
    )
    assert (await _get(world, a, a.tech_c, board)).status_code == 200
    assert (await _get(world, a, a.tech_a, board)).status_code == 404
    assert await _legacy(world, board) == (False, None)  # a role share: neither old column
    # Two groups: the old group column cannot say both, so it is empty (lane B).
    two = await _shared(world, a, board, _group(a.ga), _group(a.gb))
    assert await _legacy(world, two) == (False, None)
    everyone = await _shared(world, a, two, {"kind": "everyone", "access": "view"})
    assert await _legacy(world, everyone) == (True, None)


async def test_shares_that_cannot_be_are_refused_with_their_reason(reports: World) -> None:
    world = reports
    a = world.a
    board = await _create(world, a, a.admin)

    async def problems(*shares: dict[str, Any]) -> set[str]:
        response = await _share(world, a, a.admin, board, *shares)
        assert response.status_code == 422, response.text
        return {e["code"] for e in response.json()["errors"]}

    assert await problems({"kind": "everyone", "access": "edit"}) == {"share_everyone_view_only"}
    unknown = {"kind": "user", "principal_id": str(uuid.uuid4()), "access": "view"}
    assert await problems(unknown) == {"share_principal_unknown"}
    requester = {"kind": "user", "principal_id": str(a.requester), "access": "view"}
    assert await problems(requester) == {
        "share_principal_unknown"
    }  # never a requester-only account
    other_tenant = {"kind": "group", "principal_id": str(world.b.ga), "access": "view"}
    assert await problems(other_tenant) == {"share_principal_unknown"}
    twice = _group(a.ga)
    assert await problems(twice, twice) == {"share_duplicate"}
    # A technician may share their own with people and groups, never with everyone or a role.
    mine = await _create(world, a, a.tech_a)
    wide = await _share(world, a, a.tech_a, mine, {"kind": "everyone", "access": "view"})
    assert wide.status_code == 403
    narrow = await _share(world, a, a.tech_a, mine, _group(a.ga))
    assert narrow.status_code == 200, narrow.text


async def test_a_share_gives_the_layout_never_the_owner_s_data(reports: World) -> None:
    """Lane B's condition 5: each widget runs as its viewer, with their own scope."""
    world = reports
    a = world.a
    await test_reports_api.seed(world)
    board = await _create(world, a, a.admin)
    board = await _shared(world, a, board, _group(a.ga))
    report = (await _get(world, a, a.tech_a, board)).json()["body"]["widgets"][0]["report"]
    theirs = await test_reports_api.ran(world, a, a.tech_a, **{**report, "entity": "incident"})
    owners = await test_reports_api.ran(world, a, a.admin, **{**report, "entity": "incident"})
    assert theirs["totals"][0] == len(await test_reports_api.listed(world, a, a.tech_a, OPEN))
    assert theirs["totals"][0] < owners["totals"][0]


async def test_unsharing_closes_it_for_those_who_lost_it_live(reports: World) -> None:
    """Lane B's condition 7: dropped live (IDs only), and the open copy answers 404."""
    world = reports
    a = world.a
    board = await _create(world, a, a.admin)
    board = await _shared(world, a, board, _group(a.ga))
    assert (await _get(world, a, a.tech_a, board)).status_code == 200
    await _shared(world, a, board)  # no shares: private again
    gone = await _get(world, a, a.tech_a, board)
    assert (gone.status_code, gone.json()["code"]) == (404, "dashboard_not_found")
    events = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1 AND aggregate_id = $2"
        " AND event_type = 'analytics.dashboard.saved' ORDER BY id",
        a.tenant,
        board["ref"],
    )
    last = str(events[-1]["envelope"])
    assert '"shares"' in last
    assert '"was_shared": true' in last
    assert "Team board" not in last  # IDs only: no name travels


async def test_dashboard_shares_are_isolated_by_tenant(reports: World) -> None:
    world = reports
    a, b = world.a, world.b
    board = await _create(world, a, a.admin)
    await _shared(world, a, board, _group(a.ga))
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        rows = (
            await session.execute(
                text("SELECT id FROM dashboard_shares WHERE dashboard_id = :d"),
                {"d": uuid.UUID(board["ref"])},
            )
        ).all()
    assert rows == []
    assert (await world.call("GET", f"{BASE}/{board['ref']}", b, b.admin)).status_code == 404


async def test_the_old_fields_follow_the_share_rules(reports: World) -> None:
    """Lane B's #733 review: an editor never changes who sees it through PATCH, and shares the
    old fields cannot express are never silently replaced.

    Edit rights come only from an edit share, which `shared`/`group_id` cannot express, so an
    editor's PATCH of them is always refused (409, pointing to the shares endpoint).
    """
    world = reports
    a = world.a
    board = await _create(world, a, a.admin)
    board = await _shared(
        world,
        a,
        board,
        _group(a.ga),
        {"kind": "user", "principal_id": str(a.tech_b), "access": "edit"},
    )
    seen = (await _get(world, a, a.tech_b, board)).json()
    refused = await _patch(world, a, a.tech_b, seen, group_id=None)
    assert (refused.status_code, refused.json()["code"]) == (
        409,
        "dashboard_shares_use_shares_endpoint",
    )
    assert (await _get(world, a, a.tech_a, board)).status_code == 200  # GA still sees it
    two = await _shared(world, a, board, _group(a.ga), _group(a.gb))
    kept = await _patch(world, a, a.admin, two, group_id=str(a.ga))
    assert (kept.status_code, kept.json()["code"]) == (409, "dashboard_shares_use_shares_endpoint")
    both = (await _get(world, a, a.admin, two)).json()["shares"]
    assert {s["principal_id"] for s in both} == {str(a.ga), str(a.gb)}  # never replaced
    # Expressible shares: the owner still uses the old fields as before.
    one = await _shared(world, a, two, _group(a.ga))
    moved = await _patch(world, a, a.admin, one, group_id=str(a.gb))
    assert moved.status_code == 200, moved.text
    assert {s["principal_id"] for s in moved.json()["shares"]} == {str(a.gb)}
