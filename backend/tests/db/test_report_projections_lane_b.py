"""Lane B's report projections on PostgreSQL (ADR-056; migration 0234).

- Tenants: tenant B's reporting session reads none of tenant A's rows from any view; with no
  `app.tenant_id` (or an empty one) every view reads 0 rows. The views run as their owner, so
  this is their own filter, not RLS.
- Removed rows (trashed assets and CIs, deleted people) are absent.
- Grants: the reporting role reads the views, and still not `users` or `asset_product_types`
  (0234 grants views only; `assets` and `cmdb_cis` keep the per-entity grants their own
  reporting sources had before, 0124 and 0200).
- People: an erased person (the real erasure job) reads as the placeholder, never the old name;
  a deactivated person keeps theirs; a name that is an address reads as empty; the view has no
  contact column.
- Money: a viewer without `assets.view_financials` is not offered the money fields.
- The coordinator's test: viewers narrowed by state and by group (ADR-053). Joined as the
  compiler will (LEFT JOIN with `visible_rows` in ON; a correlated count with it inside), the
  hidden asset or CI reads as NULL columns and is not counted; the visible one shows.
- No drift: for a sample of viewers, the IDs `visible_rows` allows equal the module's own list.

Real PostgreSQL and Valkey on the incident world: every organisation is new (rule 5h); the
roles a test makes are taken away again.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import asyncpg
import pytest
import sqlalchemy as sa
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import TenantContext
from app.modules.assets.infra.models import Asset
from app.modules.assets.service import projection as asset_projection
from app.modules.assets.service.assets import staff_rows
from app.modules.cmdb.infra.models import Ci
from app.modules.cmdb.service import projection as ci_projection
from app.modules.cmdb.service.cis import visible_rows as ci_list_rows
from app.modules.identity_access import Subject, subject_for
from app.modules.identity_access.domain import erasure as erasure_rules
from app.modules.identity_access.service import person_projection
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_assets_api import _add as add_asset
from tests.db.test_assets_api import _product
from tests.db.test_cmdb_api import _states
from tests.db.test_incidents_api import Org, World
from tests.db.test_person_erasure_job import Effects, _approved, _run
from tests.db.test_resource_access import _asset_states, _edition, _holding, _made, _rule

pytestmark = [pytest.mark.db, MODULE_LOOP]
__all__ = ["module_world", "shared_world"]  # the fixtures, re-used

PERSON = "rpt_identity_access_person"
ASSET = "rpt_assets_asset"
TYPE_TREE = "rpt_assets_product_type_tree"
CI = "rpt_cmdb_ci"
VIEWS = (PERSON, ASSET, TYPE_TREE, CI)


@asynccontextmanager
async def _report(
    world: World, org: Org, user: uuid.UUID | None = None
) -> AsyncIterator[AsyncSession]:
    """A reporting session (supportx_report, read-only), as analytics runs a report."""
    context = TenantContext(org.tenant, user or org.admin)
    async with world.app.state.db.reporting_session(context, timeout_seconds=30) as session:
        yield session


async def _subject(world: World, org: Org, user: uuid.UUID) -> Subject:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant, user)) as session:
        return await subject_for(session, org.tenant, user)


async def _ids(world: World, org: Org, view: str) -> set[uuid.UUID]:
    async with _report(world, org) as report:
        rows = await report.execute(sa.text(f"SELECT id FROM {view}"))  # noqa: S608 - a fixed view name
        return {row.id for row in rows}


async def _asset(world: World, org: Org, name: str, **extra: Any) -> uuid.UUID:  # noqa: ANN401 - JSON
    product = await _product(world, org, "laptop", f"{name} product")
    made = await add_asset(world, org, {"name": name, "product_id": product, **extra})
    assert made.status_code == 201, made.text
    return uuid.UUID(made.json()["id"])


async def _ci(world: World, org: Org, name: str) -> uuid.UUID:
    return uuid.UUID((await _made(world, org, name, "server"))["id"])


# --- tenants and removed rows --------------------------------------------------------------------


async def test_tenant_b_reads_none_of_tenant_a_s_rows(world: World) -> None:
    a, b = world.a, world.b
    await _edition(world, a, "enterprise")
    tag = uuid.uuid4().hex[:6]
    asset = await _asset(world, a, f"Projected {tag}")
    ci = await _ci(world, a, f"Projected CI {tag}")
    a_rows = {view: await _ids(world, a, view) for view in VIEWS}
    b_rows = {view: await _ids(world, b, view) for view in VIEWS}
    assert asset in a_rows[ASSET]
    assert ci in a_rows[CI]
    assert {a.admin, a.tech_a, a.requester} <= a_rows[PERSON]
    assert a_rows[TYPE_TREE]
    for view in VIEWS:
        assert not a_rows[view] & b_rows[view], view
    assert asset not in b_rows[ASSET]
    assert ci not in b_rows[CI]
    assert a.admin not in b_rows[PERSON]


async def test_no_tenant_set_reads_nothing(world: World) -> None:
    await _asset(world, world.a, f"Unset {uuid.uuid4().hex[:6]}")
    conn = await asyncpg.connect(world.db.app_url)
    try:
        for setting in (None, ""):
            async with conn.transaction():
                await conn.execute("SET LOCAL ROLE supportx_report")
                if setting is not None:
                    await conn.execute("SELECT set_config('app.tenant_id', $1, true)", setting)
                for view in VIEWS:
                    counted = await conn.fetchval(f"SELECT count(*) FROM {view}")  # noqa: S608 - a fixed view name
                    assert counted == 0, (view, setting)
    finally:
        await conn.close()


async def test_removed_rows_are_absent(world: World) -> None:
    a = world.a
    await _edition(world, a, "enterprise")
    tag = uuid.uuid4().hex[:6]
    kept, trashed = await _asset(world, a, f"Kept {tag}"), await _asset(world, a, f"Trashed {tag}")
    ci_kept, ci_gone = await _ci(world, a, f"Kept CI {tag}"), await _ci(world, a, f"Gone CI {tag}")
    # This test's own fresh rows and person (rule 5h).
    await world.sql(
        "UPDATE assets SET deleted_at = now() WHERE tenant_id = $1 AND id = $2", a.tenant, trashed
    )
    await world.sql(
        "UPDATE cmdb_cis SET deleted_at = now() WHERE tenant_id = $1 AND id = $2", a.tenant, ci_gone
    )
    await world.sql(
        "UPDATE users SET deleted_at = now() WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        a.requester2,
    )
    assets, cis, people = [await _ids(world, a, v) for v in (ASSET, CI, PERSON)]
    assert kept in assets
    assert trashed not in assets
    assert ci_kept in cis
    assert ci_gone not in cis
    assert a.requester in people
    assert a.requester2 not in people


# --- grants --------------------------------------------------------------------------------------


async def test_the_reporting_role_reads_the_views_and_not_the_people_or_type_tables(
    world: World,
) -> None:
    rows = await world.sql(
        "SELECT t, has_table_privilege('supportx_report', t, 'SELECT') AS granted"
        " FROM unnest($1::text[]) AS t",
        [*VIEWS, "users", "asset_product_types", "assets", "cmdb_cis"],
    )
    granted = {row["t"]: row["granted"] for row in rows}
    assert all(granted[view] for view in VIEWS), granted
    assert not granted["users"]
    assert not granted["asset_product_types"]
    # Not new: the asset and CI reporting sources' own grants (0124, 0200). 0234 adds none.
    assert granted["assets"]
    assert granted["cmdb_cis"]
    # The app never writes through a view (a simple view is updatable and runs as its owner);
    # it reads only the type tree, which the asset source's rows may need in its session.
    app = await world.sql(
        "SELECT t, has_table_privilege('supportx_app', t, 'SELECT') AS reads,"
        " has_table_privilege('supportx_app', t, 'INSERT,UPDATE,DELETE') AS writes"
        " FROM unnest($1::text[]) AS t",
        list(VIEWS),
    )
    assert {r["t"] for r in app if r["reads"]} == {TYPE_TREE}
    assert not any(r["writes"] for r in app)
    for view in VIEWS:
        assert not (
            await world.sql(
                "SELECT has_table_privilege('supportx_report', $1, 'INSERT,UPDATE,DELETE') AS w",
                view,
            )
        )[0]["w"], view
    # Every view is a security barrier: no outer condition runs before its own filter.
    barrier = await world.sql(
        "SELECT c.relname AS t, coalesce(c.reloptions, '{}') AS options FROM pg_class c"
        " WHERE c.relname = ANY($1::text[])",
        list(VIEWS),
    )
    assert {r["t"] for r in barrier} == set(VIEWS)
    assert all("security_barrier=true" in r["options"] for r in barrier), barrier
    # And as the role itself, in a report session: the view reads, the people table refuses.
    async with _report(world, world.a) as report:
        await report.execute(sa.text(f"SELECT count(*) FROM {PERSON}"))  # noqa: S608 - a fixed view name
    with pytest.raises(sa.exc.DBAPIError, match="permission denied"):
        async with _report(world, world.a) as report:
            await report.execute(sa.text("SELECT count(*) FROM users"))


# --- people --------------------------------------------------------------------------------------


async def _names(world: World, org: Org) -> dict[uuid.UUID, str]:
    async with _report(world, org) as report:
        rows = await report.execute(sa.text(f"SELECT id, name FROM {PERSON}"))  # noqa: S608 - a fixed view name
        return {row.id: row.name for row in rows}


async def test_people_read_as_the_app_names_them(world: World) -> None:
    a = world.a
    columns = await world.sql(
        "SELECT column_name FROM information_schema.columns WHERE table_name = $1"
        " ORDER BY ordinal_position",
        PERSON,
    )
    assert [c["column_name"] for c in columns] == ["tenant_id", "id", "name"]  # no contact
    old = (await _names(world, a))[a.tech_a]
    assert old
    # A deactivated person keeps their name; a name that is an address reads as empty.
    await world.sql(
        "UPDATE users SET status = 'disabled' WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        a.tech_b,
    )
    await world.sql(
        "UPDATE users SET display_name = 'someone@example.test' WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        a.requester2,
    )
    # The real erasure job (ADR-052), as its own tests drive it.
    erasure = await _approved(world, a, a.tech_a)
    await _run(world, a, erasure, Effects())
    names = await _names(world, a)
    assert names[a.tech_a] == erasure_rules.erased_name(a.tech_a)
    assert old not in names.values()
    assert names[a.tech_b].endswith("Tech B")
    assert names[a.requester2] == ""


# --- money ---------------------------------------------------------------------------------------


async def test_money_is_offered_only_with_view_financials(world: World) -> None:
    a = world.a
    async with _holding(world, a, a.requester, [("assets.view", "all")]):
        await _edition(world, a, "enterprise")  # drops the cached subjects
        async with world.app.state.db.tenant_session(TenantContext(a.tenant, a.requester)) as s:
            viewer = await subject_for(s, a.tenant, a.requester)
            offered = await asset_projection.PROJECTION.visible_fields(s, viewer)
    assert not viewer.holds("assets.view_financials")
    assert "tag" in offered
    assert not offered & asset_projection.MONEY
    async with world.app.state.db.tenant_session(TenantContext(a.tenant, a.admin)) as s:
        admin = await subject_for(s, a.tenant, a.admin)
        assert await asset_projection.PROJECTION.visible_fields(s, admin) >= asset_projection.MONEY


# --- the coordinator's test: joined and counted as the compiler will ---------------------------


async def _joined(
    world: World,
    org: Org,
    viewer: uuid.UUID,
    view: Any,  # noqa: ANN401 - a TableClause
    predicate: ColumnElement[bool],
    keys: list[uuid.UUID],
) -> dict[uuid.UUID, tuple[Any, int]]:
    """Per driving row: the projection's name through a LEFT JOIN, and a correlated count."""
    driver = sa.values(sa.column("ref", sa.Uuid()), name="driver").data([(k,) for k in keys])
    joined = select(driver.c.ref, view.c.name).select_from(
        driver.outerjoin(view, sa.and_(view.c.id == driver.c.ref, predicate))
    )
    counted = select(
        driver.c.ref,
        select(func.count())
        .select_from(view)
        .where(view.c.id == driver.c.ref, predicate)
        .scalar_subquery()
        .label("n"),
    )
    total = select(func.count()).select_from(view).where(view.c.id.in_(keys), predicate)
    async with _report(world, org, viewer) as report:
        names = {row.ref: row.name for row in await report.execute(joined)}
        counts = {row.ref: row.n for row in await report.execute(counted)}
        assert await report.scalar(total) == sum(counts.values())
    return {k: (names[k], counts[k]) for k in keys}


