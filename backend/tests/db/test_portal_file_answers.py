"""File answers on request forms (D-237): claimed from the requester's own drafts, with the request.

Real PostgreSQL with RLS and real S3-compatible storage (the files tests' fixtures). Lane B's four
rules: (1) an answer's file must be the requester's own live draft, else that answer's
`unknown_value`, worded like not found; (2) it is claimed in the request's own transaction; (3)
it is then read through the record's file list; (4) someone else's draft, in this tenant or
another, is refused and stays theirs alone. Plus: a deleted draft is refused, a file still being
scanned stays closed after the claim, one file has one place, the files-per-upload limit counts
the whole request, and a refused request claims nothing.
"""

import uuid
from typing import Any

from app.shared.files.service.core import FileServices
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_audit_exports import storage
from tests.db.test_files_api import files, open_file, scan_waiting, upload
from tests.db.test_incidents_api import Org, World
from tests.db.test_service_requests_api import an_item

pytestmark = MODULE_LOOP

__all__ = ["files", "module_world", "shared_world", "storage"]  # the fixtures, re-used

PORTAL = {"X-SupportX-Client": "portal"}
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64

PHOTO = {"key": "photo", "label": {"en": "Photo"}, "kind": "attachment", "required": True}
PROOF = {"key": "proof", "label": {"en": "Proof"}, "kind": "attachment"}


async def _draft(world: World, org: Org, user: uuid.UUID, name: str = "shot.png") -> str:
    made = await upload(world, org, user, ("draft", user), PNG, name)
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


async def _item(world: World, org: Org, *questions: dict[str, Any]) -> dict[str, Any]:
    return await an_item(world, org, questions=list(questions) or [PHOTO])


async def _raise(
    world: World, org: Org, user: uuid.UUID, item: dict[str, Any], answers: dict[str, Any]
) -> Any:  # noqa: ANN401 - the response
    return await world.call(
        "POST",
        "/service-requests",
        org,
        user,
        json={
            "subject": "Broken screen",
            "requester_id": str(user),
            "catalog_item_id": item["id"],
            "answers": answers,
        },
        headers={"Idempotency-Key": str(uuid.uuid4()), **PORTAL},
    )


def _codes(response: Any) -> set[tuple[str, str]]:  # noqa: ANN401 - the response
    return {(e["field"], e["code"]) for e in response.json()["errors"]}


async def _link(world: World, file_id: str) -> tuple[str, uuid.UUID]:
    [row] = await world.sql(
        "SELECT owner_type, owner_id FROM file_links WHERE file_id = $1", uuid.UUID(file_id)
    )
    return str(row["owner_type"]), row["owner_id"]


async def test_the_requesters_own_draft_is_claimed_with_the_request(
    world: World, files: FileServices
) -> None:
    del files
    a = world.a
    item = await _item(world, a)
    photo = await _draft(world, a, a.requester)
    made = await _raise(world, a, a.requester, item, {"photo": [photo]})
    assert made.status_code == 201, made.text
    record = made.json()
    assert await _link(world, photo) == ("work_item", uuid.UUID(record["id"]))
    # Rule 3: read through the record's file list, by the requester and by staff.
    for user in (a.requester, a.admin):
        listed = await world.call("GET", f"/files/records/service_request/{record['id']}", a, user)
        assert listed.status_code == 200, listed.text
        assert photo in [f["id"] for f in listed.json()]
    # Still being scanned: claimed, but closed until it is clean; then it opens for staff.
    pending = await open_file(world, a, a.admin, photo)
    assert pending.status_code == 409, pending.text
    await scan_waiting(world)
    opened = await open_file(world, a, a.admin, photo)
    assert opened.status_code == 200, opened.text


async def test_someone_elses_draft_is_refused_and_stays_theirs(
    world: World, files: FileServices
) -> None:
    del files
    a, b = world.a, world.b
    item = await _item(world, a)
    colleague = await _draft(world, a, a.requester2)  # the same tenant
    stranger = await _draft(world, b, b.requester)  # another tenant (RLS hides it)
    for other in (colleague, stranger):
        refused = await _raise(world, a, a.requester, item, {"photo": [other]})
        assert refused.status_code == 422, refused.text
        assert _codes(refused) == {
            ("body.answers.photo", "unknown_value")
        }  # never "someone else's"
    assert await _link(world, colleague) == ("draft", a.requester2)
    assert await _link(world, stranger) == ("draft", b.requester)
    seen = await world.call("GET", f"/files/{colleague}", a, a.requester)
    assert seen.status_code == 404, seen.text  # still opens only for its uploader
    own = await world.call("GET", f"/files/{colleague}", a, a.requester2)
    assert own.status_code == 200, own.text


async def test_a_deleted_draft_is_refused(world: World, files: FileServices) -> None:
    del files
    a = world.a
    item = await _item(world, a)
    photo = await _draft(world, a, a.requester)
    removed = await world.call("DELETE", f"/files/{photo}", a, a.requester)
    assert removed.status_code in {200, 204}, removed.text
    refused = await _raise(world, a, a.requester, item, {"photo": [photo]})
    assert refused.status_code == 422, refused.text
    assert _codes(refused) == {("body.answers.photo", "unknown_value")}


async def test_one_file_has_one_place(world: World, files: FileServices) -> None:
    del files
    a = world.a
    item = await _item(world, a, PHOTO, PROOF)
    photo = await _draft(world, a, a.requester)
    receipt = await _draft(world, a, a.requester, "receipt.png")
    twice = await _raise(world, a, a.requester, item, {"photo": [photo], "proof": [photo]})
    assert twice.status_code == 422, twice.text
    assert _codes(twice) == {("body.answers.proof", "unknown_value")}
    assert await _link(world, photo) == ("draft", a.requester)  # a refused request claims nothing
    made = await _raise(
        world,
        a,
        a.requester,
        item,
        {"photo": [photo], "proof": [receipt]},
    )
    assert made.status_code == 201, made.text
    for claimed in (photo, receipt):
        assert await _link(world, claimed) == ("work_item", uuid.UUID(made.json()["id"]))


async def test_the_files_per_upload_limit_counts_the_whole_request(
    world: World, files: FileServices
) -> None:
    del files
    a = world.a
    await world.sql(
        "INSERT INTO file_settings (tenant_id, max_file_mb, max_batch, blocked_extensions)"
        " VALUES ($1, 25, 2, '{}') ON CONFLICT (tenant_id) DO UPDATE SET max_batch = 2",
        a.tenant,
    )
    item = await _item(world, a, PHOTO, PROOF)
    three = [await _draft(world, a, a.requester, f"{n}.png") for n in range(3)]
    refused = await _raise(world, a, a.requester, item, {"photo": three[:2], "proof": three[2:]})
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "too_many_files"
    assert refused.json()["params"] == {"max": 2}
    assert all([await _link(world, f) == ("draft", a.requester) for f in three])
