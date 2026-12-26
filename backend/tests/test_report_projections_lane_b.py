"""Lane B's report projections without a database (ADR-056; migration 0234).

- The three projections are registered under their agreed names, keyed by `id`, and every
  column they declare is in their view's SQL; the person view has no contact column.
- Every column the asset and CI lists' grant conditions can name is in the view, so the list's
  predicate always moves (`rebound`); a missing one raises instead of reading the base table.
- `visible_rows` IS the list's predicate, moved (the no-drift check): the same SQL with the
  base tables' names swapped for the views'. Full access is `true()`; no right is `false`.
- ADR-053 criteria (state, type subtree, site, group) and the managing-group scope land on the
  view's columns; an asset type rule reads the type-tree view, never `asset_product_types`.
- Money only with `assets.view_financials`; internal columns are never offered; a request whose
  grant masks names is offered no person field; the name is a person dimension.
The DB behaviour (tenants, grants, joins, counts) is tests/db/test_report_projections_lane_b.py.
"""

import importlib
import re
import uuid
from collections.abc import Mapping
from types import MappingProxyType, SimpleNamespace
from typing import Any, cast

import pytest
from sqlalchemy import ClauseElement, ColumnElement, Table, column, table, true
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.core.tenancy import TenantContext
from app.modules.assets.infra.models import Asset
from app.modules.assets.service import projection as asset_projection
from app.modules.assets.service.assets import ASSET_FIELDS, asset_scope
from app.modules.cmdb.service import projection as ci_projection
from app.modules.cmdb.service.cis import CI_FIELDS, ci_scope
from app.modules.identity_access import UnboundColumnError, rebound
from app.modules.identity_access.domain import resource_access as rules
from app.modules.identity_access.domain.policy import Grant, Subject
from app.modules.identity_access.service import person_projection
from app.shared.reporting import projection_for, registered_projections

MIGRATION = importlib.import_module("migrations.versions.0234_report_projections_lane_b")
# 0264 (WP-065 B7) redefined the asset view with the cost centre's ID, and 0293 (BID-005) with
# where the asset is, and 0294 (BID-011) with its location holder: the latest definition.
_WHERE = importlib.import_module("migrations.versions.0294_asset_location_holder")
VIEWS: Mapping[str, str] = {
    **MIGRATION.VIEWS,
    "rpt_assets_asset": _WHERE.ASSET_VIEW_SQL,
}

ROLE = uuid.UUID(int=1)
STATE = str(uuid.UUID(int=21))
TYPE = str(uuid.UUID(int=22))
SITE = str(uuid.UUID(int=23))
GROUP = str(uuid.UUID(int=24))
MY_GROUP = uuid.UUID(int=25)
MY_SITE = uuid.UUID(int=26)

# SQLAlchemy's PostgreSQL dialect class is untyped; one instance, made once.
_PG = postgresql.dialect()  # type: ignore[no-untyped-call]


def _sql(statement: ClauseElement) -> str:
    return str(statement.compile(dialect=_PG, compile_kwargs={"literal_binds": True}))


def _subject(
    grants: Mapping[str, tuple[Grant, ...]],
    resource_access: rules.Compiled = rules.EMPTY,
) -> Subject:
    return Subject(
        tenant_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        role_keys=frozenset({"custom"}),
        is_tenant_admin=False,
        grants=MappingProxyType(dict(grants)),
        site_ids=frozenset({MY_SITE}),
        group_ids=frozenset({MY_GROUP}),
        resource_access=resource_access,
    )


def _narrowed(resource: str, permission: str, criteria: Mapping[str, Any]) -> Subject:
    held: rules.RoleGrants = MappingProxyType({permission: (("all", None),)})
    access = rules.compile_access({ROLE: held}, [(ROLE, resource, criteria)])
    return _subject({permission: (Grant("all"),)}, access)


def _same_cte_names(sql: str) -> str:
    # Each subtree query numbers its CTE (two rules must not share one): compare without it.
    return re.sub(r"(ra_(?:asset_)?roots)_\d+", r"\1_n", sql)


def _session(*, mask_names: bool) -> AsyncSession:
    context = TenantContext(uuid.uuid4(), uuid.uuid4(), mask_names=mask_names)
    return cast("AsyncSession", SimpleNamespace(info={SESSION_TENANT_KEY: context}))


