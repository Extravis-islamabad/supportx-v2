"""0250's data step writes version 1 with the same fields `snapshot()` keeps (WP-047b S4a).

The migration spells the item's fields out (it must not import app code that later changes);
this keeps that list in step with ITEM_FIELDS plus the status, so version 1 of an item and a
version kept by a publish read the same way.
"""

import importlib.util
from pathlib import Path

from app.modules.service_catalog.service.catalog import ITEM_FIELDS

MIGRATION = Path(__file__).parents[1] / "migrations/versions/0250_catalog_item_versions.py"


def test_the_data_steps_fields_are_the_snapshots_fields() -> None:
    spec = importlib.util.spec_from_file_location("m0250", MIGRATION)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert tuple(module.SNAPSHOT_FIELDS) == (*ITEM_FIELDS, "status")
