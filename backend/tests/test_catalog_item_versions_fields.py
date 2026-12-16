"""0250's data step writes version 1 with the same fields `snapshot()` keeps (WP-047b S4a).

The migration spells the item's fields out (it must not import app code that later changes);
this keeps that list in step with ITEM_FIELDS plus the status, so version 1 of an item and a
version kept by a publish read the same way.
"""

import importlib.util
from pathlib import Path

from app.modules.service_catalog.service.catalog import ITEM_FIELDS

MIGRATION = Path(__file__).parents[1] / "migrations/versions/0250_catalog_item_versions.py"
# Fields added to items after 0250, each with its migration: a merged migration is never
# edited, so 0250's version 1 lacks them and reads the value it had then (the service's
# domain/versions.LATER_DEFAULTS), never the live item's.
# One line per new item field, with the migration that added it: that cost is on purpose (lane A).
AFTER_0250 = {"review_step": "0274"}


def test_the_data_steps_fields_are_the_snapshots_fields() -> None:
    spec = importlib.util.spec_from_file_location("m0250", MIGRATION)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    as_of_0250 = tuple(f for f in ITEM_FIELDS if f not in AFTER_0250)
    assert tuple(module.SNAPSHOT_FIELDS) == (*as_of_0250, "status")
    assert set(AFTER_0250) <= set(ITEM_FIELDS)  # each later field is a kept field