# --- registration and the views' columns --------------------------------------------------------


def test_the_three_projections_are_registered_under_their_agreed_names() -> None:
    assert projection_for("identity_access.person") is person_projection.PROJECTION
    assert projection_for("assets.asset") is asset_projection.PROJECTION
    assert projection_for("cmdb.ci") is ci_projection.PROJECTION
    for found in (person_projection.PROJECTION, asset_projection.PROJECTION):
        assert found.key == "id"
    assert ci_projection.PROJECTION.key == "id"


def test_every_asset_or_cmdb_projection_is_a_scoped_one() -> None:
    """As the guard pins the reporting sources: a new one must be added here with its proof."""
    owned = sorted(p for p in registered_projections() if p.startswith(("assets.", "cmdb.")))
    assert owned == ["assets.asset", "cmdb.ci"], owned


@pytest.mark.parametrize(
    ("view", "declared"),
    [
        ("rpt_identity_access_person", person_projection.VIEW_TABLE),
        ("rpt_assets_asset", asset_projection.VIEW_TABLE),
        ("rpt_assets_product_type_tree", asset_projection.TYPE_TREE_TABLE),
        ("rpt_cmdb_ci", ci_projection.VIEW_TABLE),
    ],
)
def test_every_declared_column_is_in_the_view(view: str, declared: Any) -> None:  # noqa: ANN401 - a TableClause
    sql = VIEWS[view]
    assert declared.name == view
    for name in declared.c.keys():  # noqa: SIM118 - a ColumnCollection, not a dict
        assert re.search(rf"\.{name}\b|\bAS {name}\b", sql), (view, name)
    # Every view names its own tenant (it runs as its owner, so RLS does not narrow it).
    assert "tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid" in sql


def test_the_live_views_leave_removed_rows_out() -> None:
    for view in ("rpt_identity_access_person", "rpt_assets_asset", "rpt_cmdb_ci"):
        assert "deleted_at IS NULL" in VIEWS[view], view
    assert "security_invoker" not in " ".join(VIEWS.values())


def test_the_person_view_names_and_nothing_else() -> None:
    sql = VIEWS["rpt_identity_access_person"].lower()
    for contact in ("email", "phone", "mobile", "external_subject", "username", "first_name"):
        assert contact not in sql, contact
    # A name that is an address reads as empty (the console's stand-in), never the address.
    assert "strpos(u.display_name, '@') > 0 then ''" in sql
    assert set(person_projection.FIELDS) == {"name"}
    dimension = person_projection.FIELDS["name"].dimension
    assert dimension is not None
    assert dimension.is_person  # grouping or filtering by it is per-person (REQ-DSH-040)


def test_no_projection_offers_custom_values_notes_or_free_text_bodies() -> None:
    for sql in VIEWS.values():
        for column_name in ("custom", "description", "notes", "attributes", "sources"):
            assert not re.search(rf"\.{column_name}\b", sql), column_name


@pytest.mark.parametrize(
    ("fields", "view"),
    [(ASSET_FIELDS, asset_projection.VIEW_TABLE), (CI_FIELDS, ci_projection.VIEW_TABLE)],
)
def test_every_column_a_grant_condition_names_is_in_the_view(fields: Any, view: Any) -> None:  # noqa: ANN401 - ResourceFields and a TableClause
    for name, field in fields.fields.items():
        assert field.column.name in view.c, name


# --- rebound -------------------------------------------------------------------------------------


def test_rebound_refuses_a_column_the_view_lacks() -> None:
    narrow = table("rpt_narrow", column("id"))
    targets = cast("Mapping[Table, Any]", {Asset.__table__: narrow})
    with pytest.raises(UnboundColumnError, match=r"assets\.site_id"):
        rebound(Asset.site_id == uuid.uuid4(), targets)


def test_rebound_keeps_true_as_true() -> None:
    assert _sql(rebound(true(), asset_projection.TARGETS)) == _sql(true())


# --- no drift: visible_rows is the list's predicate, moved -------------------------------------


