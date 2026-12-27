"""D-253 (Haider 12-26): an asset's money is in the tenant's base currency. Pure, no I/O.

Book value and total cost of ownership add up across assets, so an amount in another currency
would be summed as if it were the base one. The services (assets, products, disposals) ask
`money_currency_problems` with the record's money before the save and what the save sends.
"""

from collections.abc import Mapping
from typing import Any

from app.modules.assets.domain.catalogue import Problem

CURRENCY_NOT_BASE = "asset_currency_not_base"
PRICE_NEEDED_IN_BASE = "asset_price_needed_in_base"


def money_currency_problems(  # noqa: PLR0913 - the record's money before and after
    base: str,
    sent: Mapping[str, Any],
    *,
    before_currency: str | None,
    before_prices: frozenset[str],
    prices: tuple[str, ...],
    received: bool = False,
) -> list[Problem]:
    """D-253 (Haider 12-26): money is in the tenant's base currency; pure (assets and products).

    - A currency changed to another than the base is refused, naming the base.
    - A price sent while the currency (as it will be) is another is refused: a foreign price is
      never summed as if it were the base one.
    - Moving a priced record from another currency to the base (or clearing its currency, which
      reads as the base) needs EACH amount it had sent again in the same save, a new value or
      null (lane A's #1117 reviews): otherwise USD 1,200 would become PKR 1,200 unchanged, and
      re-sending only the tax would leave the old price behind. `before_prices`: the amount
      fields the record had a value in.
    - Re-sending the currency a record already has is no change, so never refused; a receipt's
      unpriced assets keep the order's currency to say so ("Bought in USD").
    """
    before = None if before_currency is None else before_currency.upper()
    currency = sent.get("currency", before_currency)
    upper = None if currency is None else str(currency).upper()
    changed = "currency" in sent and upper != before
    priced_now = any(sent.get(k) is not None for k in prices)
    if upper is not None and upper != base:
        if priced_now or (changed and not received):
            return [Problem("currency", CURRENCY_NOT_BASE, (("base", base),))]
        return []
    moved_to_base = changed and before is not None and before != base
    if not moved_to_base:
        return []
    return [
        Problem(field, PRICE_NEEDED_IN_BASE, (("base", base),))
        for field in prices
        if field in before_prices and field not in sent
    ]
