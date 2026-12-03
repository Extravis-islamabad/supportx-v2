"""Migration 0223: dashboard shares (REQ-DSH-027), expand only.

Today's sharing is copied in, once per tenant with app.tenant_id set: a shared dashboard gets an
everyone/view share, a group's dashboard a group/view share, a private one none. The downgrade
refuses (rule 5h) while a share exists that the old columns cannot express, and otherwise goes
back cleanly (the old columns were kept in step).
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db


async def _seed(admin_url: str) -> dict[str, uuid.UUID]:
    conn = await asyncpg.connect(admin_url)
    try:
        tenant, owner, group = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Shares', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        await conn.execute(
            "INSERT INTO users (id, tenant_id, email, display_name, first_name, user_type)"
            " VALUES ($1, $2, $3, 'Owner', 'Owner', 'technician')",
            owner,
            tenant,
            f"o-{owner.hex[:8]}@example.test",
        )
        ids = {name: uuid.uuid4() for name in ("everyone", "for_group", "private")}
        for name, shared, group_id in (
            ("everyone", True, None),
            ("for_group", False, group),
            ("private", False, None),
        ):
            await conn.execute(
                "INSERT INTO dashboards (id, tenant_id, name, owner_id, shared, group_id, body)"
                " VALUES ($1, $2, $3, $4, $5, $6, '{}'::jsonb)",
                ids[name],
                tenant,
                name,
                owner,
                shared,
                group_id,
            )
        return {**ids, "tenant": tenant, "group": group, "owner": owner}
    finally:
        await conn.close()


async def _shares(
    admin_url: str, tenant: uuid.UUID
) -> dict[uuid.UUID, list[tuple[str, object, str]]]:
    conn = await asyncpg.connect(admin_url)
    try:
        rows = await conn.fetch(
            # The admin connection bypasses RLS: say the tenant (superuser-bypasses-rls).
            "SELECT dashboard_id, principal_kind, principal_id, access FROM dashboard_shares"
            " WHERE tenant_id = $1 AND deleted_at IS NULL",
            tenant,
        )
        out: dict[uuid.UUID, list[tuple[str, object, str]]] = {}
        for row in rows:
            out.setdefault(row["dashboard_id"], []).append(
                (row["principal_kind"], row["principal_id"], row["access"])
            )
        return out
    finally:
        await conn.close()


async def _add_role_share(admin_url: str, seeded: dict[str, uuid.UUID]) -> uuid.UUID:
    conn = await asyncpg.connect(admin_url)
    try:
        share = uuid.uuid4()
        await conn.execute(
            "INSERT INTO dashboard_shares (id, tenant_id, dashboard_id, principal_kind,"
            " principal_id, access) VALUES ($1, $2, $3, 'role', $4, 'edit')",
            share,
            seeded["tenant"],
            seeded["private"],
            uuid.uuid4(),
        )
        return share
    finally:
        await conn.close()


async def _drop_share(admin_url: str, share: uuid.UUID) -> None:
    conn = await asyncpg.connect(admin_url)
    try:
        await conn.execute("DELETE FROM dashboard_shares WHERE id = $1", share)
    finally:
        await conn.close()


def test_today_s_sharing_is_copied_and_an_inexpressible_share_stops_the_downgrade(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to="0222")
    try:
        seeded = asyncio.run(_seed(database.admin_url))
        db_testing.migrate(database.migrator_url, "0223")
        shares = asyncio.run(_shares(database.admin_url, seeded["tenant"]))
        assert shares == {
            seeded["everyone"]: [("everyone", None, "view")],
            seeded["for_group"]: [("group", seeded["group"], "view")],
        }  # the private dashboard has none
        share = asyncio.run(_add_role_share(database.admin_url, seeded))
        with pytest.raises(Exception, match="cannot express"):
            db_testing.downgrade(database.migrator_url, "0222")
        asyncio.run(_drop_share(database.admin_url, share))
        db_testing.downgrade(database.migrator_url, "0222")  # the old columns say the same
    finally:
        db_testing.destroy(db_config, database)
