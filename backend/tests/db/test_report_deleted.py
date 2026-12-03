"""A deleted saved report is named as such, only to those who could see it (DSH-010).

GET /reports/{id} answers `report_deleted` for a report the viewer could open before it was
deleted (their own, or one in a shared folder) and `report_not_found` for everything else:
someone else's private report never says it existed. `library.deleted_for` applies the same
`_visible` rule as `get_report` (lane C's review), so the two can never disagree.
"""

import uuid
from typing import Any

import pytest

from app.core.tenancy import TenantContext
from app.modules.analytics.service import library
from app.modules.identity_access import subject_for
from tests.db import test_reports_api
from tests.db.test_incidents_api import CONSOLE, World

pytestmark = pytest.mark.db
world = test_reports_api.world  # the incident world fixture, reused
reports = test_reports_api.reports


async def _save(world: World, owner: uuid.UUID, folder_id: str | None = None) -> dict[str, Any]:
    a = world.a
    body: dict[str, Any] = {
        "name": f"R {uuid.uuid4().hex[:6]}",
        "definition": {"entity": "incident"},
    }
    if folder_id is not None:
        body["folder_id"] = folder_id
    saved = await world.call("POST", "/reports", a, owner, json=body, headers=CONSOLE)
    assert saved.status_code == 201, saved.text
    return dict(saved.json())


async def _delete(world: World, owner: uuid.UUID, report: dict[str, Any]) -> None:
    gone = await world.call(
        "DELETE",
        f"/reports/{report['id']}",
        world.a,
        owner,
        headers={**CONSOLE, "If-Match": f'"{report["version"]}"'},
    )
    assert gone.status_code == 204, gone.text


async def _code(world: World, viewer: uuid.UUID, report_id: str) -> tuple[int, str]:
    response = await world.call("GET", f"/reports/{report_id}", world.a, viewer)
    return response.status_code, response.json().get("code", "")


async def _deleted_for(world: World, viewer: uuid.UUID, report_id: str) -> bool:
    async with world.app.state.db.tenant_session(TenantContext(world.a.tenant)) as session:
        subject = await subject_for(session, world.a.tenant, viewer)
        return await library.deleted_for(session, subject, uuid.UUID(report_id))


async def test_own_private_report_deleted_says_deleted_to_its_owner_only(reports: World) -> None:
    world = reports
    a = world.a
    report = await _save(world, a.tech_a)
    assert await _deleted_for(world, a.tech_a, report["id"]) is False  # live: not deleted
    await _delete(world, a.tech_a, report)
    assert await _code(world, a.tech_a, report["id"]) == (404, "report_deleted")
    assert await _deleted_for(world, a.tech_a, report["id"]) is True
    # Someone else's private report: never "deleted", it was never theirs to know of.
    assert await _code(world, a.tech_b, report["id"]) == (404, "report_not_found")
    assert await _deleted_for(world, a.tech_b, report["id"]) is False


async def test_shared_folder_report_deleted_says_deleted_to_everyone(reports: World) -> None:
    world = reports
    a = world.a
    folder = await world.call(
        "POST", "/reports/folders", a, a.admin, json={"name": "Shared"}, headers=CONSOLE
    )
    assert folder.status_code == 201, folder.text
    report = await _save(world, a.tech_a, folder.json()["id"])
    await _delete(world, a.tech_a, report)
    for viewer in (a.tech_a, a.tech_b, a.admin):
        assert await _code(world, viewer, report["id"]) == (404, "report_deleted"), viewer
        assert await _deleted_for(world, viewer, report["id"]) is True


async def test_unknown_report_and_another_tenant_s_deleted_report_are_not_found(
    reports: World,
) -> None:
    world = reports
    a, b = world.a, world.b
    assert await _code(world, a.tech_a, str(uuid.uuid4())) == (404, "report_not_found")
    # In a shared folder of tenant B: `_visible` would let anyone see it, so only row-level
    # security keeps it from tenant A (lane B's review: owner_id alone would hide a private one).
    folder = await world.call(
        "POST", "/reports/folders", b, b.admin, json={"name": "B shared"}, headers=CONSOLE
    )
    assert folder.status_code == 201, folder.text
    theirs = await world.call(
        "POST",
        "/reports",
        b,
        b.admin,
        json={
            "name": "Theirs",
            "folder_id": folder.json()["id"],
            "definition": {"entity": "incident"},
        },
        headers=CONSOLE,
    )
    assert theirs.status_code == 201, theirs.text
    gone = await world.call(
        "DELETE",
        f"/reports/{theirs.json()['id']}",
        b,
        b.admin,
        headers={**CONSOLE, "If-Match": f'"{theirs.json()["version"]}"'},
    )
    assert gone.status_code == 204, gone.text
    assert await _code(world, a.admin, theirs.json()["id"]) == (404, "report_not_found")
    assert await _deleted_for(world, a.admin, theirs.json()["id"]) is False