async def test_a_state_narrowed_viewer_gets_null_and_no_count_for_the_hidden_asset(
    world: World,
) -> None:
    a = world.a
    await _edition(world, a, "enterprise")
    states = await _asset_states(world, a)
    tag = uuid.uuid4().hex[:6]
    shown, hidden = await _asset(world, a, f"Stocked {tag}"), await _asset(world, a, f"Used {tag}")
    await world.sql(
        "UPDATE assets SET state_id = $3 WHERE tenant_id = $1 AND id = $2",
        a.tenant, hidden, uuid.UUID(states["in_use"]),
    )  # fmt: skip
    async with _holding(world, a, a.requester, [("assets.view", "all")]) as narrowed:
        made = await _rule(world, a, narrowed, "asset", {"state_ids": [states["in_stock"]]})
        assert made.status_code == 201, made.text
        await _edition(world, a, "enterprise")
        viewer = await _subject(world, a, a.requester)
        predicate = asset_projection.visible_predicate(viewer)
        seen = await _joined(
            world, a, a.requester, asset_projection.VIEW_TABLE, predicate, [shown, hidden]
        )
    assert seen[shown] == (f"Stocked {tag}", 1)
    assert seen[hidden] == (None, 0)


async def test_a_group_narrowed_viewer_gets_null_and_no_count_for_the_hidden_asset(
    world: World,
) -> None:
    a = world.a
    await _edition(world, a, "enterprise")
    tag = uuid.uuid4().hex[:6]
    shown = await _asset(world, a, f"GA asset {tag}", managed_by_group_id=str(a.ga))
    hidden = await _asset(world, a, f"GB asset {tag}", managed_by_group_id=str(a.gb))
    async with _holding(world, a, a.requester, [("assets.view", "all")]) as narrowed:
        made = await _rule(world, a, narrowed, "asset", {"managed_by_group_ids": [str(a.ga)]})
        assert made.status_code == 201, made.text
        await _edition(world, a, "enterprise")
        viewer = await _subject(world, a, a.requester)
        predicate = asset_projection.visible_predicate(viewer)
        seen = await _joined(
            world, a, a.requester, asset_projection.VIEW_TABLE, predicate, [shown, hidden]
        )
    assert seen[shown] == (f"GA asset {tag}", 1)
    assert seen[hidden] == (None, 0)


