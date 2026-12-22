"""A contract's agreement and signed copies (WP-065; DIBPL Annexure B item 44; 0284). Real Postgres.

Uploaded to the contract through the shared files service, on real S3-compatible storage with the
fake scanner (EICAR is malware), as test_licence_documents.py. An agreement shows the price, so
the documents need the cost right (D-164; coordinator 12-23): reading needs contracts.view_costs,
attaching needs contracts.edit as well. A trashed contract's files are read only, for those who see
the trash. Nobody reaches another tenant's contract or files; an infected upload is blocked.
"""

import uuid
from typing import Any

import pytest

from app.shared.files.infra.scanner import EICAR
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_audit_exports import storage
from tests.db.test_contracts_api import BASE, _add, _grant, _type, _vendor
from tests.db.test_files_api import files, open_file, scan_waiting, upload
from tests.db.test_incidents_api import Org, World
from tests.db.test_knowledge_api import _match

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["files", "module_world", "shared_world", "storage"]  # fixtures, re-used

OWNER = "contract"
AGREEMENT = b"%PDF-1.4\nThe support agreement, PKR 1,250,000 a year.\n"


async def _a_contract(world: World, org: Org) -> dict[str, Any]:
    vendor, warranty = await _vendor(world, org), await _type(world, org)
    made = await _add(world, org, vendor=vendor, type_id=warranty)
    assert made.status_code == 201, made.text
    contract: dict[str, Any] = made.json()
    return contract


async def _listed(world: World, org: Org, user: uuid.UUID, contract: str) -> Any:  # noqa: ANN401 - httpx response
    return await world.call("GET", f"/files/records/{OWNER}/{contract}", org, user)


async def _attached(world: World, org: Org, contract: str) -> dict[str, Any]:
    made = await upload(world, org, org.admin, (OWNER, contract), AGREEMENT, name="agreement.pdf")
    assert made.status_code == 201, made.text
    await scan_waiting(world)
    listed = (await _listed(world, org, org.admin, contract)).json()
    [stored] = [f for f in listed if f["owner_type"] == OWNER]
    return dict(stored)


@pytest.mark.usefixtures("files")
async def test_the_cost_right_reads_the_agreement_contracts_view_alone_does_not(
    world: World,
) -> None:
    a = world.a
    contract = (await _a_contract(world, a))["id"]
    stored = await _attached(world, a, contract)
    assert (stored["name"], stored["state"], stored["openable"]) == ("agreement.pdf", "clean", True)
    # A technician reads contracts but not their cost: the agreement (it shows the price) is
    # withheld, and the reply never says whether there is one.
    hidden = await _listed(world, a, a.tech_b, contract)
    assert hidden.status_code == 404, hidden.text
    assert (await open_file(world, a, a.tech_b, stored["id"])).status_code == 404
    # Given the cost right, it shows and opens.
    await _grant(world, a.tech_a, ["contracts.view_costs"])
    seen = await _listed(world, a, a.tech_a, contract)
    assert seen.status_code == 200, seen.text
    assert [f["id"] for f in seen.json() if f["owner_type"] == OWNER] == [stored["id"]]
    opened = await open_file(world, a, a.tech_a, stored["id"])
    assert opened.status_code == 200, opened.text
    assert opened.content == AGREEMENT


@pytest.mark.usefixtures("files")
async def test_attaching_needs_edit_and_the_cost_right(world: World) -> None:
    a = world.a
    contract = (await _a_contract(world, a))["id"]
    await _grant(world, a.tech_a, ["contracts.view_costs"])
    reader = await upload(world, a, a.tech_a, (OWNER, contract), AGREEMENT)
    assert reader.status_code == 403, reader.text  # sees the documents, may not change them
    await _grant(world, a.tech_c, ["contracts.edit"])
    editor = await upload(world, a, a.tech_c, (OWNER, contract), AGREEMENT)
    assert editor.status_code == 404, editor.text  # may edit, but can't open what they'd manage
    requester = await upload(world, a, a.requester, (OWNER, contract), AGREEMENT)
    assert requester.status_code == 404, requester.text


@pytest.mark.usefixtures("files")
async def test_a_trashed_contracts_files_are_for_those_who_see_the_trash(world: World) -> None:
    a = world.a
    made = await _a_contract(world, a)
    await _attached(world, a, made["id"])
    await _grant(world, a.tech_a, ["contracts.view_costs"])
    trashed = await world.call(
        "DELETE", f"{BASE}/{made['id']}", a, a.admin, headers=_match(made["version"])
    )
    assert trashed.status_code == 204, trashed.text
    assert (await _listed(world, a, a.tech_a, made["id"])).status_code == 404
    kept = await _listed(world, a, a.admin, made["id"])  # admins see the trash (contracts.delete)
    assert kept.status_code == 200, kept.text
    assert [f["owner_type"] for f in kept.json()] == [OWNER]
    # Read only: even an admin can't attach to (or remove from) a contract in the trash.
    late = await upload(world, a, a.admin, (OWNER, made["id"]), AGREEMENT)
    assert late.status_code == 404, late.text
    assert [f["owner_type"] for f in (await _listed(world, a, a.admin, made["id"])).json()] == [
        OWNER
    ]


@pytest.mark.usefixtures("files")
async def test_another_tenants_contract_is_out_of_reach(world: World) -> None:
    a, b = world.a, world.b
    theirs = (await _a_contract(world, b))["id"]
    attach = await upload(world, a, a.admin, (OWNER, theirs), AGREEMENT)
    assert attach.status_code == 404, attach.text
    assert (await _listed(world, a, a.admin, theirs)).status_code == 404
    mine = (await _a_contract(world, a))["id"]
    made = await upload(world, a, a.admin, (OWNER, mine), AGREEMENT)
    assert made.status_code == 201, made.text
    rows = await world.sql(
        "SELECT count(*) AS n FROM file_links WHERE tenant_id = $1 AND owner_type = $2",
        b.tenant,
        OWNER,
    )
    assert rows[0]["n"] == 0  # nothing of tenant A's under tenant B


@pytest.mark.usefixtures("files")
async def test_an_infected_agreement_is_blocked_and_never_opens(world: World) -> None:
    a = world.a
    contract = (await _a_contract(world, a))["id"]
    made = await upload(world, a, a.admin, (OWNER, contract), EICAR, name="agreement.pdf")
    assert made.status_code == 201, made.text
    await scan_waiting(world)
    [stored] = [
        f for f in (await _listed(world, a, a.admin, contract)).json() if f["owner_type"] == OWNER
    ]
    assert (stored["state"], stored["openable"]) == ("infected", False)
    assert (await open_file(world, a, a.admin, stored["id"])).status_code != 200
