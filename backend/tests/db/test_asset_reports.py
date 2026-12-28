"""Assets as a reporting source (WP-035 port; lane C's P6 review).

The source counts exactly the assets the viewer could list (its own scope-filtered list query),
and report files name states, product types, products and vendors in the reader's language,
never as ids. Analytics' asset measures and built-in reports are lane C's.

Custom asset fields (REQ-AST-004 AC3): the list's export takes a `custom.<key>` filter and
custom columns. Headers are the fields' names (never "Unknown value"), choices and multiple
choices read as their labels, yes/no as Yes or No, a person as their name (never an ID), in
English and Arabic; money stays with `assets.view_financials`; a grouping by a custom choice is
named; a sealed or sensitive field is withheld.
"""

import io
import uuid
from typing import Any

import pytest
from openpyxl import load_workbook
from sqlalchemy import func, select

from app.core.tenancy import TenantContext
from app.modules.analytics.api.routes import STORAGE_STATE
from app.modules.analytics.service.naming import join_names
from app.modules.identity_access import subject_for
from app.shared.labels import plain_label
from app.shared.reporting import names_resolver, provider_for
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_assets_api import _add, _product
from tests.db.test_custom_fields_api import add_field
from tests.db.test_incidents_api import CONSOLE, Org, World
from tests.db.test_report_exports import MemoryStorage, _build
from tooling.db_testing import ThrowawayDatabase

pytestmark = [pytest.mark.db, MODULE_LOOP]
__all__ = ["module_world", "shared_world"]  # the fixture, used by name


async def _listed(world: World, org: Org, user: uuid.UUID) -> int:
    response = await world.call("GET", "/assets?limit=100", org, user)
    assert response.status_code == 200, response.text
    return len(response.json()["items"])


async def test_an_asset_report_counts_what_the_viewer_can_list(world: World) -> None:
    from app.modules.assets.service.reporting import AssetSource  # noqa: PLC0415 - this test only

    assert isinstance(provider_for("asset"), AssetSource)  # the real source, never a stand-in
    a = world.a
    laptop = await _product(world, a, "laptop", "Report laptop")
    for site in (None, a.s1, a.s2):
        body: dict[str, Any] = {"name": f"Counted {site}", "product_id": laptop}
        if site is not None:
            body["site_id"] = str(site)
        assert (await _add(world, a, body)).status_code == 201
    assert (await _add(world, world.b, {"name": "Other tenant"})).status_code in {201, 422}
    provider = provider_for("asset")
    for user in (a.admin, a.tech_a, a.tech_b):
        async with world.app.state.db.tenant_session(TenantContext(a.tenant, user)) as session:
            subject = await subject_for(session, a.tenant, user)
            found = await provider.source(session, subject)
            counted = await session.scalar(select(func.count()).select_from(found.rows.subquery()))
        assert counted == await _listed(world, a, user), user
        assert set(found.dimensions) <= set(found.fields.fields)  # every grouping is filterable


async def test_states_product_types_and_vendors_are_named_for_files(world: World) -> None:
    a = world.a
    laptop = await _product(world, a, "laptop", "Named laptop")
    made = (await _add(world, a, {"name": "Named", "product_id": laptop})).json()
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        for kind, value in (
            ("asset_state", made["state_id"]),
            ("asset_product_type", made["product_type_id"]),
            ("asset_product", made["product_id"]),
        ):
            resolver = names_resolver(kind)
            assert resolver is not None, kind
            found = await resolver(session, [value, "not-an-id"], "ar", "")
            assert found.get(value), kind  # a name, in Arabic or else English
            assert "not-an-id" not in found
        vendors = names_resolver("vendor")
        assert vendors is not None
        assert await vendors(session, [str(uuid.uuid4())], "en", "") == {}


async def test_the_asset_built_ins_run_and_name_their_values_in_the_reader_s_language(
    world: World,
) -> None:
    """Lane C's asset reports: they run for the admin, and a run names states for the screen."""
    from app.modules.analytics.domain.builtin import BUILTIN  # noqa: PLC0415 - this test only
    from tests.db.test_incidents_api import CONSOLE  # noqa: PLC0415 - this test only

    a = world.a
    laptop = await _product(world, a, "laptop", "Named for screen")
    assert (await _add(world, a, {"name": "On screen", "product_id": laptop})).status_code == 201
    for code in (
        "assets_by_state",
        "assets_by_product_type",
        "assets_warranty_ending",
        "assets_by_age",
        "assets_by_site",  # BID-054
    ):
        report = BUILTIN[code]
        ran = await world.call(
            "POST",
            "/reports/run",
            a,
            a.admin,
            json={"definition": report.definition.model_dump(mode="json"), "language": "ar"},
            headers=CONSOLE,
        )
        assert ran.status_code == 200, (code, ran.text)
        body = ran.json()
        if code == "assets_by_state":
            keys = {row["keys"][0] for row in body["rows"]}
            assert keys
            assert set(body["names"]["state_id"]) == keys  # every state named, none as an id


