"""Northwind Islamic Bank: the 8 Jan demo's tenant, its purchasing and assets data (D-242).

An INVENTED bank (Haider 12-21): no real bank's name, logo or colours, invented branches and
invented staff. Its people carry their job on their profile (buyer, approver, storekeeper...),
never "Buyer" as a name. The demo script (qa-coordinator/demo-2027-01-08-script.md) needs, at
least, a purchase order to Dell for laptops and Office licences, its approval, its receipt into
assets and licence seats, and a Dell support contract with renewal reminders.

Called by showcase_seed.fill for the `bank` profile, as the bank's admin, through the public API
(P2), idempotent like the rest of the seed: what exists (by name or code) is left alone, what's
missing is added, nothing is updated or deleted (rule 5h).

Never made here, on purpose: a purchase order or a receipt. The demo's first order must take
PO-2027-0001 and its first receipt RCV-1 (Haider 12-21), so the seed leaves both numbering
sequences untouched.
"""

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from tooling import showcase_procurement as procurement
from tooling.showcase_procurement import DemoContract

DOMAIN = "northwind-bank.test"
HEAD_OFFICE = "Head office, Karachi"
STORE = "Central IT store, Karachi"
SITES = (
    (HEAD_OFFICE, "Asia/Karachi"),
    (STORE, "Asia/Karachi"),
    ("Gulberg branch, Lahore", "Asia/Karachi"),
    ("Blue Area branch, Islamabad", "Asia/Karachi"),
)
GROUPS = (("IT service desk", (HEAD_OFFICE, STORE)),)


@dataclass(frozen=True, slots=True)
class BankRole:
    """A custom role the demo's people hold (its rights, all scope)."""

    name: str
    description: str
    rights: tuple[str, ...]


STOREKEEPER = BankRole(
    "Storekeeper",
    # Lane B 12-21: view + receive, and in no approval-limit band, so never an approver.
    "Receives delivered orders into assets and licences; never approves them.",
    (
        "purchase_orders.view",
        "purchase_orders.receive",
        # Haider 12-27: no technician role, so what receiving shows comes from here: the sites
        # to receive at, and the assets and licences a receipt makes.
        "sites.view",
        "assets.view",
        "software.view",
    ),
)
ASSET_MANAGER = BankRole(
    "Asset manager",
    "Looks after the bank's hardware and software licences and the orders behind them.",
    (
        "assets.view",
        "assets.manage",
        "software.view",
        "software.manage",
        "purchase_orders.view",
        "vendors.view",
        "contracts.view",
    ),
)
CONTRACT_MANAGER = BankRole(
    "Contract manager",
    "Keeps the vendor contracts, their costs and their renewals.",
    (
        "contracts.view",
        "contracts.create",
        "contracts.edit",
        "contracts.view_costs",
        "vendors.view",
        # Haider 12-27: no technician role; covering the received laptops (demo step 7a) needs
        # the assets in view.
        "assets.view",
    ),
)
PURCHASE_APPROVER = BankRole(
    "Purchase approver",
    # Lane B 12-22: deciding needs no right (the approver's own inbox row and summary), but the
    # inbox card opens the order, which needs view, and view_costs shows its line prices.
    "Approves purchase orders in the approval limits and opens them with their prices.",
    ("purchase_orders.view", "purchase_orders.view_costs"),
)
BANK_ROLES = (STOREKEEPER, ASSET_MANAGER, CONTRACT_MANAGER, PURCHASE_APPROVER)
# Haider 12-27: the bank's buyer has no technician role either; picking a product, a software
# title and the delivery site on an order needs these beside the shared buyer role's own.
BUYER_EXTRA = ("assets.view", "software.view", "sites.view")
# Haider 12-27: the bank's business people work in purchasing, stores, contracts and finance
# only; the technician role (incidents, requests, problems, changes, releases, the CMDB) is off.
NO_TECHNICIAN_KEY = "technician"

# (code, English, Arabic, Urdu): where an order's cost is charged (D-231).
COST_CENTRES = (
    ("IT-INF", "IT infrastructure", "البنية التحتية لتقنية المعلومات", "آئی ٹی انفراسٹرکچر"),
    ("RB-BR", "Retail banking branches", "فروع الخدمات المصرفية للأفراد", "ریٹیل بینکنگ برانچیں"),
    ("OPS-HO", "Head office operations", "عمليات المكتب الرئيسي", "ہیڈ آفس آپریشنز"),
)


