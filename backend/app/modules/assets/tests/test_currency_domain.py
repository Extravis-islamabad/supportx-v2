"""D-253's money rule, pure (domain/currency.py): every case, no database."""

from app.modules.assets.domain.currency import money_currency_problems

PRICES = ("purchase_price", "purchase_tax")


def _codes(sent: dict[str, object], **before: object) -> list[tuple[str, str]]:
    found = money_currency_problems(
        "PKR",
        sent,
        before_currency=before.get("currency"),  # type: ignore[arg-type] # a test's loose kwargs
        before_priced=bool(before.get("priced")),
        prices=PRICES,
        received=bool(before.get("received")),
    )
    return [(p.field, p.code) for p in found]


def test_another_currency_is_refused_on_a_new_record_and_on_a_change() -> None:
    assert _codes({"currency": "USD"}) == [("currency", "asset_currency_not_base")]
    assert _codes({"currency": "USD"}, currency="PKR") == [("currency", "asset_currency_not_base")]
    assert _codes({"currency": "PKR", "purchase_price": "1"}) == []


def test_resending_a_record_s_own_currency_is_no_change() -> None:
    """Lane A's #1117 nit: an old row's USD sent back unchanged is not refused."""
    assert _codes({"currency": "USD"}, currency="USD") == []


def test_a_price_on_a_record_in_another_currency_is_refused() -> None:
    assert _codes({"purchase_price": "1"}, currency="USD") == [
        ("currency", "asset_currency_not_base")
    ]


def test_moving_a_priced_record_to_the_base_needs_its_price_again() -> None:
    """Lane A's #1117 review: USD 1,200 must never become PKR 1,200 by a relabel."""
    assert _codes({"currency": "PKR"}, currency="USD", priced=True) == [
        ("purchase_price", "asset_price_needed_in_base")
    ]
    assert (
        _codes({"currency": "PKR", "purchase_price": "330000"}, currency="USD", priced=True) == []
    )
    assert _codes({"currency": "PKR"}, currency="USD", priced=False) == []  # nothing to relabel


def test_a_receipt_s_unpriced_assets_keep_the_order_s_currency() -> None:
    assert _codes({"currency": "USD"}, received=True) == []
    assert _codes({"currency": "USD", "purchase_price": "1"}, received=True) == [
        ("currency", "asset_currency_not_base")
    ]