async def test_bid054_assets_by_site_and_by_type_category_and_kind(world: World) -> None:
    """BID-054: "Assets by site" counts each site's assets; the type's category and kind group.

    Both run as the reporting role (/reports/run), which reads the type only through its tree
    view: 9054 gives the view the category and kind. Codes are labelled by their prefix.
    """
    from tests.db.test_incidents_api import CONSOLE  # noqa: PLC0415 - this test only

    a = world.a
    tag = uuid.uuid4().hex[:6]
    laptop = await _product(world, a, "laptop", f"Sited laptop {tag}")
    for site in (a.s1, a.s1, a.s2):
        body = {"name": f"Sited {tag}", "product_id": laptop, "site_id": str(site)}
        assert (await _add(world, a, body)).status_code == 201

    async def run(group_by: list[dict[str, str]], language: str = "en") -> dict[str, Any]:
        definition = {
            "entity": "asset",
            "group_by": group_by,
            "measures": ["count"],
            "filter": {"field": "product_id", "op": "eq", "value": laptop},
        }
        ran = await world.call(
            "POST",
            "/reports/run",
            a,
            a.admin,
            json={"definition": definition, "language": language},
            headers=CONSOLE,
        )
        assert ran.status_code == 200, ran.text
        result: dict[str, Any] = ran.json()
        return result

    by_site = await run([{"field": "site_id"}])
    counts = {row["keys"][0]: row["values"][0] for row in by_site["rows"]}
    assert counts == {str(a.s1): 2, str(a.s2): 1}
    by_type = await run([{"field": "type_category"}, {"field": "type_kind"}])
    assert {tuple(row["keys"]) for row in by_type["rows"]} == {("it", "asset")}
    # Codes reach the screen through their labels: the groups say which prefix names them.
    prefixes = {g["field"]: (g["kind"], g["label_prefix"]) for g in by_type["groups"]}
    assert prefixes == {
        "type_category": ("code", "asset_type_category"),
        "type_kind": ("code", "asset_type_kind"),
    }


# --- custom fields in the list's export (REQ-AST-004 AC3) ------------------------------------

BASE_COLUMNS = ["tag", "name"]
ARABIC = {"Floor": "الطابق", "Systems": "الأنظمة", "Spare": "احتياطي", "Custodian": "الأمين"}


def _choice(en: str, ar: str) -> dict[str, Any]:
    return {"labels": {"en": en, "ar": ar}}


async def _custom_fields(world: World, org: Org) -> dict[str, dict[str, Any]]:
    """A choice, a multiple choice, a yes/no and a person field on assets, named in en and ar."""
    specs: dict[str, tuple[str, dict[str, Any]]] = {
        "Floor": ("choice", {"choices": [_choice("Ground", "أرضي"), _choice("First", "الأول")]}),
        "Systems": (
            "multi_choice",
            {"choices": [_choice("Mail", "البريد"), _choice("VPN", "VPN")]},
        ),
        "Spare": ("yes_no", {}),
        "Custodian": ("person", {}),
    }
    return {
        name: await add_field(
            world,
            org,
            entity="asset",
            field_type=kind,
            labels={"en": name, "ar": ARABIC[name]},
            **extra,
        )
        for name, (kind, extra) in specs.items()
    }


def _codes(field: dict[str, Any]) -> list[str]:
    return [c["code"] for c in field["choices"]]


async def _export(
    world: World,
    migrated_db: ThrowawayDatabase,
    user: uuid.UUID,
    language: str,
    definition: dict[str, Any],
) -> Any:  # noqa: ANN401 - the workbook, or the refused response
    """Ask for the list's records export as `user`, build it as the worker does, read it."""
    a = world.a
    storage = MemoryStorage()
    setattr(world.app.state, STORAGE_STATE, storage)  # the shared world puts it back
    requested = await world.call(
        "POST",
        "/reports/exports",
        a,
        user,
        json={
            "title": "Assets",
            "format": "xlsx",
            "content": "records",
            "language": language,
            "definition": {"entity": "asset", "measures": ["count"], **definition},
        },
        headers=CONSOLE,
    )
    if requested.status_code != 202:
        return requested
    export_id = requested.json()["id"]
    await _build(migrated_db, storage, a, export_id)
    listed = await world.call("GET", "/reports/exports", a, user)
    mine = next(e for e in listed.json() if e["id"] == export_id)
    assert mine["status"] == "ready", mine
    data = (await world.call("GET", f"/reports/exports/{export_id}/file", a, user)).content
    return load_workbook(io.BytesIO(data))


