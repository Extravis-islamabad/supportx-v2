"""A low stock's draft purchase order (BID-029; REQ-AST-035 AC2): the pure rules.

Pure domain code, no I/O. The service (service/stock_drafts.py) reads the people, vendors and
currencies and writes the order; these say what goes on it.

* **quantity**: a stock rule orders in decimals (3 places, like stock), an order line in whole
  units, so the line rounds UP (2.2 boxes → 3). Outside a line's range there is no draft.
* **unit cost**: assets passes the consumable's cost in the asset base currency (D-253). It goes
  on the line only when that is the order's currency; otherwise the line has no cost and the
  buyer enters it (no silent mixing of currencies, D-253 §1).
* **title and item text**: words, trimmed to the order's limits (never an ID).
"""

import math
from decimal import Decimal, InvalidOperation

from app.modules.procurement.domain.purchase_orders import (
    CENT,
    COST_MAX,
    ITEM_TEXT_MAX,
    QUANTITY_MAX,
    TITLE_MAX,
)

NOT_LICENSED = "stock_draft_not_licensed"
NO_REQUESTER = "stock_draft_no_requester"
QUANTITY_OUT_OF_RANGE = "stock_draft_quantity_out_of_range"
REASONS = (NOT_LICENSED, NO_REQUESTER, QUANTITY_OUT_OF_RANGE)
ELLIPSIS = "…"


def whole_units(quantity: Decimal) -> int | None:
    """The line's quantity: the rule's, rounded up; None when no line can hold it."""
    try:
        units = math.ceil(quantity)
    except (InvalidOperation, OverflowError, ValueError):
        return None  # NaN or infinite: never a line
    if not 1 <= units <= QUANTITY_MAX:
        return None
    return units


def carried_unit_cost(
    unit_cost: Decimal | None, *, cost_currency: str, order_currency: str
) -> Decimal | None:
    """The line's unit cost: the passed one in the order's currency, else none (the buyer's)."""
    if unit_cost is None or cost_currency != order_currency:
        return None
    try:
        cost = unit_cost.quantize(CENT)
    except InvalidOperation:
        return None
    if cost < 0 or cost >= COST_MAX:
        return None
    return cost


def _fit(text: str, limit: int) -> str:
    folded = " ".join(text.split())
    if len(folded) <= limit:
        return folded
    return folded[: limit - len(ELLIPSIS)].rstrip() + ELLIPSIS


def fit_item_text(text: str) -> str:
    """The line's item text: spaces folded, at most ITEM_TEXT_MAX characters."""
    return _fit(text, ITEM_TEXT_MAX)


def fit_title(text: str) -> str:
    """The order's title: spaces folded, at most TITLE_MAX characters."""
    return _fit(text, TITLE_MAX)