@dataclass(frozen=True, slots=True)
class LaptopProduct:
    """An asset product the demo's order buys (a default product type, by api_name)."""

    name: str
    type_api_name: str
    manufacturer: str
    part_number: str
    price: str  # PKR
    life_years: int  # the received laptops' default useful life (VMQA-81)


@dataclass(frozen=True, slots=True)
class SoftwareProduct:
    """A software title the demo's order buys licences of."""

    name: str
    version_label: str
    cost: str  # PKR, per seat
    manufacturer: str  # its maker on the Manufacturers tab (bid items 2 and 45, VMQA-72)


LAPTOP = LaptopProduct(
    "Dell Latitude 7450 business laptop", "laptop", "Dell", "LAT7450-14", "385000.00", 4
)
OFFICE = SoftwareProduct(
    "Microsoft Office Professional Plus", "2024", "62000.00", manufacturer="Microsoft"
)

# The demo's contract (step 7): Dell support with ONE renewal reminder that the hourly contract
# sweep (procurement.service.contracts.expiry_sweep) sends on 3 Jan 2027, 30 days before its
# 2 Feb end: inside the rehearsal (3-5 Jan), before the 6 Jan freeze, and the contract manager's
# only notification on the day (the coordinator, 12-21). Fixed dates, not days from the run, so
# the reminder lands on that day whenever the seed runs; one lead time, so the seed day sends
# none (the default 90/60/30/7 would send one at once). Plus a Microsoft agreement far from
# renewal, so the list isn't a single row and it sends nothing before the demo.
DELL_TERM = (date(2026, 2, 3), date(2027, 2, 2))
DELL_REMINDER_DAYS = (30,)
CONTRACTS = (
    DemoContract(
        "Dell ProSupport Plus for branch laptops",
        "support",
        "Dell Technologies",
        0,
        0,
        "3850000.00",
        term=DELL_TERM,
        reminder_days=DELL_REMINDER_DAYS,
    ),
    DemoContract(
        "Microsoft enterprise agreement",
        "support",
        "Microsoft",
        200,
        165,
        "21600000.00",
        auto_renew_months=12,
    ),
)


async def ensure_settings(admin: Any) -> bool:  # noqa: ANN401 - the seed's Api helper
    """PKR and Karachi time, once: a tenant that set its own currency is left as it is."""
    current = await admin.call("GET", "/api/v1/organization/settings")
    wanted = {"base_currency": "PKR", "time_zone": "Asia/Karachi", "country": "PK"}
    changes = {k: v for k, v in wanted.items() if current.get(k) != v}
    if not changes or current.get("base_currency") not in (None, "USD", "PKR"):
        return False
    await admin.call(
        "PATCH", "/api/v1/organization/settings", json=changes, version=current["version"]
    )
    return True


async def ensure_roles(
    admin: Any,  # noqa: ANN401 - the seed's Api helper
    key: Callable[..., str],
    holders: Mapping[str, uuid.UUID],
) -> list[str]:
    """The buyer's and finance's roles (as the showcase's) and the bank's three, each given."""
    made = await procurement.ensure_roles(
        admin, key, {n: holders[n] for n in procurement.ROLES if n in holders}
    )
    have = {r["name"]: r for r in await admin.call("GET", "/api/v1/roles")}
    buyer = have.get(procurement.BUYER)
    if buyer is not None:
        made += await _top_up(
            admin, buyer, (*procurement.ROLES[procurement.BUYER][1], *BUYER_EXTRA)
        )
    for role in BANK_ROLES:
        row = have.get(role.name)
        if row is not None:
            made += await _top_up(admin, row, role.rights)
        if row is None:
            row = await admin.call(
                "POST",
                "/api/v1/roles",
                json={
                    "name": role.name,
                    "description": role.description,
                    "permissions": [{"permission": p, "scope": "all"} for p in role.rights],
                },
                idempotency=key("role", role.name),
            )
            made.append(f"role {role.name} {row['id']}")
        await admin.call("PUT", f"/api/v1/users/{holders[role.name]}/roles/{row['id']}")
    return made