async def test_a_type_narrowed_viewer_reads_the_type_tree_view_as_the_reporting_role(
    world: World,
) -> None:
    """A type rule's subtree runs under supportx_report, which may not read the type table."""
    a = world.a
    await _edition(world, a, "enterprise")
    tag = uuid.uuid4().hex[:6]
    laptop = await _asset(world, a, f"Laptop {tag}")
    laptop_type = (
        await world.sql(
            "SELECT product_type_id FROM assets WHERE tenant_id = $1 AND id = $2", a.tenant, laptop
        )
    )[0]["product_type_id"]
    async with _holding(world, a, a.requester, [("assets.view", "all")]) as narrowed:
        made = await _rule(world, a, narrowed, "asset", {"product_type_ids": [str(laptop_type)]})
        assert made.status_code == 201, made.text
        await _edition(world, a, "enterprise")
        viewer = await _subject(world, a, a.requester)
        predicate = asset_projection.visible_predicate(viewer)
        seen = await _joined(
            world, a, a.requester, asset_projection.VIEW_TABLE, predicate, [laptop]
        )
    assert seen[laptop] == (f"Laptop {tag}", 1)


async def test_state_and_group_narrowed_viewers_get_null_and_no_count_for_hidden_cis(
    world: World,
) -> None:
    a = world.a
    await _edition(world, a, "enterprise")
    states = await _states(world, a)
    live, other = (s["id"] for s in list(states.values())[:2])
    tag = uuid.uuid4().hex[:6]
    shown, hidden = await _ci(world, a, f"Shown CI {tag}"), await _ci(world, a, f"Hidden CI {tag}")
    for ci, state, group in ((shown, live, a.ga), (hidden, other, a.gb)):
        await world.sql(
            "UPDATE cmdb_cis SET state_id = $3, owner_group_id = $4"
            " WHERE tenant_id = $1 AND id = $2",
            a.tenant, ci, uuid.UUID(state), group,
        )  # fmt: skip
    for criteria in ({"state_ids": [live]}, {"owner_group_ids": [str(a.ga)]}):
        async with _holding(world, a, a.requester, [("cmdb.view", "all")]) as narrowed:
            made = await _rule(world, a, narrowed, "ci", criteria)
            assert made.status_code == 201, made.text
            await _edition(world, a, "enterprise")
            viewer = await _subject(world, a, a.requester)
            predicate = ci_projection.visible_predicate(viewer)
            seen = await _joined(
                world, a, a.requester, ci_projection.VIEW_TABLE, predicate, [shown, hidden]
            )
        assert seen[shown] == (f"Shown CI {tag}", 1), criteria
        assert seen[hidden] == (None, 0), criteria
        await _edition(world, a, "enterprise")  # the role is gone: drop the cached subject