def _asset_subjects() -> list[Subject]:
    condition = MappingProxyType({"field": "vendor_id", "op": "eq", "value": str(uuid.uuid4())})
    return [
        _subject({"assets.view": (Grant("all"),)}),
        _subject({"assets.view": (Grant("group"),)}),
        _subject({"assets.view": (Grant("site"),)}),
        _subject({"assets.view": (Grant("all", condition),)}),
        _subject({}),
        _narrowed("asset", "assets.view", {"state_ids": [STATE]}),
        _narrowed("asset", "assets.view", {"product_type_ids": [TYPE]}),
        _narrowed("asset", "assets.view", {"site_ids": [SITE]}),
        _narrowed("asset", "assets.view", {"managed_by_group_ids": [GROUP]}),
    ]


def _ci_subjects() -> list[Subject]:
    condition = MappingProxyType({"field": "criticality", "op": "eq", "value": "high"})
    return [
        _subject({"cmdb.view": (Grant("all"),)}),
        _subject({"cmdb.view": (Grant("group"),)}),
        _subject({"cmdb.view": (Grant("site"),)}),
        _subject({"cmdb.view": (Grant("own"),)}),
        _subject({"cmdb.view": (Grant("all", condition),)}),
        _subject({}),
        _narrowed("ci", "cmdb.view", {"state_ids": [STATE]}),
        _narrowed("ci", "cmdb.view", {"type_ids": [TYPE]}),
        _narrowed("ci", "cmdb.view", {"owner_group_ids": [GROUP]}),
        _narrowed("ci", "cmdb.view", {"criticality_max": "medium"}),
    ]


def _asset_moved(sql: str) -> str:
    return sql.replace("asset_product_types", "rpt_assets_product_type_tree").replace(
        "assets.", "rpt_assets_asset."
    )


@pytest.mark.parametrize("subject", _asset_subjects())
def test_the_asset_projection_rows_are_the_asset_list_s(subject: Subject) -> None:
    listed = _sql(asset_scope(subject))
    moved = _sql(asset_projection.visible_predicate(subject))
    assert _same_cte_names(moved) == _same_cte_names(_asset_moved(listed))
    assert " assets." not in f" {moved}"
    assert "asset_product_types" not in moved


@pytest.mark.parametrize("subject", _ci_subjects())
def test_the_ci_projection_rows_are_the_ci_list_s(subject: Subject) -> None:
    listed = _sql(ci_scope(subject))
    moved = _sql(ci_projection.visible_predicate(subject))
    assert _same_cte_names(moved) == _same_cte_names(listed.replace("cmdb_cis.", "rpt_cmdb_ci."))
    assert "cmdb_cis." not in moved


def test_full_access_is_true_and_no_right_is_false() -> None:
    everything = _subject({"assets.view": (Grant("all"),), "cmdb.view": (Grant("all"),)})
    assert _sql(asset_projection.visible_predicate(everything)) == "true"
    assert _sql(ci_projection.visible_predicate(everything)) == "true"
    nothing = _subject({})
    assert _sql(asset_projection.visible_predicate(nothing)) == "false"
    assert _sql(ci_projection.visible_predicate(nothing)) == "false"


def test_adr_053_criteria_land_on_the_view_columns() -> None:
    by_state = _sql(
        asset_projection.visible_predicate(
            _narrowed("asset", "assets.view", {"state_ids": [STATE]})
        )
    )
    assert f"rpt_assets_asset.state_id IN ('{STATE}'" in by_state
    by_type = _sql(
        asset_projection.visible_predicate(
            _narrowed("asset", "assets.view", {"product_type_ids": [TYPE]})
        )
    )
    assert "FROM rpt_assets_product_type_tree" in by_type
    assert TYPE in by_type
    by_group = _sql(
        asset_projection.visible_predicate(_subject({"assets.view": (Grant("group"),)}))
    )
    assert f"rpt_assets_asset.managed_by_group_id IN ('{MY_GROUP}'" in by_group
    ci_state = _sql(
        ci_projection.visible_predicate(_narrowed("ci", "cmdb.view", {"state_ids": [STATE]}))
    )
    assert f"rpt_cmdb_ci.state_id IN ('{STATE}'" in ci_state
    ci_group = _sql(ci_projection.visible_predicate(_subject({"cmdb.view": (Grant("group"),)})))
    assert "rpt_cmdb_ci.owner_group_id" in ci_group
    assert "rpt_cmdb_ci.managed_by_group_id" in ci_group
    ci_type = _sql(
        ci_projection.visible_predicate(_narrowed("ci", "cmdb.view", {"type_ids": [TYPE]}))
    )
    assert "FROM cmdb_ci_types" in ci_type  # granted to the reporting role by 0200


