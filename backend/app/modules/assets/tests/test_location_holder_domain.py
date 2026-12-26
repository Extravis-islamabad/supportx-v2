"""An asset held by a location, the pure rules (WP-065, BID-011): no I/O."""

from app.modules.assets.domain.batch import AssetBulkAction, bulk_change_problems
from app.modules.assets.domain.catalogue import AssetStateCategory
from app.modules.assets.domain.ownership import HOLDER_KINDS, state_after_holder_change


def test_a_location_is_a_holder_and_puts_a_stocked_asset_to_use() -> None:
    assert "location" in HOLDER_KINDS
    moved = state_after_holder_change(
        category=AssetStateCategory.IN_STOCK, system_state=False, before=None, after="location"
    )
    assert moved == AssetStateCategory.IN_USE
    back = state_after_holder_change(
        category=AssetStateCategory.IN_USE, system_state=False, before="location", after=None
    )
    assert back == AssetStateCategory.IN_STOCK


def test_a_bulk_assignment_takes_a_place_only_with_a_location() -> None:
    to_place = {"holder_kind": "location", "holder_id": "s1", "building": "HQ", "room": "2"}
    assert bulk_change_problems(AssetBulkAction.ASSIGN, to_place) == []
    to_person = {"holder_kind": "user", "holder_id": "u1", "room": "2"}
    assert [p.field for p in bulk_change_problems(AssetBulkAction.ASSIGN, to_person)] == [
        "changes.room"
    ]
