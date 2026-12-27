"""A software licence's agreement and terms (WP-065; DIBPL Annexure B item 24; 0279). Real Postgres.

Uploaded to the licence through the shared files service, on real S3-compatible storage with the
fake scanner (EICAR is malware), as test_files_api.py. Whoever may read software sees the files;
only software.manage attaches and removes; nobody reaches another tenant's licence or files, and
an infected upload is blocked like any other.
"""

import uuid
from typing import Any

import pytest

from app.shared.files.infra.scanner import EICAR
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_audit_exports import storage
from tests.db.test_files_api import files, open_file, scan_waiting, upload
from tests.db.test_incidents_api import Org, World
from tests.db.test_software_licences_api import _licence, _title, _types

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["files", "module_world", "shared_world", "storage"]  # fixtures, re-used

OWNER = "software_licence"
AGREEMENT = b"%PDF-1.4\nThe licence agreement and its terms.\n"


async def _a_licence(world: World, org: Org) -> str:
    title = await _title(world, org)
    volume = (await _types(world, org))["volume"]
    made = await _licence(
        world, org, title_id=title["id"], licence_type_id=volume["id"], quantity=5
    )
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


async def _listed(world: World, org: Org, user: uuid.UUID, licence: str) -> Any:  # noqa: ANN401 - httpx response
    return await world.call("GET", f"/files/records/{OWNER}/{licence}", org, user)


@pytest.mark.usefixtures("files")
async def test_a_manager_attaches_the_agreement_readers_see_it_once_clean(world: World) -> None:
    a = world.a
    licence = await _a_licence(world, a)
    made = await upload(world, a, a.admin, (OWNER, licence), AGREEMENT, name="agreement.pdf")
    assert made.status_code == 201, made.text
    await scan_waiting(world)
    seen = await _listed(world, a, a.tech_a, licence)  # a technician reads software
    assert seen.status_code == 200, seen.text
    [stored] = [f for f in seen.json() if f["owner_type"] == OWNER]
    assert (stored["name"], stored["state"], stored["openable"]) == ("agreement.pdf", "clean", True)
    opened = await open_file(world, a, a.tech_a, stored["id"])
    assert opened.status_code == 200, opened.text
    assert opened.content == AGREEMENT


@pytest.mark.usefixtures("files")
async def test_reading_software_is_not_enough_to_attach_and_nothing_without_it(
    world: World,
) -> None:
    a = world.a
    licence = await _a_licence(world, a)
    tech = await upload(world, a, a.tech_a, (OWNER, licence), AGREEMENT)
    assert tech.status_code == 403, tech.text  # sees the licence, may not change its files
    requester = await _listed(world, a, a.requester, licence)
    assert requester.status_code == 404, requester.text  # can't read software: not even "exists"
    refused = await upload(world, a, a.requester, (OWNER, licence), AGREEMENT)
    assert refused.status_code == 404, refused.text


@pytest.mark.usefixtures("files")
async def test_another_tenants_licence_is_out_of_reach(world: World) -> None:
    a, b = world.a, world.b
    theirs = await _a_licence(world, b)
    attach = await upload(world, a, a.admin, (OWNER, theirs), AGREEMENT)
    assert attach.status_code == 404, attach.text
    assert (await _listed(world, a, a.admin, theirs)).status_code == 404
    mine = await _a_licence(world, a)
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
    licence = await _a_licence(world, a)
    made = await upload(world, a, a.admin, (OWNER, licence), EICAR, name="agreement.pdf")
    assert made.status_code == 201, made.text
    await scan_waiting(world)
    [stored] = [
        f for f in (await _listed(world, a, a.admin, licence)).json() if f["owner_type"] == OWNER
    ]
    assert (stored["state"], stored["openable"]) == ("infected", False)
    assert (await open_file(world, a, a.admin, stored["id"])).status_code != 200