def test_the_predicates_name_no_outer_table() -> None:
    """Over the view's columns (and uncorrelated subqueries) only: safe inside a correlated one."""
    for subject in _asset_subjects():
        predicate: ColumnElement[bool] = asset_projection.visible_predicate(subject)
        named = set(re.findall(r"\b([a-z_]\w*)\.[a-z_]\w*", _sql(predicate)))
        views = {"rpt_assets_asset", "rpt_assets_product_type_tree"}
        assert {t for t in named if not t.startswith("ra_")} <= views, named


# --- fields --------------------------------------------------------------------------------------


def test_money_is_offered_only_with_view_financials() -> None:
    viewer = _subject({"assets.view": (Grant("all"),)})
    money = _subject({"assets.view": (Grant("all"),), "assets.view_financials": (Grant("all"),)})
    seen = asset_projection.visible_field_names(viewer)
    assert not seen & asset_projection.MONEY
    assert asset_projection.visible_field_names(money) >= asset_projection.MONEY
    assert "tag" in seen
    assert "owner_user_id" in seen
    assert asset_projection.visible_field_names(_subject({})) == frozenset()


def test_internal_columns_are_never_offered() -> None:
    money = _subject({"assets.view": (Grant("all"),), "assets.view_financials": (Grant("all"),)})
    internal = {n for n, f in asset_projection.FIELDS.items() if f.internal}
    assert "managed_by_group_id" in internal
    assert not internal & asset_projection.visible_field_names(money)
    reader = _subject({"cmdb.view": (Grant("all"),)})
    ci_internal = {n for n, f in ci_projection.FIELDS.items() if f.internal}
    assert ci_internal == {"display_id", "asset_id", "updated_at"}
    offered = ci_projection.visible_field_names(reader, frozenset())
    assert not ci_internal & offered
    assert ci_projection.visible_field_names(reader, frozenset({"site_id"})) == offered - {
        "site_id"
    }


def test_the_ci_fields_group_as_the_ci_source_does() -> None:
    from app.modules.cmdb.service.reporting import CI_DIMENSIONS  # noqa: PLC0415 - one test

    for name, field in ci_projection.FIELDS.items():
        if not field.internal:
            assert field.dimension == CI_DIMENSIONS.get(name), name


async def test_a_masked_names_request_is_offered_no_person_field() -> None:
    projection = person_projection.PROJECTION
    shown = await projection.visible_fields(_session(mask_names=False), None)
    masked = await projection.visible_fields(_session(mask_names=True), None)
    assert shown == frozenset({"name"})
    assert masked == frozenset()
    assert _sql(await projection.visible_rows(_session(mask_names=False), None)) == "true"


async def test_the_asset_report_rows_read_the_type_tree_and_the_list_keeps_the_table(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """0234: supportx_report may not read `asset_product_types`; the list still does."""
    from app.modules.assets.service import reporting  # noqa: PLC0415 - one test
    from app.modules.assets.service.assets import staff_rows  # noqa: PLC0415 - as above

    async def nothing(*_: object) -> Any:  # noqa: ANN401 - stands in for two metadata reads
        return {}

    monkeypatch.setattr(reporting, "not_plain", nothing)
    monkeypatch.setattr("app.modules.metadata.filter_fields", nothing)
    viewer = _narrowed("asset", "assets.view", {"product_type_ids": [TYPE]})
    source = await reporting.AssetSource().source(cast("AsyncSession", None), viewer)
    reported = _sql(source.rows)
    assert "FROM rpt_assets_product_type_tree" in reported
    assert "asset_product_types" not in reported
    assert "FROM assets" in reported  # the asset rows themselves are unchanged
    listed = _sql(staff_rows(viewer))
    assert "FROM asset_product_types" in listed
    assert "rpt_" not in listed