async def _top_up(
    admin: Any,  # noqa: ANN401 - the seed's Api helper
    role: Mapping[str, Any],
    rights: tuple[str, ...],
) -> list[str]:
    """Add the rights a seed role lacks (Haider 12-27), never removing or narrowing one."""
    detail = await admin.call("GET", f"/api/v1/roles/{role['id']}")
    held = {g["permission"] for g in detail["permissions"]}
    missing = [r for r in dict.fromkeys(rights) if r not in held]
    if not missing:
        return []
    await admin.call(
        "PATCH",
        f"/api/v1/roles/{role['id']}",
        json={
            "permissions": [
                *detail["permissions"],
                *({"permission": r, "scope": "all"} for r in missing),
            ]
        },
        version=detail["version"],
    )
    return [f"role {role['name']} gained {', '.join(missing)}"]


async def drop_technician(
    admin: Any,  # noqa: ANN401 - the seed's Api helper
    people: Mapping[str, uuid.UUID],
) -> list[str]:
    """Haider 12-27: the technician role taken from the seed's own business personas.

    `people`: those personas by e-mail (buyer, storekeeper, contract manager, finance) and only
    them. A stack seeded before this gave them the technician role at their first sign-in; it
    is removed (audited by the API as user.role_removed) and named in the run report. Someone
    who never held it is left alone, so a second run removes nothing.
    """
    roles = {r["key"]: r["id"] for r in await admin.call("GET", "/api/v1/roles")}
    technician = roles.get(NO_TECHNICIAN_KEY)
    if technician is None:
        return []
    removed: list[str] = []
    for email, user in people.items():
        access = await admin.call("GET", f"/api/v1/users/{user}/access")
        if technician not in access["role_ids"]:
            continue
        await admin.call("DELETE", f"/api/v1/users/{user}/roles/{technician}")
        removed.append(f"technician role removed from {email}")
    return removed


async def ensure_cost_centres(
    admin: Any,  # noqa: ANN401 - the seed's Api helper
    key: Callable[..., str],
    owner: uuid.UUID,
) -> list[str]:
    """The three cost centres once (by code), owned by finance."""
    # A plain list, not paged: a tenant has a handful.
    have = {c["code"] for c in await admin.call("GET", "/api/v1/organization/cost-centres")}
    made: list[str] = []
    for code, en, ar, ur in COST_CENTRES:
        if code in have:
            continue
        row = await admin.call(
            "POST",
            "/api/v1/organization/cost-centres",
            json={"code": code, "names": {"en": en, "ar": ar, "ur": ur}, "owner_id": str(owner)},
            idempotency=key("cost_centre", code),
        )
        made.append(f"cost centre {code} {row['id']}")
    return made


async def ensure_products(
    admin: Any,  # noqa: ANN401 - the seed's Api helper
    key: Callable[..., str],
) -> list[str]:
    """The laptop (an asset product) and Office (a software title) the demo's order buys."""
    made: list[str] = []
    products = {p["name"] for p in await admin.all_pages("/api/v1/assets/products")}
    if LAPTOP.name not in products:
        types = {
            t["api_name"]: t["id"] for t in await admin.call("GET", "/api/v1/assets/product-types")
        }
        row = await admin.call(
            "POST",
            "/api/v1/assets/products",
            json={
                "product_type_id": types[LAPTOP.type_api_name],
                "name": LAPTOP.name,
                "manufacturer": LAPTOP.manufacturer,
                "part_number": LAPTOP.part_number,
                "price": LAPTOP.price,
                "currency": "PKR",
                "useful_life_years": LAPTOP.life_years,
            },
            idempotency=key("asset", "product", LAPTOP.name),
        )
        made.append(f"product {LAPTOP.name} {row['id']}")
    else:
        # A laptop product from a run before lives were seeded (VMQA-81): only its empty life.
        made += await _laptop_life(admin)
    maker, maker_made = await _ensure_manufacturer(admin, key, OFFICE.manufacturer)
    made += maker_made
    titles = {t["name"]: t for t in await admin.all_pages("/api/v1/software/titles")}
    title = titles.get(OFFICE.name)
    if title is None:
        row = await admin.call(
            "POST",
            "/api/v1/software/titles",
            json={
                "name": OFFICE.name,
                "version_label": OFFICE.version_label,
                "cost": OFFICE.cost,
                "manufacturer_id": maker,
            },
            idempotency=key("software", "title", OFFICE.name),
        )
        made.append(f"software title {OFFICE.name} {row['id']}")
    elif title["manufacturer_id"] is None:
        # The seed's own title from a run before makers were seeded (VMQA-72): only the empty
        # maker is filled in, with its version; a title that names any maker is left alone.
        await admin.call(
            "PATCH",
            f"/api/v1/software/titles/{title['id']}",
            json={"manufacturer_id": maker},
            version=title["version"],
        )
        made.append(f"software title {OFFICE.name} {title['id']} given its maker")
    return made