def _cells(sheet: Any) -> list[list[Any]]:  # noqa: ANN401 - an openpyxl sheet
    return [[c.value for c in row] for row in sheet.iter_rows()]


@pytest.mark.parametrize("language", ["en", "ar"])
async def test_the_list_export_takes_a_custom_filter_and_names_custom_columns(
    world: World, migrated_db: ThrowawayDatabase, language: str
) -> None:
    a = world.a
    f = await _custom_fields(world, a)
    _ground, first = _codes(f["Floor"])
    mail, vpn = _codes(f["Systems"])
    laptop = await _product(world, a, "laptop", f"Custom export {uuid.uuid4().hex[:6]}")
    wanted = await _add(
        world,
        a,
        {
            "name": "Exported laptop",
            "product_id": laptop,
            "custom": {
                f["Floor"]["key"]: first,
                f["Systems"]["key"]: [mail, vpn],
                f["Spare"]["key"]: True,
                f["Custodian"]["key"]: str(a.tech_a),
            },
        },
    )
    assert wanted.status_code == 201, wanted.text
    left_out = await _add(
        world,
        a,
        {"name": "Ground laptop", "product_id": laptop, "custom": {f["Floor"]["key"]: _ground}},
    )
    assert left_out.status_code == 201, left_out.text
    keys = [f"custom.{f[name]['key']}" for name in ("Floor", "Systems", "Spare", "Custodian")]
    workbook = await _export(
        world,
        migrated_db,
        a.admin,
        language,
        {
            "filter": {"field": keys[0], "op": "eq", "value": first},
            "group_by": [{"field": keys[0]}],
            "columns": [*BASE_COLUMNS, *keys, "purchase_price"],
        },
    )
    unknown = plain_label("reports.unknown_value", language)
    summary, records = workbook.worksheets
    for sheet in (summary, records):
        assert unknown not in {cell for row in _cells(sheet) for cell in row}, sheet.title
    names = ["Floor", "Systems", "Spare", "Custodian"]
    headers = [ARABIC[n] if language == "ar" else n for n in names]
    # The summary's grouping by the custom choice is named, never its code.
    first_name = "الأول" if language == "ar" else "First"
    summary_cells = {cell for row in _cells(summary) for cell in row}
    assert headers[0] in summary_cells
    assert first_name in summary_cells
    assert first not in summary_cells
    rows = _cells(records)
    at = next(i for i, row in enumerate(rows) if headers[0] in row)
    header, found = rows[at], rows[at + 1 :]
    assert header[2:6] == headers
    assert header[6] == plain_label("report_field.purchase_price", language)  # money: may see it
    assert len(found) == 1  # the filter: only the first-floor asset
    (row,) = found
    assert row[1] == "Exported laptop"
    floor, systems, spare, custodian = row[2:6]
    assert floor == first_name
    mail_name = "البريد" if language == "ar" else "Mail"
    assert systems == join_names([mail_name, "VPN"])  # each choice named, never the codes
    assert spare == plain_label("filter.yes", language)
    assert custodian
    assert custodian != str(a.tech_a)  # a person's name, never their ID
    assert custodian != unknown


async def test_a_viewer_without_money_gets_custom_columns_but_no_money(
    world: World, migrated_db: ThrowawayDatabase
) -> None:
    a = world.a
    f = await _custom_fields(world, a)
    _ground, first = _codes(f["Floor"])
    laptop = await _product(world, a, "laptop", f"No money {uuid.uuid4().hex[:6]}")
    made = await _add(
        world,
        a,
        {
            "name": "Technician's view",
            "product_id": laptop,
            "purchase_price": "900.00",
            "custom": {f["Floor"]["key"]: first, f["Spare"]["key"]: False},
        },
    )
    assert made.status_code == 201, made.text
    keys = [f"custom.{f['Floor']['key']}", f"custom.{f['Spare']['key']}"]
    condition = {"field": keys[0], "op": "eq", "value": first}
    # tech_a: assets.view and reports.export, never assets.view_financials.
    workbook = await _export(
        world,
        migrated_db,
        a.tech_a,
        "en",
        {"filter": condition, "columns": [*BASE_COLUMNS, *keys]},
    )
    rows = _cells(workbook.worksheets[1])
    at = next(i for i, row in enumerate(rows) if "Floor" in row)
    assert rows[at] == ["Asset tag", "Name", "Floor", "Spare"]
    assert [r[1:] for r in rows[at + 1 :]] == [["Technician's view", "First", "No"]]
    assert "900.00" not in {str(c) for r in rows for c in r}
    # Asked for anyway, money is refused outright (as before): not even a field for them, so
    # an unknown column, never a blank one.
    refused = await _export(
        world,
        migrated_db,
        a.tech_a,
        "en",
        {"filter": condition, "columns": [*BASE_COLUMNS, *keys, "purchase_price"]},
    )
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "invalid_report"
    assert refused.json()["errors"] == [
        {
            "field": "columns[4]",
            "code": "unknown_column",
            "message_key": "errors.field.unknown_column",
            "params": {},
        }
    ]


