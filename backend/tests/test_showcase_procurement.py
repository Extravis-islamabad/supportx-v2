"""The showcase's purchasing demo data (WP-065; the coordinator, 2026-12-16), without a database.

The personas keep separation of duties, every right the roles name exists, and the contracts
show what the 8 Jan demo needs.
"""

from decimal import Decimal

from app.core.modules import ModuleRegistry, discover_modules
from app.modules.identity_access import build_catalogue
from tooling import showcase_procurement as procurement
from tooling import showcase_seed as seed


def test_neither_purchasing_persona_is_the_admin_or_the_approver() -> None:
    holders = set(seed.PURCHASING_PEOPLE.values())
    assert seed.ADMIN not in holders
    assert seed.APPROVER not in holders
    assert len(holders) == len(seed.PURCHASING_PEOPLE)  # the buyer is not the finance person
    assert set(seed.PURCHASING_PEOPLE) == set(procurement.ROLES)
    # Both already use the console: giving a custom role to a requester would move them off
    # the portal (D-129), and Rabia's and Tariq's portal journeys are demoed.
    assert all("requester" not in person.roles for person in holders)


def test_every_right_the_roles_name_exists_and_the_buyer_sees_purchase_costs_only() -> None:
    known = set(build_catalogue(ModuleRegistry.from_specs(discover_modules())).permissions)
    for _, rights in procurement.ROLES.values():
        assert set(rights) <= known, set(rights) - known
    _, buyer = procurement.ROLES[procurement.BUYER]
    # D-254: purchase prices, never asset book values or contract costs.
    assert "purchase_orders.view_costs" in buyer
    assert not {"assets.view_financials", "contracts.view_costs"} & set(buyer)


def test_the_contracts_show_a_renewal_soon_an_auto_renewal_and_dell() -> None:
    contracts = procurement.CONTRACTS
    assert any(c.ends_in_days <= 30 for c in contracts)  # the reminder shows (REQ-CON-006)
    assert any(c.auto_renew_months for c in contracts)  # REQ-CON-008
    assert any(c.vendor == "Dell Technologies" for c in contracts)  # the demo POs' vendor
    assert {c.vendor for c in contracts} <= set(procurement.VENDORS)
    assert len({c.name for c in contracts}) == len(contracts)  # idempotent by name


def test_vmqa_65_showcase_contract_costs_are_in_its_base_currency_usd() -> None:
    """A contract's cost is in the tenant's base currency: USD on the showcase, so a support
    contract reads 16,000, never 4,500,000 rupees shown as dollars (VMQA-65, option A)."""
    costs = [Decimal(c.cost) for c in procurement.CONTRACTS]
    assert costs == [
        Decimal("16000.00"),
        Decimal("67000.00"),
        Decimal("8000.00"),
        Decimal("900.00"),  # the laptop warranty (VMQA-83)
    ]
    assert all(cost < Decimal(100_000) for cost in costs)  # sized in USD, not PKR


def test_vmqa_83_the_support_and_warranty_contracts_cover_the_seeds_own_laptops() -> None:
    from tooling import showcase_assets as assets  # noqa: PLC0415 - this test only

    laptops = {a.serial for a in assets.ASSETS if a.product == assets.PRODUCTS[0].name}
    assert set(procurement.LAPTOPS) == laptops
    covering = {c.type_api_name: set(c.covers) for c in procurement.CONTRACTS if c.covers}
    assert covering["support"] == laptops
    assert covering["warranty"]
    assert covering["warranty"] <= laptops