async def _laptop_life(admin: Any) -> list[str]:  # noqa: ANN401 - the seed's Api helper
    """The laptop product's useful life when it has none; one with any life is left alone."""
    for row in await admin.all_pages("/api/v1/assets/products"):
        if row["name"] != LAPTOP.name or row.get("useful_life_years") is not None:
            continue
        if row.get("price") is None:  # money hidden from this reader: never overwrite blind
            return []
        await admin.call(
            "PATCH",
            f"/api/v1/assets/products/{row['id']}",
            json={"useful_life_years": LAPTOP.life_years},
            version=row["version"],
        )
        return [f"product {LAPTOP.name} {row['id']} given a {LAPTOP.life_years}-year life"]
    return []


async def _ensure_manufacturer(
    admin: Any,  # noqa: ANN401 - the seed's Api helper
    key: Callable[..., str],
    name: str,
) -> tuple[str, list[str]]:
    """The software maker's ID, added once; one already there by name (any case) is reused."""
    have = await admin.call("GET", "/api/v1/software/manufacturers")
    for row in have:
        if row["name"].casefold() == name.casefold():
            return str(row["id"]), []
    row = await admin.call(
        "POST",
        "/api/v1/software/manufacturers",
        json={"name": name},
        idempotency=key("software", "manufacturer", name),
    )
    return str(row["id"]), [f"software manufacturer {name} {row['id']}"]


@dataclass(frozen=True, slots=True)
class LimitBand:
    """A PKR approval band, and who approves each of its stages.

    [min_total, max_total) of an order's total WITH tax; each stage's approver by job
    ("approver": the Head of IT, "finance": the finance controller).
    """

    min_total: str
    max_total: str | None  # None: and above
    stages: tuple[str, ...]


# Demo step 2, amount-routed approval (WP-065 B2; the coordinator and lane B, 12-22): a small
# order needs the Head of IT; from PKR 500,000 it needs the Head of IT, then finance. The demo's
# order (laptops at 385,000 each, plus Office seats) lands in the second band. Named people, never
# a role, so no other holder of a role becomes an approver; the buyer and the storekeeper are in
# no band (separation of duties).
APPROVAL_BANDS = (
    LimitBand("0.00", "500000.00", ("approver",)),
    LimitBand("500000.00", None, ("approver", "finance")),
)


async def ensure_approval_limits(
    admin: Any,  # noqa: ANN401 - the seed's Api helper
    key: Callable[..., str],
    people: Mapping[str, uuid.UUID],
) -> list[str]:
    """The PKR bands, once each.

    A band already there with the same bounds is left alone, so a run that stopped half-way adds
    the rest (lane B: without the top band the demo's order would fit no band and be refused). A
    tenant with a PKR band of OTHER bounds keeps its own and gets none of these: an added band
    could overlap one there, and the seed never changes or removes anything (rule 5h).
    """
    have = await admin.call("GET", "/api/v1/procurement/approval-limits")
    there = {
        _bounds(band["min_total"], band["max_total"])
        for band in have["items"]
        if band["currency"] == "PKR"
    }
    ours = {_bounds(band.min_total, band.max_total) for band in APPROVAL_BANDS}
    if not there <= ours:
        return []
    made: list[str] = []
    for band in APPROVAL_BANDS:
        if _bounds(band.min_total, band.max_total) in there:
            continue
        row = await admin.call(
            "POST",
            "/api/v1/procurement/approval-limits",
            json={
                "currency": "PKR",
                "min_total": band.min_total,
                "max_total": band.max_total,
                "stages": [
                    {"approvers": [{"kind": "person", "id": str(people[job])}], "rule": "any"}
                    for job in band.stages
                ],
            },
            idempotency=key("approval_limit", "PKR", band.min_total),
        )
        made.append(f"approval limit PKR {band.min_total}+ {row['id']}")
    return made


def _bounds(low: str | float, high: str | float | None) -> tuple[Decimal, Decimal | None]:
    """A band's bounds compared as amounts ("500000.00" and 500000 are the same)."""
    return Decimal(str(low)), None if high is None else Decimal(str(high))
