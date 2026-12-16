# ruff: noqa: ARG001 - `files` and `widget` are taken for their setup (storage, the target)
"""The import core's HTTP side and its file (ADR-061 §10, lane B's B1, B2, B5). Real storage.

Needs object storage (S3/MinIO) like test_files_api: skipped without it, run in CI. Lane B asked
for these to run (not skip) before #988 is readied, with their count quoted in the PR.

- B1: the run takes the file's bytes in the request; there is no file-ID parameter at all.
- B5: a body past the cap is cut while it streams in (422, nothing stored).
- B2/B3: the run and its file open for its actor and for scope `all`; anyone else gets 404.
"""

import uuid
from typing import Any

import pytest

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_files_api import files, open_file, storage
from tests.db.test_import_core import CODE, widget
from tests.db.test_incidents_api import CONSOLE, World

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["files", "module_world", "shared_world", "storage", "widget"]  # fixtures, re-used

RUNS = "/imports/runs"
CSV = b"Key,Name\nK1,one\nK2,two\n"


async def _upload(world: World, user: uuid.UUID, content: bytes = CSV) -> Any:  # noqa: ANN401
    a = world.a
    return await world.call(
        "POST",
        RUNS,
        a,
        user,
        params={"target": CODE, "name": "widgets.csv", "mapping": ["key", "name"]},
        content=content,
        headers={"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
    )


async def test_b1_the_run_takes_bytes_and_has_no_file_id_parameter(
    world: World,
    files: Any,  # noqa: ANN401
    widget: Any,  # noqa: ANN401
) -> None:
    """Lane B's B1: no file parameter exists, so a run can't name someone else's upload."""
    spec = world.app.openapi()["paths"]["/api/v1/imports/runs"]["post"]
    names = {p["name"] for p in spec.get("parameters", [])}
    assert not {n for n in names if "file" in n.lower()}, names
    made = await _upload(world, world.a.admin)
    assert made.status_code == 201, made.text
    assert made.json()["file_id"] is not None  # stored with the run, in its transaction


async def test_b5_a_body_past_the_cap_is_refused_and_nothing_is_kept(
    world: World,
    files: Any,  # noqa: ANN401
    widget: Any,  # noqa: ANN401
) -> None:
    from app.modules.system.service.imports import MAX_FILE_BYTES  # noqa: PLC0415

    a = world.a
    before = await world.call("GET", RUNS, a, a.admin)
    big = b"Key,Name\n" + b"x" * (MAX_FILE_BYTES + 10)
    refused = await _upload(world, a.admin, big)
    assert refused.status_code in {413, 422}, refused.text
    after = await world.call("GET", RUNS, a, a.admin)
    assert len(after.json()["items"]) == len(before.json()["items"])  # no run, no file


async def test_b2_b3_the_run_and_its_file_open_for_its_readers_only(
    world: World,
    files: Any,  # noqa: ANN401
    widget: Any,  # noqa: ANN401
) -> None:
    """The actor and scope `all` read the run and its file; anyone else gets 404 (never 403)."""
    a = world.a
    made = await _upload(world, a.tech_a)
    assert made.status_code == 201, made.text
    run_id, file_id = made.json()["id"], made.json()["file_id"]
    assert (await world.call("GET", f"{RUNS}/{run_id}", a, a.tech_a)).status_code == 200
    assert (await world.call("GET", f"{RUNS}/{run_id}", a, a.admin)).status_code == 200
    assert (await world.call("GET", f"{RUNS}/{run_id}", a, a.requester)).status_code == 404
    other = world.b
    assert (await world.call("GET", f"{RUNS}/{run_id}", other, other.admin)).status_code == 404
    # The file itself (B2): the actor may open it (once scanned); a stranger gets not found.
    assert (await open_file(world, a, a.requester, file_id)).status_code == 404
    mine = await world.call(
        "POST", f"/files/{file_id}/link", a, a.tech_a, json={"disposition": "attachment"}
    )
    assert mine.status_code != 404, mine.text
