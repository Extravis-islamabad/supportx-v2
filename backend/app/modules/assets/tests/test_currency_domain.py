"""D-253's money rule, pure (domain/currency.py): every case, no database."""

from app.modules.assets.domain.currency import money_currency_problems

PRICES = ("purchase_price", "purchase_tax")


def _codes(
    sent: dict[str, object],
    *,
    currency: str | None = None,
    priced: tuple[str, ...] = (),
    received: bool = False,
) -> list[tuple[str, str]]:
    found = money_currency_problems(
        "PKR",
        sent,
        before_currency=currency,
        before_prices=frozenset(priced),
        prices=PRICES,
        received=received,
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
    price = ("purchase_price",)
    assert _codes({"currency": "PKR"}, currency="USD", priced=price) == [
        ("purchase_price", "asset_price_needed_in_base")
    ]
    assert _codes({"currency": "PKR", "purchase_price": "9"}, currency="USD", priced=price) == []
    assert _codes({"currency": "PKR"}, currency="USD") == []  # nothing to relabel


def test_every_amount_it_had_must_be_sent_again() -> None:
    """Lane A's #1117 nit (a): re-sending only the tax would leave the old price behind."""
    both = ("purchase_price", "purchase_tax")
    assert _codes({"currency": "PKR", "purchase_tax": "1"}, currency="USD", priced=both) == [
        ("purchase_price", "asset_price_needed_in_base")
    ]
    sent: dict[str, object] = {"currency": "PKR", "purchase_price": "9", "purchase_tax": None}
    assert _codes(sent, currency="USD", priced=both) == []


def test_clearing_the_currency_of_a_priced_record_reads_as_the_base() -> None:
    """Lane A's #1117 nit (b): no currency means the base, so it is a move to the base."""
    assert _codes({"currency": None}, currency="USD", priced=("purchase_price",)) == [
        ("purchase_price", "asset_price_needed_in_base")
    ]


def test_a_receipt_s_unpriced_assets_keep_the_order_s_currency() -> None:
    assert _codes({"currency": "USD"}, received=True) == []
    assert _codes({"currency": "USD", "purchase_price": "1"}, received=True) == [
        ("currency", "asset_currency_not_base")
    ]
