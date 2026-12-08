"""Asset import field mapping (REQ-AST-053: "with field mapping"; lane B's R1 gap).

An import may carry a mapping, one field per file column by position (0232's
`asset_imports.mapping`): renamed, reordered, extra, repeated and blank-headed columns import;
the mapping is checked before any row is read (422, no import made); a custom field mapped to
a column lands in the asset; a row's problem names the column (position and the file's
heading); the dry run changes nothing; with no mapping everything answers as before. The
preview reads a file's first rows and suggests a mapping by position, storing nothing.

Real PostgreSQL on the incident world: every organisation is new (rule 5h).
"""

import json
import uuid
from typing import Any

import pytest

from app.modules.assets.service.imports import run_asset_imports
from tests.db import test_incidents_api
from tests.db.test_asset_bulk_merge_import_api import _fresh, _job, _run
from tests.db.test_assets_api import _product
from tests.db.test_incidents_api import Org, World, problem
from tests.db.test_knowledge_api import _match, _new

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

BASE = "/assets"


async def _import(
    world: World,
    org: Org,
    content: bytes,
    mapping: list[str] | str | None,
    *,
    mode: str = "add_update",
    match_on: str = "serial_number",
) -> Any:  # noqa: ANN401 - httpx response
    params: dict[str, str] = {"name": "register.csv", "kind": "assets", "mode": mode}
    params["match_on"] = match_on
    if mapping is not None:
        params["mapping"] = mapping if isinstance(mapping, str) else json.dumps(mapping)
    return await world.call(
        "POST", f"{BASE}/imports", org, org.admin, params=params, content=content,
        headers={**_new(), "Content-Type": "application/octet-stream"},
    )  # fmt: skip


async def _imports(world: World, org: Org) -> int:
    rows = await world.sql(
        "SELECT count(*) AS n FROM asset_imports WHERE tenant_id = $1", org.tenant
    )
    return int(rows[0]["n"])


async def _assets(world: World, org: Org) -> int:
    rows = await world.sql("SELECT count(*) AS n FROM assets WHERE tenant_id = $1", org.tenant)
    return int(rows[0]["n"])


async def _field(world: World, org: Org, name: str, field_type: str = "text") -> str:
    made = await world.call(
        "POST", "/custom-fields", org, org.admin,
        json={"entity": "asset", "field_type": field_type, "labels": {"en": name}},
    )  # fmt: skip
    assert made.status_code == 201, made.text
    return str(made.json()["key"])


async def test_a_mapped_file_with_renamed_extra_and_reordered_columns_imports(
    world: World,
) -> None:
    a = world.a
    product = f"Mapped model {uuid.uuid4().hex[:6]}"
    await _product(world, a, "laptop", product)
    ref = await _field(world, a, "Bank asset reference")
    # Repeated and blank headings are fine: columns are matched by position.
    csv = (
        "Notes,,S/N,Model,Asset description,Notes\n"
        f"ignored,BR-1,MAP-1,{product},Teller PC 1,x\n"
        f"ignored,BR-2,MAP-2,{product},Teller PC 2,y\n"
    ).encode()
    mapping = ["", f"custom.{ref}", "serial_number", "product", "name", ""]
    before = await _assets(world, a)
    started = await _import(world, a, csv, mapping)
    assert started.status_code == 201, started.text
    assert started.json()["mapping"] == mapping
    stored = await world.sql(
        "SELECT mapping FROM asset_imports WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(started.json()["id"]),
    )
    saved = stored[0]["mapping"]
    assert (json.loads(saved) if isinstance(saved, str) else saved) == mapping  # its own column
    await _run(world, run_asset_imports)
    checked = await _job(world, a, started.json())
    assert checked["status"] == "checked", checked
    assert (checked["created_count"], checked["failed_count"]) == (2, 0)
    assert checked["problems"] == []
    assert await _assets(world, a) == before  # the dry run changed nothing
    ran = await world.call(
        "POST", f"{BASE}/imports/{checked['id']}/run", a, a.admin,
        headers=_match(checked["version"]),
    )  # fmt: skip
    assert ran.status_code == 200, ran.text
    assert ran.json()["mapping"] == mapping  # the run reads the file the same way
    await _run(world, run_asset_imports)
    done = await _job(world, a, checked)
    assert (done["status"], done["created_count"], done["failed_count"]) == ("done", 2, 0)
    found = await world.call("GET", BASE, a, a.admin, params={"search": "MAP-1"})
    items = found.json()["items"]
    assert [i["name"] for i in items] == ["Teller PC 1"]
    asset = await _fresh(world, a, items[0])
    assert asset["custom"] == {ref: "BR-1"}  # the custom field mapped to a blank-headed column


