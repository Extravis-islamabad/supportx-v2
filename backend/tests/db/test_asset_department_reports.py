"""Asset reports by department and by cost centre (BID-055's non-location half).

- Two built-ins count what the reader may list: by department, by cost centre. Counts only:
  everyone who may list assets runs them, and a money measure stays refused to anyone without
  assets.view_financials (D-164; the coordinator's condition 1).
- An asset with no department or cost centre is its own group (null key), which the console
  names "No department" / "No cost centre" (condition 2; names.ts).
- A site-scoped viewer counts only the assets at their sites.
"""

import uuid
from typing import Any

import httpx
import pytest

from app.modules.analytics.domain.builtin import BUILTIN
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_asset_financials_api import _asset
from tests.db.test_asset_holders_api import _hold
from tests.db.test_cmdb_relationships import _given
from tests.db.test_incidents_api import CONSOLE, World

pytestmark = [pytest.mark.db, MODULE_LOOP]
__all__ = ["module_world", "shared_world"]  # the fixture, used by name

CODES = ("assets_by_department", "assets_by_cost_centre")


async def _run(
    world: World,
    user: uuid.UUID,
    code: str,
    **change: Any,  # noqa: ANN401 - JSON
) -> httpx.Response:
    definition = BUILTIN[code].definition.model_dump(mode="json") | change
    return await world.call(
        "POST",
        "/reports/run",
        world.a,
        user,
        json={"definition": definition, "language": "en"},
        headers=CONSOLE,
    )


async def _department(world: World, name: str) -> str:
    made = await world.call(
        "POST", "/organization/departments", world.a, world.a.admin, json={"name": name}
    )
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


async def _centre(world: World, code: str) -> str:
    made = await world.call(
        "POST", "/organization/cost-centres", world.a, world.a.admin,
        json={"code": code, "names": {"en": code}, "owner_id": str(world.a.lead)},
        headers={"Idempotency-Key": code},
    )  # fmt: skip
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


async def _in_department(
    world: World,
    name: str,
    department: str,
    **values: Any,  # noqa: ANN401 - JSON
) -> None:
    """An asset held by `department` (a holder is set through its own endpoint, REQ-AST-019)."""
    asset = await _asset(world, world.a, name, **values)
    held = await _hold(world, asset, "department", department)
    assert held.status_code == 200, held.text


def _counts(response: httpx.Response) -> dict[str | None, Any]:
    assert response.status_code == 200, response.text
    return {row["keys"][0]: row["values"][0] for row in response.json()["rows"]}


def test_the_built_ins_are_counts_only() -> None:
    for code in CODES:
        definition = BUILTIN[code].definition
        assert [str(m) for m in definition.measures] == ["count"], code


async def test_they_count_by_department_and_cost_centre_with_the_empty_group(
    world: World,
) -> None:
    a = world.a
    tag = uuid.uuid4().hex[:6]
    department = await _department(world, f"Treasury {tag}")
    centre = await _centre(world, f"CC-DEPT-{tag}")
    for name in ("one", "two"):
        await _in_department(world, f"Dept {name} {tag}", department, cost_centre_id=centre)
    await _asset(world, a, f"Dept none {tag}")  # neither: the empty group
    by_department = _counts(await _run(world, a.admin, "assets_by_department"))
    assert by_department[department] == 2
    assert by_department.get(None, 0) >= 1
    by_centre = _counts(await _run(world, a.admin, "assets_by_cost_centre"))
    assert by_centre[centre] == 2
    assert by_centre.get(None, 0) >= 1
    for code in CODES:  # one measure, the count: never an amount
        ran = await _run(world, a.admin, code)
        assert all(len(row["values"]) == 1 for row in ran.json()["rows"]), code


async def test_someone_without_money_rights_gets_counts_and_never_an_amount(
    world: World,
) -> None:
    """Condition 1: a technician without view_financials runs both, and only as counts."""
    a = world.a
    library = await world.call("GET", "/reports/library", a, a.tech_a)
    assert library.status_code == 200, library.text
    assert set(CODES) <= {r["code"] for r in library.json()["builtin"]}
    for code in CODES:
        ran = await _run(world, a.tech_a, code)
        assert ran.status_code == 200, ran.text
        assert all(len(row["values"]) == 1 for row in ran.json()["rows"]), code
        # The same report with an amount added is refused (the money fields are not theirs).
        money = await _run(world, a.tech_a, code, measures=["count", "book_value_total"])
        assert money.status_code == 403, money.text


async def test_a_site_scoped_viewer_counts_only_their_sites(world: World) -> None:
    a = world.a
    tag = uuid.uuid4().hex[:6]
    department = await _department(world, f"Branch ops {tag}")
    await _in_department(world, f"Near {tag}", department, site_id=str(a.s1))
    await _in_department(world, f"Far {tag}", department, site_id=str(a.s2))
    # The requester, a member of S1 only: assets at site scope, and may run reports.
    grants = [("assets.view", "site"), ("reports.view", "all")]
    await _given(world, a, a.requester, f"Site asset reporter {tag}", grants)
    viewer = a.requester
    seen = _counts(await _run(world, viewer, "assets_by_department"))
    assert seen[department] == 1  # the S1 asset only
    everyone = _counts(await _run(world, a.admin, "assets_by_department"))
    assert everyone[department] == 2
