"""The asset list's built-in views (WP-049b s4a; REQ-AST-047). Pure.

`warranty_expiring` lists assets whose warranty ends within WARRANTY_VIEW_DAYS (or the notice
days, when longer). `recently_discovered` lists assets discovery found in the last RECENT_DAYS
days; it stays empty until discovery (WP-050) exists, and the screen says so.
"""

from enum import StrEnum

RECENT_DAYS = 30
# Appendix A (REQ-AST-062 AC2): the warranty-expiring view looks 90 days ahead, apart from the
# managers' notice (30 days, `warranty_notice_days`); a longer notice widens the view with it.
WARRANTY_VIEW_DAYS = 90
LIST_KEY = "assets"  # the asset list's key in the shared list-settings store
CONSUMABLES_LIST_KEY = "asset_consumables"  # the consumables list's


class AssetView(StrEnum):
    """A built-in view of the asset list."""

    ALL = "all"
    MINE = "mine"
    SCAN_FAILURES = "scan_failures"
    LOANABLE = "loanable"
    IN_STOCK = "in_stock"
    WARRANTY_EXPIRING = "warranty_expiring"
    RECENTLY_DISCOVERED = "recently_discovered"
    # D-253: assets with no purchase price (e.g. received from an order in another currency,
    # "Bought in USD: enter the price in PKR"), so none is left out of the totals silently.
    PRICE_NEEDED = "price_needed"


VIEW_CODES: tuple[str, ...] = tuple(v.value for v in AssetView)