async def test_mapping_errors_are_422_before_any_row_and_make_no_import(world: World) -> None:
    a = world.a
    csv = b"S/N,Asset,Model,Serial\nX-1,PC,Nope,X-1\n"
    good = ["serial_number", "name", "product", ""]
    before = await _imports(world, a)
    cases: list[tuple[list[str] | str, str, dict[str, int]]] = [
        (["serial_number", "name", "product", "serial_number"], "asset_import_mapping_duplicate",
         {"column": 4}),
        (["serial_number", "name", "product", "colour"], "asset_import_mapping_unknown_field",
         {"column": 4}),
        (["serial_number", "name", "product", "custom.no_such_field"],
         "asset_import_mapping_unknown_field", {"column": 4}),
        (["serial_number", "name", "", ""], "asset_import_mapping_required", {}),
        (good[:3], "asset_import_mapping_columns", {"expected": 4, "found": 3}),
        ([*good, ""], "asset_import_mapping_columns", {"expected": 4, "found": 5}),
        ("not json", "asset_import_mapping_invalid", {}),
        ('{"S/N": "serial_number"}', "asset_import_mapping_invalid", {}),
        ('["serial_number", 3]', "asset_import_mapping_invalid", {}),
    ]  # fmt: skip
    for mapping, code, params in cases:
        refused = await _import(world, a, csv, mapping)
        assert problem(refused) == (422, code), (mapping, refused.text)
        for key, value in params.items():
            assert refused.json()["params"][key] == value, refused.text
    # In update mode only the key is required.
    update = await _import(world, a, csv, ["serial_number", "", "", ""], mode="update")
    assert update.status_code == 201, update.text
    assert await _imports(world, a) == before + 1  # only the good one made an import


async def test_a_row_problem_names_the_files_column(world: World) -> None:
    a = world.a
    csv = b"Kit,S/N,Model,\nPC,ROW-1,No such model,Nowhere\n"
    started = await _import(world, a, csv, ["name", "serial_number", "product", ""])
    assert started.status_code == 201, started.text
    await _run(world, run_asset_imports)
    checked = await _job(world, a, started.json())
    assert checked["problems"] == [
        {
            "row": 2,
            "field": "product",
            "code": "asset_product_not_found",
            "column": 3,
            "heading": "Model",
        }
    ]
    # A blank heading: the problem names the column by its position only.
    product = f"Row model {uuid.uuid4().hex[:6]}"
    await _product(world, a, "laptop", product)
    named = f"Kit,S/N,Model,\nPC,ROW-4,{product},Nowhere\n".encode()
    started = await _import(world, a, named, ["name", "serial_number", "product", "site"])
    assert started.status_code == 201, started.text
    await _run(world, run_asset_imports)
    checked = await _job(world, a, started.json())
    assert checked["problems"] == [
        {"row": 2, "field": "site", "code": "site_not_found", "column": 4}
    ]


async def test_without_a_mapping_the_fixed_headings_answer_as_before(world: World) -> None:
    a = world.a
    started = await _import(world, a, b"Serial number,Product\nFIX-1,No such model\n", None)
    assert started.status_code == 201, started.text
    assert "mapping" not in started.json()
    stored = await world.sql(
        "SELECT mapping, problems FROM asset_imports WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(started.json()["id"]),
    )
    assert stored[0]["mapping"] is None
    await _run(world, run_asset_imports)
    checked = await _job(world, a, started.json())
    assert checked["problems"] == [
        {"row": 2, "field": "product", "code": "asset_product_not_found"}
    ]
    # A heading outside the fixed set still refuses the file, as before.
    unknown = await _import(world, a, b"S/N\nFIX-2\n", None)
    await _run(world, run_asset_imports)
    failed = await _job(world, a, unknown.json())
    assert (failed["status"], failed["failure"], failed["failure_detail"]) == (
        "failed",
        "unknown_column",
        "S/N",
    )


async def test_preview_suggests_a_mapping_by_position_and_stores_nothing(world: World) -> None:
    a = world.a
    ref = await _field(world, a, "Branch code")
    csv = (
        "Asset Name,serial number,Model,,Branch code,serial number\n" + "PC,S-1,M,x,BR,S\n" * 8
    ).encode()
    before = await _imports(world, a)
    found = await world.call(
        "POST", f"{BASE}/imports/preview", a, a.admin,
        params={"name": "register.csv", "kind": "assets", "mode": "add", "match_on": "tag"},
        content=csv, headers={"Content-Type": "application/octet-stream"},
    )  # fmt: skip
    assert found.status_code == 200, found.text
    body = found.json()
    assert body["headings"] == [
        "Asset Name", "serial number", "Model", "", "Branch code", "serial number"
    ]  # fmt: skip
    assert body["samples"][0] == ["PC"] * 5  # five sample rows at most
    assert body["suggested"] == ["", "serial_number", "", "", f"custom.{ref}", ""]
    assert body["required"] == ["name", "product", "tag"]
    assert "serial_number" in body["fields"]
    names = {f["key"]: f["labels"] for f in body["custom_fields"]}
    assert names[ref]["en"] == "Branch code"
    assert await _imports(world, a) == before
    # The import's own rights: a technician without assets.manage may not preview.
    tech = await world.call(
        "POST", f"{BASE}/imports/preview", a, a.tech_a,
        params={"name": "register.csv", "kind": "assets"},
        content=csv, headers={"Content-Type": "application/octet-stream"},
    )  # fmt: skip
    assert problem(tech)[0] == 403
    # A broken workbook is refused as the import refuses it.
    broken = await world.call(
        "POST", f"{BASE}/imports/preview", a, a.admin,
        params={"name": "register.xlsx", "kind": "assets"},
        content=b"PK\x03\x04broken", headers={"Content-Type": "application/octet-stream"},
    )  # fmt: skip
    assert problem(broken) == (422, "asset_import_file_not_readable")
