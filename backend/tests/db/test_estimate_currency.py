"""R5-UX-43: an estimate keeps the currency it was taken in (migration 0268). Real Postgres.

New requests snapshot the tenant's base currency with the estimate. Older rows get it from the
settings history only where it is provable (the coordinator's ruling, 12-15), else stay null:
the first change recorded after the request gives the value it replaced; with none, today's value
holds only while the history covers every settings version since; another tenant is untouched.
"""

import importlib.util
import uuid
from datetime import UTC, datetime
from pathlib import Path

import asyncpg
import pytest

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import Org, World
from tests.db.test_item_price_api import priced, raised

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixture, re-used


def _proven_sql() -> str:
    """0268's own data step (one tenant's statement), so the test runs what the migration runs."""
    path = Path(__file__).parents[2] / "migrations" / "versions" / "0268_estimate_currency.py"
    spec = importlib.util.spec_from_file_location("migration_0268", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    proven = module.PROVEN
    assert isinstance(proven, str)
    return proven


PROVEN = _proven_sql()

T0 = datetime(2026, 1, 10, tzinfo=UTC)  # a request before any change
T1 = datetime(2026, 2, 1, tzinfo=UTC)  # USD -> EUR (settings v2)
T2 = datetime(2026, 3, 1, tzinfo=UTC)  # a request between the changes
T3 = datetime(2026, 4, 1, tzinfo=UTC)  # EUR -> PKR (settings v3)
T4 = datetime(2026, 5, 1, tzinfo=UTC)  # a request after both


async def _request_at(world: World, org: Org, item: dict[str, object], at: datetime) -> uuid.UUID:
    made = await raised(world, org, item, "air")
    record = uuid.UUID(str(made["id"]))
    await world.sql(
        "UPDATE work_items SET created_at = $1, estimate_currency = NULL WHERE id = $2", at, record
    )
    return record


async def _history(world: World, org: Org, version: int, at: datetime, old: str, new: str) -> None:
    await world.sql(
        "INSERT INTO field_changes (id, tenant_id, record_type, record_id, record_version,"
        " change_id, kind, field, old_value, new_value, actor_type, source, occurred_at)"
        " VALUES (gen_random_uuid(), $1, 'tenant_settings', $1, $2, gen_random_uuid(),"
        " 'updated', 'base_currency', to_jsonb($3::text), to_jsonb($4::text), 'user', 'ui', $5)",
        org.tenant,
        version,
        old,
        new,
        at,
    )


async def _settings(world: World, org: Org, currency: str, version: int, at: datetime) -> None:
    await world.sql(
        "INSERT INTO tenant_settings (tenant_id) VALUES ($1) ON CONFLICT DO NOTHING", org.tenant
    )
    await world.sql(
        "UPDATE tenant_settings SET base_currency = $2, version = $3, updated_at = $4"
        " WHERE tenant_id = $1",
        org.tenant,
        currency,
        version,
        at,
    )


async def _backfill(world: World, org: Org) -> None:
    """The migration's own data step, for one tenant (as its loop runs it)."""
    await world.sql(
        f"DO $$ BEGIN PERFORM set_config('app.tenant_id', '{org.tenant}', true); {PROVEN}; END $$;"
    )


async def _currency(world: World, record: uuid.UUID) -> str | None:
    (row,) = await world.sql("SELECT estimate_currency FROM work_items WHERE id = $1", record)
    value: str | None = row["estimate_currency"]
    return value


async def test_a_new_estimate_snapshots_the_base_currency(world: World) -> None:
    a = world.a
    made = await raised(world, a, await priced(world, a), "air")
    (row,) = await world.sql(
        "SELECT estimate_currency, s.base_currency FROM work_items w"
        " LEFT JOIN tenant_settings s ON s.tenant_id = w.tenant_id WHERE w.id = $1",
        uuid.UUID(str(made["id"])),
    )
    assert row["estimate_currency"] == (row["base_currency"] or "USD")


async def test_the_backfill_takes_only_what_the_history_proves(world: World) -> None:
    a, b = world.a, world.b
    item, item_b = await priced(world, a), await priced(world, b)
    before = await _request_at(world, a, item, T0)
    between = await _request_at(world, a, item, T2)
    after = await _request_at(world, a, item, T4)
    other = await _request_at(world, b, item_b, T2)
    await world.sql(
        "DELETE FROM field_changes WHERE tenant_id = $1 AND record_type = 'tenant_settings'",
        a.tenant,
    )
    await _history(world, a, 2, T1, "USD", "EUR")
    await _history(world, a, 3, T3, "EUR", "PKR")
    # Versions 4 and 5 left no history row (say, an edit by SQL): today's value is not provable.
    await _settings(world, a, "PKR", 5, datetime.now(UTC))
    await _backfill(world, a)
    # A change before AND after the request: the one AFTER gives the value then (the
    # coordinator's case 3); the first change after the earliest request gives USD.
    assert await _currency(world, between) == "EUR"
    assert await _currency(world, before) == "USD"
    assert await _currency(world, after) is None  # no change after it, but a gap: unprovable
    # With the history whole (no versions after v3, nothing updated since), today's value held.
    await _settings(world, a, "PKR", 3, T3)
    await _backfill(world, a)
    assert await _currency(world, after) == "PKR"
    assert await _currency(world, other) is None  # tenant B: not this tenant's step


async def test_a_bad_history_value_never_breaks_the_step_and_the_check_holds(world: World) -> None:
    a = world.a
    item = await priced(world, a)
    record = await _request_at(world, a, item, T2)
    await world.sql(
        "DELETE FROM field_changes WHERE tenant_id = $1 AND record_type = 'tenant_settings'",
        a.tenant,
    )
    await _history(world, a, 2, T3, "us dollars", "PKR")
    await _settings(world, a, "PKR", 2, T3)
    await _backfill(world, a)  # no error: the bad value is skipped, then nothing is provable
    assert await _currency(world, record) is None
    with pytest.raises(asyncpg.CheckViolationError, match="estimate_currency_code"):
        await world.sql("UPDATE work_items SET estimate_currency = 'pkr' WHERE id = $1", record)


async def test_a_tenant_that_never_saved_its_settings_was_always_in_usd(world: World) -> None:
    """No settings row: the app reads USD for it, and a row is only ever created with that
    default (later changes write history), so USD is proven (the coordinator, 12-15)."""
    b = world.b
    record = await _request_at(world, b, await priced(world, b), T2)
    await world.sql("DELETE FROM tenant_settings WHERE tenant_id = $1", b.tenant)
    await _backfill(world, b)
    assert await _currency(world, record) == "USD"