async def test_custom_asset_fields_are_named_for_files_and_sealed_ones_are_withheld(
    world: World,
) -> None:
    a = world.a
    f = await _custom_fields(world, a)
    sensitive = await add_field(
        world, a, entity="asset", field_type="text", labels={"en": "Licence key"}
    )
    # Marked sensitive and sealed as the sealing switch leaves it (test_sealed_custom_fields).
    await world.sql(
        "UPDATE custom_fields SET sensitive = true, seal_state = 'sealed'"
        " WHERE tenant_id = $1 AND entity = 'asset' AND key = $2",
        a.tenant,
        sensitive["key"],
    )
    async with world.app.state.db.tenant_session(TenantContext(a.tenant, a.admin)) as session:
        subject = await subject_for(session, a.tenant, a.admin)
        found = await provider_for("asset").source(session, subject)
        fields = names_resolver("asset.custom_field")
        choices_ = names_resolver("asset.custom")
        assert fields is not None
        assert choices_ is not None
        named = await fields(session, (), "ar", "")
        floor = f"custom.{f['Floor']['key']}"
        assert named[floor] == ARABIC["Floor"]
        codes = _codes(f["Floor"])
        assert await choices_(session, codes, "en", floor) == dict(
            zip(codes, ["Ground", "First"], strict=True)
        )
    # Choice, yes/no and person group; a multiple choice is a column, not a grouping.
    assert floor in found.dimensions
    assert f"custom.{f['Spare']['key']}" in found.dimensions
    assert found.dimensions[f"custom.{f['Custodian']['key']}"].reference == "user"
    systems = f"custom.{f['Systems']['key']}"
    assert systems in found.fields.fields
    assert systems not in found.dimensions
    # A sensitive field is never a field of the report: refused as not permitted, never blank.
    assert f"custom.{sensitive['key']}" in found.withheld
    assert f"custom.{sensitive['key']}" not in found.fields.fields


async def test_a_type_narrowed_viewer_s_asset_report_runs_as_the_reporting_role(
    world: World,
) -> None:
    """ADR-053 type rule (0234): the subtree reads the type tree view, never the type table.

    Before 0234 the reporting role could not read `asset_product_types`, so the report of a
    viewer with a type rule failed with "permission denied". As the CMDB test does for CIs: the
    narrowed rows run as supportx_report, and hold only that type's assets.
    """
    from tests.db.test_assets_api import _types  # noqa: PLC0415 - this test only
    from tests.db.test_resource_access import _edition, _holding, _rule  # noqa: PLC0415 - as above

    a = world.a
    await _edition(world, a, "enterprise")
    tag = uuid.uuid4().hex[:6]
    laptop = await _product(world, a, "laptop", f"Typed laptop {tag}")
    phone = await _product(world, a, "phone", f"Typed phone {tag}")
    made = {}
    for name, product in (("laptop", laptop), ("phone", phone)):
        added = await _add(world, a, {"name": f"Typed {name} {tag}", "product_id": product})
        assert added.status_code == 201, added.text
        made[name] = uuid.UUID(added.json()["id"])
    laptop_type = (await _types(world, a))["laptop"]["id"]
    async with _holding(world, a, a.requester, [("assets.view", "all")]) as narrowed:
        rule = await _rule(world, a, narrowed, "asset", {"product_type_ids": [laptop_type]})
        assert rule.status_code == 201, rule.text
        await _edition(world, a, "enterprise")  # drops the cached subjects
        context = TenantContext(a.tenant, a.requester)
        async with world.app.state.db.tenant_session(context) as session:
            subject = await subject_for(session, a.tenant, a.requester)
            found = await provider_for("asset").source(session, subject)
        rows = found.rows.subquery()
        async with world.app.state.db.reporting_session(context, timeout_seconds=30) as report:
            seen = set(await report.scalars(select(rows.c.id)))
            counted = await report.scalar(select(func.count()).select_from(rows))
    assert made["laptop"] in seen
    assert made["phone"] not in seen
    assert counted == len(seen)
    types = await world.sql(
        "SELECT DISTINCT product_type_id FROM assets WHERE tenant_id = $1 AND id = ANY($2::uuid[])",
        a.tenant,
        list(seen),
    )
    assert {str(r["product_type_id"]) for r in types} == {laptop_type}
    await _edition(world, a, "enterprise")  # the role is gone: drop the cached subject
