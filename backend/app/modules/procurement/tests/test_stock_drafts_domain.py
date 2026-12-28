"""A low stock's draft purchase order (BID-029): the pure rules and the maker's early answers.

No database: quantities, costs, titles, the vendor rule out of draft, and what the maker says
when procurement is not licensed (it returns before any query).
"""

import uuid
from dataclasses import FrozenInstanceError, fields
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.core.database import SESSION_TENANT_KEY
from app.core.tenancy import TenantContext
from app.modules import licensing
from app.modules.procurement.domain import purchase_orders as po_rules
from app.modules.procurement.domain import stock_drafts as rules
from app.modules.procurement.domain.purchase_orders import PoStatus
from app.modules.procurement.service.stock_drafts import DraftOutcome, make_stock_draft
from app.shared.labels import plain_label


@pytest.mark.parametrize(
    ("quantity", "units"),
    [
        (Decimal(3), 3),
        (Decimal("2.2"), 3),  # lines are whole: always rounded up, never down
        (Decimal("0.001"), 1),
        (Decimal("4.000"), 4),
        (Decimal(1_000_000), 1_000_000),
    ],
)
def test_the_line_takes_the_rule_s_quantity_rounded_up(quantity: Decimal, units: int) -> None:
    assert rules.whole_units(quantity) == units


@pytest.mark.parametrize(
    "quantity",
    [Decimal(0), Decimal(-2), Decimal("1000000.5"), Decimal("NaN"), Decimal("Infinity")],
)
def test_no_line_for_a_quantity_it_cannot_hold(quantity: Decimal) -> None:
    assert rules.whole_units(quantity) is None


def test_the_cost_is_carried_only_in_the_order_s_own_currency() -> None:
    """D-253: never mixed. Another currency leaves the price for the buyer, never converted."""
    same = rules.carried_unit_cost(Decimal("1250.5"), cost_currency="PKR", order_currency="PKR")
    assert same == Decimal("1250.50")
    assert (
        rules.carried_unit_cost(Decimal("1250.5"), cost_currency="PKR", order_currency="USD")
        is None
    )
    assert rules.carried_unit_cost(None, cost_currency="PKR", order_currency="PKR") is None
    assert rules.carried_unit_cost(Decimal(-1), cost_currency="PKR", order_currency="PKR") is None
    assert (
        rules.carried_unit_cost(Decimal(10) ** 12, cost_currency="PKR", order_currency="PKR")
        is None
    )


def test_titles_and_item_texts_fit_the_order_s_limits() -> None:
    assert rules.fit_title("  Restock:   Toner  ") == "Restock: Toner"
    long = rules.fit_title("Restock: " + "x" * 400)
    assert len(long) == po_rules.TITLE_MAX
    assert long.endswith(rules.ELLIPSIS)
    assert len(rules.fit_item_text("y" * 500)) == po_rules.ITEM_TEXT_MAX
    assert rules.fit_item_text("   ") == ""


@pytest.mark.parametrize("language", ["en", "ar", "ur"])
def test_the_title_is_in_words_with_and_without_a_site(language: str) -> None:
    with_site = plain_label(
        "purchase_order.stock_draft_title", language, item="Toner HP 26A", site="Lahore"
    )
    assert "Toner HP 26A" in with_site
    assert "Lahore" in with_site
    assert "{{" not in with_site
    alone = plain_label("purchase_order.stock_draft_title_no_site", language, item="Toner HP 26A")
    assert "Toner HP 26A" in alone
    assert "{{" not in alone


def test_the_english_title_reads_as_agreed() -> None:
    assert (
        plain_label("purchase_order.stock_draft_title", "en", item="Toner", site="Lahore")
        == "Restock: Toner at Lahore"
    )
    assert plain_label("purchase_order.stock_draft_title_no_site", "en", item="Toner") == (
        "Restock: Toner"
    )


def test_only_a_draft_may_lack_a_vendor() -> None:
    assert po_rules.vendor_problem_for(PoStatus.PENDING_APPROVAL, has_vendor=False) == (
        "purchase_order_vendor_required"
    )
    # Not wanted: cancelled without choosing a vendor (the CHECK allows it).
    assert po_rules.vendor_problem_for(PoStatus.CANCELED, has_vendor=False) is None
    assert po_rules.vendor_problem_for(PoStatus.DRAFT, has_vendor=False) is None
    assert po_rules.vendor_problem_for(PoStatus.PENDING_APPROVAL, has_vendor=True) is None


def test_an_order_answers_its_stock_until_received_closed_canceled_or_rejected() -> None:
    closed = {
        PoStatus.RECEIVED,
        PoStatus.INVOICE_RECEIVED,
        PoStatus.CLOSED,
        PoStatus.CANCELED,
        PoStatus.REJECTED,
    }
    assert set(PoStatus) - po_rules.RESTOCK_OPEN == closed


def test_the_outcome_is_lane_a_s_shape() -> None:
    """Same fields in the same order as assets' DraftOutcome (frozen)."""
    outcome = DraftOutcome(None, created=False, reason=rules.NO_REQUESTER)
    assert [f.name for f in fields(DraftOutcome)] == ["order_id", "created", "reason"]
    with pytest.raises(FrozenInstanceError):
        outcome.created = True  # type: ignore[misc]  # frozen: the assignment must fail


async def test_not_licensed_makes_nothing_and_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    async def not_licensed(_tenant: uuid.UUID, _feature: object) -> bool:
        return False

    monkeypatch.setattr(licensing, "has_feature", not_licensed)
    session = SimpleNamespace(info={SESSION_TENANT_KEY: TenantContext(uuid.uuid4())})
    outcome = await make_stock_draft(
        session,  # type: ignore[arg-type]  # never queried: the licence answers first
        consumable_id=uuid.uuid4(),
        item_text="Toner HP 26A",
        vendor_id=None,
        site_id=None,
        quantity=Decimal(3),
        unit_cost=None,
        requester_candidates=(uuid.uuid4(),),
        rule_id=uuid.uuid4(),
        stock_id=uuid.uuid4(),
    )
    assert outcome == DraftOutcome(None, created=False, reason="stock_draft_not_licensed")


@pytest.mark.parametrize("code", rules.REASONS)
@pytest.mark.parametrize("language", ["en", "ar", "ur"])
def test_every_reason_reads_as_a_sentence(code: str, language: str) -> None:
    """Lane A shows `stock_draft_reason.<code>` on the low-stock alert."""
    text = plain_label(f"stock_draft_reason.{code}", language)
    assert text != f"stock_draft_reason.{code}"
    assert code not in text
