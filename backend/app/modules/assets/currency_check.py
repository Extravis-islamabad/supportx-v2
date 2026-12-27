"""D-253's upgrade check: assets and products priced in another currency than the base.

    python -m app.modules.assets.currency_check

D-253 (Haider 12-26): an asset's purchase currency is the tenant's base currency, so totals never
mix currencies. Saves have refused another one since PR 1 (#1117); rows priced before that keep
theirs until a person fixes them (Haider decides those). This lists them, per tenant: each asset
(tag, name) and each product (name) whose currency is not the tenant's base, with its currency.

It only reads (a SELECT per tenant, in that tenant's own session) and never fixes, moves or
blocks anything: it always exits 0, a database it can't reach included (it says so), so an
upgrade hook running it is never held up. Names only, no amounts (prices are money, D-157).
"""

import asyncio
import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import Database
from app.core.tenancy import TenantContext
from app.modules.assets.infra.models import Asset, AssetProduct
from app.modules.organization import base_currency
from app.shared.tenants import tenant_ids


@dataclass(frozen=True)
class Foreign:
    """One record priced in another currency than its tenant's base."""

    kind: str  # "asset" or "product"
    label: str  # an asset's tag and name, a product's name
    currency: str


@dataclass(frozen=True)
class TenantFindings:
    """A tenant's base currency and its records in another one."""

    tenant_id: uuid.UUID
    base: str
    records: tuple[Foreign, ...]


async def foreign_records(session: AsyncSession) -> TenantFindings:
    """The session's tenant: its base currency and the live assets and products in another."""
    base = await base_currency(session)
    tenant = session.info["supportx.tenant"].tenant_id
    found: list[Foreign] = []
    assets = await session.execute(
        select(Asset.tag, Asset.name, Asset.currency)
        .where(
            Asset.deleted_at.is_(None),
            Asset.currency.is_not(None),
            func.upper(Asset.currency) != base,
        )
        .order_by(Asset.tag)
    )
    for tag, name, currency in assets:
        found.append(Foreign("asset", " ".join(x for x in (tag, name) if x), str(currency)))
    products = await session.execute(
        select(AssetProduct.name, AssetProduct.currency)
        .where(
            AssetProduct.deleted_at.is_(None),
            AssetProduct.currency.is_not(None),
            func.upper(AssetProduct.currency) != base,
        )
        .order_by(AssetProduct.name)
    )
    for name, currency in products:
        found.append(Foreign("product", str(name), str(currency)))
    return TenantFindings(tenant, base, tuple(found))


async def check(database: Database) -> list[TenantFindings]:
    """Every tenant's findings, each read in its own tenant session (RLS keeps them apart)."""
    findings: list[TenantFindings] = []
    for tenant in await tenant_ids(database):
        async with database.tenant_session(TenantContext(tenant)) as session:
            findings.append(await foreign_records(session))
    return findings


def lines(findings: Sequence[TenantFindings]) -> list[str]:
    """The report as printed: one heading per tenant with any, then a line per record."""
    out: list[str] = []
    for tenant in findings:
        if not tenant.records:
            continue
        assets = sum(1 for r in tenant.records if r.kind == "asset")
        products = len(tenant.records) - assets
        out.append(
            f"tenant {tenant.tenant_id} (base {tenant.base}): {assets} asset(s) and"
            f" {products} product(s) in another currency"
        )
        out += [f"  {r.kind} {r.label}: {r.currency}" for r in tenant.records]
    total = sum(len(t.records) for t in findings)
    out.append(
        f"D-253 check: {total} record(s) priced in another currency than their tenant's base"
        " (nothing was changed)."
    )
    return out


async def main() -> int:
    """Print the report; always 0 (it reports, never blocks)."""
    settings = Settings.load(service_name="supportx-currency-check")
    database = Database.from_settings(settings)
    if database is None:
        print("D-253 check: no database configured; nothing was read.")  # noqa: T201 - a CLI
        return 0
    try:
        for line in lines(await check(database)):
            print(line)  # noqa: T201 - a CLI's output
    except Exception as error:  # noqa: BLE001 - a report never fails the upgrade
        print(f"D-253 check: could not read ({type(error).__name__}); nothing was changed.")  # noqa: T201
    finally:
        await database.dispose()
    return 0


if __name__ == "__main__":  # pragma: no cover - the command line
    sys.exit(asyncio.run(main()))
