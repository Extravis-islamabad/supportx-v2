"""The showcase's purchasing demo (WP-065, the 8 Jan DIBPL demo; the coordinator, 2026-12-16).

Called by showcase_seed.fill as the showcase admin, through the public API (P2), idempotent like
the rest of the seed: what exists (by name) is left alone, what's missing is added, nothing is
updated or deleted (rule 5h).

- **Two custom roles**, each given to one existing person (`showcase_seed.PURCHASING_PEOPLE`,
  the one place to swap a persona):
  - "Purchasing - buyer" raises orders and sees their purchase prices (D-254), but no asset book
    values or contract costs; it never approves: the money policy refuses the raiser, ADR-060 §5.
  - "Purchasing - finance" reads the orders and their prices (D-164).
- **Two vendors** (Dell Technologies, Microsoft) and **three contracts**: one renewing within 30
  days, so the renewal reminder shows in the demo (REQ-CON-006); one auto-renewing; one with
  Dell, the vendor the demo's purchase orders go to.
"""

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Protocol


class _Api(Protocol):
    """The seed's request helper (showcase_seed.Api), as this module uses it."""

    async def call(  # noqa: PLR0913 - the helper's own signature
        self,
        method: str,
        path: str,
        *,
        json: Any = None,  # noqa: ANN401 - a JSON body
        params: Mapping[str, Any] | None = None,
        idempotency: str | None = None,
        version: int | None = None,
    ) -> Any: ...  # noqa: ANN401 - a JSON answer

    async def all_pages(self, path: str, params: Mapping[str, Any] | None = None) -> list[Any]: ...


BUYER = "Purchasing \u2013 buyer"  # an en dash, as the coordinator named the roles
FINANCE = "Purchasing \u2013 finance"
ROLES: dict[str, tuple[str, tuple[str, ...]]] = {
    BUYER: (
        "Raises purchase orders with their prices; reads the vendors and contracts to pick from.",
        (
            "purchase_orders.view",
            # D-254: purchase costs (line prices and totals), never assets.view_financials or
            # contracts.view_costs, which stay with the asset and contract managers.
            "purchase_orders.view_costs",
            "purchase_orders.create",
            "purchase_orders.edit",
            "purchase_orders.cancel",
            "vendors.view",
            "contracts.view",
        ),
    ),
    FINANCE: (
        "Reads purchase orders with their prices (approvals are named in the order limits).",
        ("purchase_orders.view", "purchase_orders.view_costs"),
    ),
}

VENDORS = ("Dell Technologies", "Microsoft")


@dataclass(frozen=True, slots=True)
class DemoContract:
    """A contract the seed makes once, dated from the day it runs."""

    name: str
    type_api_name: str  # a built-in contract type
    vendor: str
    started_days_ago: int
    ends_in_days: int
    # In the tenant's base currency, as every contract cost is (VMQA-65): USD on the showcase. The
    # bank's own contracts (showcase_bank.CONTRACTS) are PKR, its base set by ensure_settings.
    cost: str
    auto_renew_months: int | None = None
    # D-242: a contract whose reminder must land on a set day (the 8 Jan demo's) names its own
    # term and lead times instead of days from the run; None keeps the relative ones above.
    term: tuple[date, date] | None = None
    reminder_days: tuple[int, ...] | None = None
    # VMQA-83: the serial numbers of the seed's own assets it covers, so the asset's Contracts tab
    # shows its support and warranty. Empty when the seed has nothing real for it to cover.
    covers: tuple[str, ...] = ()


# The showcase's laptops by serial (showcase_assets.ASSETS; this module never imports it).
LAPTOPS = ("5CG3471KQ2", "5CG3471KR7", "5CG3471KT1")

CONTRACTS = (
    # Renews within 30 days: the reminder card and the "Renews in N days" tag show (REQ-CON-006).
    DemoContract(
        "Dell ProSupport for branch laptops",
        "support",
        "Dell Technologies",
        345,
        20,
        "16000.00",
        covers=LAPTOPS,
    ),
    # Auto-renews for 12 months at its end (REQ-CON-008).
    DemoContract(
        "Microsoft 365 E3 subscription",
        "support",
        "Microsoft",
        165,
        200,
        "67000.00",
        auto_renew_months=12,
    ),
    # With Dell, the vendor the demo's purchase orders go to.
    DemoContract(
        "PowerEdge server maintenance", "maintenance", "Dell Technologies", 30, 335, "8000.00"
    ),
    # VMQA-83: a warranty on two of the laptops (three years from purchase), so warranty terms
    # show from the asset, not only the asset's own warranty date.
    DemoContract(
        "Latitude 7440 laptop warranty",
        "warranty",
        "Dell Technologies",
        300,
        795,
        "900.00",
        covers=LAPTOPS[:2],
    ),
)


