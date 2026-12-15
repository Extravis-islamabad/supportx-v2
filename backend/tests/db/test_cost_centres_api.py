"""Cost centres over HTTP (WP-065 B7; D-231; REQ-PUR-017). Real Postgres.

The incident world: org A's admin holds every right; technicians hold no cost_centres.manage
(admins and the roles they make only); org B is there for isolation. Assets name a cost centre
by ID (the picker) or by code or name (imports, older clients), with both kept.
"""

import uuid
from typing import Any

import pytest
from sqlalchemy import text

from app.core.tenancy import TenantContext
from app.modules.organization import cost_centre_refs
from tests.db import test_incidents_api
from tests.db.test_incidents_api import Org, World, field_codes, problem
from tests.db.test_knowledge_api import _match, _new

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

BASE = "/organization/cost-centres"


async def _centre(world: World, org: Org, code: str, **body: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
    made = await world.call(
        "POST", BASE, org, org.admin,
        json={"code": code, "names": {"en": f"{code} name"}, **body}, headers=_new(),
    )  # fmt: skip
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _asset(world: World, org: Org, **body: Any) -> Any:  # noqa: ANN401 - JSON, response
    types = (await world.call("GET", "/assets/product-types", org, org.admin)).json()
    laptop = next(t for t in types if t["api_name"] == "laptop")
    product = await world.call(
        "POST", "/assets/products", org, org.admin,
        json={"product_type_id": laptop["id"], "name": f"P {uuid.uuid4().hex[:6]}"},
        headers=_new(),
    )  # fmt: skip
    assert product.status_code == 201, product.text
    return await world.call(
        "POST", "/assets", org, org.admin,
        json={"name": f"Asset {uuid.uuid4().hex[:6]}", "product_id": product.json()["id"], **body},
        headers=_new(),
    )  # fmt: skip


async def test_admins_keep_cost_centres_and_everyone_signed_in_reads_them(world: World) -> None:
    a = world.a
    made = await _centre(world, a, "CC-4100", owner_id=str(a.lead))
    assert (made["code"], made["owner_id"], made["is_active"]) == ("CC-4100", str(a.lead), True)
    listed = await world.call("GET", BASE, a, a.tech_a)
    assert made["id"] in {c["id"] for c in listed.json()}
    assert problem(await world.call("GET", BASE, a, a.tech_a, params={"retired": "true"}))[0] == 403
    refused = await world.call(
        "POST", BASE, a, a.tech_a, json={"code": "X", "names": {"en": "X"}}, headers=_new()
    )
    assert problem(refused)[0] == 403
    taken = await world.call(
        "POST", BASE, a, a.admin, json={"code": "cc-4100", "names": {"en": "Dup"}}, headers=_new()
    )
    assert field_codes(taken) == {"code": "cost_centre_code_taken"}
    no_english = await world.call(
        "POST", BASE, a, a.admin, json={"code": "Y", "names": {"ar": "ص"}}, headers=_new()
    )
    assert field_codes(no_english) == {"names": "required"}
    renamed = await world.call(
        "PATCH", f"{BASE}/{made['id']}", a, a.admin,
        json={"owner_id": None, "names": {"en": "Branch Operations"}},
        headers=_match(made["version"]),
    )  # fmt: skip
    assert renamed.status_code == 200, renamed.text
    assert (renamed.json()["owner_id"], renamed.json()["names"]["en"]) == (
        None,
        "Branch Operations",
    )


async def test_an_asset_names_its_cost_centre_by_id_or_by_code_and_keeps_both(
    world: World,
) -> None:
    a = world.a
    centre = await _centre(world, a, "CC-3100")
    by_id = await _asset(world, a, cost_centre_id=centre["id"])
    assert by_id.status_code == 201, by_id.text
    assert (by_id.json()["cost_centre_id"], by_id.json()["cost_centre"]) == (
        centre["id"],
        "CC-3100",
    )
    by_code = await _asset(world, a, cost_centre="cc-3100")
    assert (by_code.json()["cost_centre_id"], by_code.json()["cost_centre"]) == (
        centre["id"],
        "CC-3100",
    )
    unknown = await _asset(world, a, cost_centre="NOPE-1")
    assert field_codes(unknown) == {"cost_centre": "cost_centre_unknown"}
    # Retired: kept where it is, refused for new ones.
    retired = await world.call(
        "PATCH", f"{BASE}/{centre['id']}", a, a.admin,
        json={"is_active": False}, headers=_match(centre["version"]),
    )  # fmt: skip
    assert retired.status_code == 200, retired.text
    refused = await _asset(world, a, cost_centre_id=centre["id"])
    assert field_codes(refused) == {"cost_centre_id": "cost_centre_inactive"}
    # In use: removing is refused with the count; retire instead.
    gone = await world.call(
        "DELETE", f"{BASE}/{centre['id']}", a, a.admin, headers=_match(retired.json()["version"])
    )
    assert problem(gone) == (409, "cost_centre_in_use")
    unused = await _centre(world, a, "CC-UNUSED")
    removed = await world.call(
        "DELETE", f"{BASE}/{unused['id']}", a, a.admin, headers=_match(unused["version"])
    )
    assert removed.status_code == 204, removed.text
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        refs = await cost_centre_refs(session, [uuid.UUID(unused["id"]), uuid.UUID(centre["id"])])
    assert refs[uuid.UUID(unused["id"])].gone
    assert refs[uuid.UUID(centre["id"])].code == "CC-3100"
    # The ID never reaches history: the code beside it says which (lane A's #971 review).
    fields = await world.sql(
        "SELECT field FROM field_changes WHERE tenant_id = $1 AND record_id = $2",
        a.tenant,
        uuid.UUID(by_id.json()["id"]),
    )
    assert "cost_centre" in {r["field"] for r in fields}
    assert "cost_centre_id" not in {r["field"] for r in fields}


async def test_a_cost_centre_a_trashed_asset_names_stays(world: World) -> None:
    """Lane A's #971 review: a trashed asset can come back, never naming a removed one."""
    a = world.a
    centre = await _centre(world, a, "CC-TRASH")
    asset = (await _asset(world, a, cost_centre_id=centre["id"])).json()
    trashed = await world.call(
        "DELETE", f"/assets/{asset['id']}", a, a.admin, headers=_match(asset["version"])
    )
    assert trashed.status_code == 204, trashed.text
    refused = await world.call(
        "DELETE", f"{BASE}/{centre['id']}", a, a.admin, headers=_match(centre["version"])
    )
    assert problem(refused) == (409, "cost_centre_in_use")


async def test_cost_centres_are_isolated_by_rls(world: World) -> None:
    a, b = world.a, world.b
    centre = await _centre(world, a, "CC-RLS")
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        assert await session.scalar(text("SELECT count(*) FROM cost_centres")) == 0
        assert (await session.execute(text("UPDATE cost_centres SET code = 'x'"))).rowcount == 0
    listed = await world.call("GET", BASE, b, b.admin)
    assert centre["id"] not in {c["id"] for c in listed.json()}
    stolen = await _asset(world, b, cost_centre_id=centre["id"])
    assert field_codes(stolen) == {"cost_centre_id": "unknown_value"}
    same_code = await _centre(world, b, "CC-RLS")  # B's own, the same code
    assert same_code["id"] != centre["id"]
