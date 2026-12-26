"""Who holds an asset and how assets relate: the pure rules (WP-049a s4; REQ-AST-018, 026, 027).

No I/O. The lists match migration 0111's checks.
"""

from collections.abc import Mapping

from app.modules.assets.domain.catalogue import AssetStateCategory

# BID-011 (0294): a location, a site with an optional building, floor and room (0293).
HOLDER_KINDS = ("user", "department", "asset", "location")
RELATIONSHIP_KINDS = ("connected_to", "depends_on", "runs_on", "backs_up")


def would_nest_in_itself(
    asset_id: str, new_parent_id: str, parents: Mapping[str, str | None]
) -> bool:
    """True when fitting `asset_id` to `new_parent_id` puts it inside itself (REQ-AST-018 AC3).

    `parents` maps asset ID -> its parent asset ID. Walking up from the new parent must never
    reach the asset; a broken chain (a loop already stored) also counts, so it is refused.
    """
    seen: set[str] = set()
    current: str | None = new_parent_id
    while current is not None:
        if current == asset_id or current in seen:
            return True
        seen.add(current)
        current = parents.get(current)
    return False


# Who puts an asset to use when they hold it (REQ-AST-015): a person or a department. A part
# fitted into another asset is not "given" to anyone, so it never moves the state.
# A location (BID-011) puts it to use there too: a meeting room's screen, a branch's printer.
USING_HOLDERS = frozenset({"user", "department", "location"})
# Where a person may send an asset they take back, instead of the automatic in stock (REQ-AST-015
# AC2: "unless the user picks in repair"); a specific in-stock state is allowed too.
TAKE_BACK_STATES = frozenset({AssetStateCategory.IN_STOCK, AssetStateCategory.IN_REPAIR})


def state_after_holder_change(
    *, category: str, system_state: bool, before: str | None, after: str | None
) -> AssetStateCategory | None:
    """The state meaning an asset moves to when its holder changes, or None to stay (REQ-AST-015).

    `category` is the meaning of the asset's state now; `before`/`after` the holder kinds (None:
    no one). Given to a person or department while in stock: in use (AC1). Taken back from its
    last person or department while in use: in stock (AC2). Anything else (in repair, retired,
    disposed, a system state such as on loan, a person-to-person swap) stays where it is (AC3).
    """
    if after in USING_HOLDERS and category == AssetStateCategory.IN_STOCK:
        return AssetStateCategory.IN_USE
    if (
        after is None
        and before in USING_HOLDERS
        and category == AssetStateCategory.IN_USE
        and not system_state
    ):
        return AssetStateCategory.IN_STOCK
    return None
