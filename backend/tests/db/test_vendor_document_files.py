"""A vendor document's files (item 34 S2; Haider Q2). Real Postgres, real S3-compatible storage.

Through the shared files service like every owner (owner `vendor_document`), with the fake
scanner (EICAR is malware), as test_contract_documents.py: reading needs vendors.view, attaching
needs vendors.manage. A removed document's files are no one's to change. Nobody reaches another
tenant's vendor or files; an infected upload is blocked and never opens.
"""

import uuid
from typing import Any

import pytest

from app.shared.files.infra.scanner import EICAR
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_audit_exports import storage
from tests.db.test_files_api import files, open_file, scan_waiting, upload
from tests.db.test_incidents_api import Org, World
from tests.db.test_knowledge_api import _match, _new

pytestmark = [pytest.mark.db, MODULE_LOOP]
__all__ = ["files", "module_world", "shared_world", "storage"]  # fixtures, re-used

OWNER = "vendor_document"
LICENCE = b"%PDF-1.4\nTrade licence TL-2026-114, valid to 31 Dec 2027.\n"


async def _a_document(world: World, org: Org) -> tuple[str, dict[str, Any]]:
    made = await world.call(
        "POST", "/procurement/vendors", org, org.admin,
        json={"name": f"V {uuid.uuid4().hex[:6]}"}, headers=_new(),
    )  # fmt: skip
    assert made.status_code == 201, made.text
    vendor = made.json()["id"]
    doc = await world.call(
        "POST", f"/procurement/vendors/{vendor}/documents", org, org.admin,
        json={"document_type": "trade_licence"}, headers=_new(),
    )  # fmt: skip
    assert doc.status_code == 201, doc.text
    return vendor, dict(doc.json())


async def _listed(world: World, org: Org, user: uuid.UUID, vendor: str) -> Any:  # noqa: ANN401 - httpx response
    return await world.call("GET", f"/files/records/vendor/{vendor}", org, user)


@pytest.mark.usefixtures("files")
async def test_readers_see_a_documents_files_and_only_managers_attach(world: World) -> None:
    a = world.a
    vendor, doc = await _a_document(world, a)
    made = await upload(world, a, a.admin, (OWNER, doc["id"]), LICENCE, name="licence.pdf")
    assert made.status_code == 201, made.text
    await scan_waiting(world)
    seen = await _listed(world, a, a.tech_a, vendor)  # vendors.view
    assert seen.status_code == 200, seen.text
    [stored] = [f for f in seen.json() if f["owner_type"] == OWNER]
    assert (stored["owner_id"], stored["state"], stored["openable"]) == (doc["id"], "clean", True)
    opened = await open_file(world, a, a.tech_a, stored["id"])
    assert opened.status_code == 200, opened.text
    assert opened.content == LICENCE
    # A technician reads vendors but may not change their documents.
    reader = await upload(world, a, a.tech_a, (OWNER, doc["id"]), LICENCE)
    assert reader.status_code == 403, reader.text
    # Without vendors.view: nothing, and never whether there is one.
    assert (await _listed(world, a, a.requester, vendor)).status_code == 404
    requester = await upload(world, a, a.requester, (OWNER, doc["id"]), LICENCE)
    assert requester.status_code == 404, requester.text


@pytest.mark.usefixtures("files")
async def test_a_removed_document_takes_no_more_files(world: World) -> None:
    a = world.a
    vendor, doc = await _a_document(world, a)
    gone = await world.call(
        "DELETE", f"/procurement/vendors/{vendor}/documents/{doc['id']}", a, a.admin,
        headers=_match(doc["version"]),
    )  # fmt: skip
    assert gone.status_code == 204, gone.text
    late = await upload(world, a, a.admin, (OWNER, doc["id"]), LICENCE)
    assert late.status_code == 404, late.text


@pytest.mark.usefixtures("files")
async def test_another_tenants_document_is_out_of_reach(world: World) -> None:
    a, b = world.a, world.b
    _vendor, theirs = await _a_document(world, b)
    attach = await upload(world, a, a.admin, (OWNER, theirs["id"]), LICENCE)
    assert attach.status_code == 404, attach.text
    rows = await world.sql(
        "SELECT count(*) AS n FROM file_links WHERE tenant_id = $1 AND owner_type = $2",
        b.tenant,
        OWNER,
    )
    assert rows[0]["n"] == 0


@pytest.mark.usefixtures("files")
async def test_an_infected_document_is_blocked_and_never_opens(world: World) -> None:
    a = world.a
    vendor, doc = await _a_document(world, a)
    made = await upload(world, a, a.admin, (OWNER, doc["id"]), EICAR, name="licence.pdf")
    assert made.status_code == 201, made.text
    await scan_waiting(world)
    [stored] = [
        f for f in (await _listed(world, a, a.admin, vendor)).json() if f["owner_type"] == OWNER
    ]
    assert (stored["state"], stored["openable"]) == ("infected", False)
    assert (await open_file(world, a, a.admin, stored["id"])).status_code != 200