# --- no drift: visible_rows allows exactly what the list lists ---------------------------------


async def _listed(world: World, org: Org, user: uuid.UUID, entity: str) -> set[uuid.UUID]:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant, user)) as session:
        subject = await subject_for(session, org.tenant, user)
        rows = (
            staff_rows(subject).with_only_columns(Asset.id)
            if entity == "asset"
            else ci_list_rows(subject).with_only_columns(Ci.id)
        )
        return set(await session.scalars(rows))


async def _projected(world: World, org: Org, user: uuid.UUID, entity: str) -> set[uuid.UUID]:
    projection = asset_projection if entity == "asset" else ci_projection
    subject = await _subject(world, org, user)
    view = projection.VIEW_TABLE
    async with _report(world, org, user) as report:
        found = await report.scalars(select(view.c.id).where(projection.visible_predicate(subject)))
        return set(found)


async def test_visible_rows_allows_exactly_what_each_list_lists(world: World) -> None:
    a = world.a
    await _edition(world, a, "enterprise")
    asset_states = await _asset_states(world, a)
    ci_states = await _states(world, a)
    tag = uuid.uuid4().hex[:6]
    for n, group in enumerate((a.ga, a.gb, None)):
        extra = {"managed_by_group_id": str(group)} if group else {}
        await _asset(world, a, f"Drift {tag} {n}", **extra)
        await _ci(world, a, f"Drift CI {tag} {n}")
    narrowings: list[tuple[str, list[tuple[str, str]], dict[str, Any]]] = [
        ("asset", [("assets.view", "all")], {"state_ids": [asset_states["in_stock"]]}),
        ("asset", [("assets.view", "all")], {"managed_by_group_ids": [str(a.ga)]}),
        ("asset", [("assets.view", "group")], {}),
        ("ci", [("cmdb.view", "all")], {"state_ids": [next(iter(ci_states.values()))["id"]]}),
        ("ci", [("cmdb.view", "all")], {"owner_group_ids": [str(a.ga)]}),
        ("ci", [("cmdb.view", "site")], {}),
    ]
    for entity in ("asset", "ci"):  # the admin (full access) and a technician (their own role)
        for user in (a.admin, a.tech_a):
            assert await _projected(world, a, user, entity) == await _listed(
                world, a, user, entity
            ), (entity, user)
    for entity, grants, criteria in narrowings:
        async with _holding(world, a, a.requester, grants) as narrowed:
            if criteria:
                made = await _rule(world, a, narrowed, entity, criteria)
                assert made.status_code == 201, made.text
            await _edition(world, a, "enterprise")
            listed = await _listed(world, a, a.requester, entity)
            assert await _projected(world, a, a.requester, entity) == listed, (entity, criteria)
        await _edition(world, a, "enterprise")


async def test_the_person_projection_is_registered_with_every_live_person(world: World) -> None:
    a = world.a
    assert {a.admin, a.lead, a.tech_a, a.requester} <= await _ids(world, a, PERSON)
    async with world.app.state.db.tenant_session(TenantContext(a.tenant, a.admin)) as session:
        admin = await subject_for(session, a.tenant, a.admin)
        assert await person_projection.PROJECTION.visible_fields(session, admin) == {"name"}