async def ensure_roles(
    admin: _Api, key: Callable[..., str], people: Mapping[str, uuid.UUID]
) -> list[str]:
    """The two roles once, each assigned to its person (assigning again changes nothing)."""
    have = {r["name"]: r for r in await admin.call("GET", "/api/v1/roles")}
    made: list[str] = []
    for name, (description, rights) in ROLES.items():
        role = have.get(name)
        if role is None:
            role = await admin.call(
                "POST",
                "/api/v1/roles",
                json={
                    "name": name,
                    "description": description,
                    "permissions": [{"permission": p, "scope": "all"} for p in rights],
                },
                idempotency=key("role", name),
            )
            made.append(f"role {name} {role['id']}")
        person = people[name]
        await admin.call("PUT", f"/api/v1/users/{person}/roles/{role['id']}")
    return made


async def ensure_contracts(  # noqa: PLR0913 - the tenant's own lists, defaulting to the showcase's
    admin: _Api,
    key: Callable[..., str],
    owner: uuid.UUID,
    today: date,
    *,
    vendor_names: tuple[str, ...] = VENDORS,
    contracts: tuple[DemoContract, ...] = CONTRACTS,
) -> list[str]:
    """The vendors and the contracts once (by name); the showcase's unless given (D-242)."""
    made: list[str] = []
    vendors = {v["name"]: v["id"] for v in await admin.all_pages("/api/v1/procurement/vendors")}
    for name in vendor_names:
        if name not in vendors:
            vendor = await admin.call(
                "POST", "/api/v1/procurement/vendors", json={"name": name},
                idempotency=key("vendor", name),
            )  # fmt: skip
            vendors[name] = vendor["id"]
            made.append(f"vendor {name} {vendor['id']}")
    types = {
        t["api_name"]: t["id"]
        for t in await admin.call("GET", "/api/v1/procurement/contract-types")
    }
    have = {c["name"] for c in await admin.all_pages("/api/v1/procurement/contracts")}
    for spec in contracts:
        if spec.name in have:
            continue
        body: dict[str, Any] = {
            "name": spec.name,
            "type_id": types[spec.type_api_name],
            "vendor_id": vendors[spec.vendor],
            "owner_id": str(owner),
            "term": "fixed",
            "starts_on": (today - timedelta(days=spec.started_days_ago)).isoformat(),
            "ends_on": (today + timedelta(days=spec.ends_in_days)).isoformat(),
            "cost": spec.cost,
        }
        if spec.term is not None:
            body |= {"starts_on": spec.term[0].isoformat(), "ends_on": spec.term[1].isoformat()}
        if spec.reminder_days is not None:
            body["reminder_days"] = list(spec.reminder_days)
        if spec.auto_renew_months is not None:
            body |= {"auto_renew": True, "renew_months": spec.auto_renew_months}
        contract = await admin.call(
            "POST", "/api/v1/procurement/contracts", json=body,
            idempotency=key("contract", spec.name),
        )  # fmt: skip
        made.append(f"contract {spec.name} {contract['id']}")
        # Active, so the renewal reminder and the record's tags show as in the demo.
        await admin.call(
            "POST",
            f"/api/v1/procurement/contracts/{contract['id']}/activate",
            json={},
            version=contract["version"],
        )
    return made


async def ensure_coverage(
    admin: _Api,
    assets_by_serial: Mapping[str, str],
    contracts: tuple[DemoContract, ...] = CONTRACTS,
) -> list[str]:
    """What each contract covers (VMQA-83), add-only: an asset already covered is left as it is.

    `assets_by_serial`: the seed's OWN assets (serial -> id), so a contract never covers an asset
    someone else made. A serial with no such asset is skipped; nothing is ever removed.
    """
    have = {c["name"]: c for c in await admin.all_pages("/api/v1/procurement/contracts")}
    made: list[str] = []
    for spec in contracts:
        contract = have.get(spec.name)
        wanted = [assets_by_serial[s] for s in spec.covers if s in assets_by_serial]
        if contract is None or not wanted:
            continue
        page = await admin.call(
            "GET",
            f"/api/v1/procurement/contracts/{contract['id']}/items",
            params={"kind": "asset", "limit": 100},
        )
        covered = {str(item["id"]) for item in page["items"]}
        add = [asset for asset in wanted if asset not in covered]
        if not add:
            continue
        current = await admin.call("GET", f"/api/v1/procurement/contracts/{contract['id']}")
        await admin.call(
            "POST",
            f"/api/v1/procurement/contracts/{contract['id']}/items",
            json={"kind": "asset", "add": add},
            version=current["version"],
        )
        made.append(f"coverage {spec.name} +{len(add)} assets")
    return made
