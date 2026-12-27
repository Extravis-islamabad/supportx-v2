"""Every field a report can group by or list reads as its name, never its code (VMQA-76; rule d).

The console names a report field by `work_item.field.<name>` where a record field has one, else
`report_field.<name>` (names.ts `fieldLabelKey`, the server's `field_label`). This walks every
built-in report's groupings and columns, and every field the asset and CMDB sources offer (the
console offers all of them, VMQA-76), and fails on any without a label in English, Arabic and
Urdu.
"""

import pytest

from app.modules.analytics.domain.builtin import BUILTIN
from app.modules.assets.service.assets import ASSET_FIELDS
from app.modules.assets.service.reporting import MONEY_FIELDS, REPORT_ONLY_FIELDS
from app.modules.cmdb.service.cis import CI_FIELDS
from app.modules.cmdb.service.reporting import RELATIONSHIP_FIELDS
from tests.test_error_labels import label_keys

LOCALES = ("en", "ar", "ur")


def _key(field: str, english: set[str]) -> str:
    own = f"work_item.field.{field}"
    return own if own in english else f"report_field.{field}"


def _shipped(field: str) -> bool:
    """A built-in field: custom fields name themselves, related ones by their relation."""
    return not field.startswith("custom.") and "." not in field


def _builtin_fields() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for code, report in BUILTIN.items():
        definition = report.definition
        names = [g.field for g in definition.group_by] + list(definition.columns or [])
        for name in names:
            if _shipped(name):
                found.setdefault(name, set()).add(code)
    return found


SOURCE_FIELDS = {
    "asset": {*ASSET_FIELDS.fields, *REPORT_ONLY_FIELDS, *MONEY_FIELDS},
    "cmdb_ci": set(CI_FIELDS.fields),
    "cmdb_relationship": set(RELATIONSHIP_FIELDS.fields),
}


@pytest.mark.parametrize("locale", LOCALES)
def test_every_built_in_report_s_groupings_and_columns_have_a_label(locale: str) -> None:
    english, keys = label_keys("en"), label_keys(locale)
    missing = {
        f"{_key(field, english)} (in {min(codes)})"
        for field, codes in _builtin_fields().items()
        if _key(field, english) not in keys
    }
    assert not missing, sorted(missing)


@pytest.mark.parametrize("locale", LOCALES)
@pytest.mark.parametrize("source", sorted(SOURCE_FIELDS))
def test_every_field_the_asset_and_cmdb_sources_offer_has_a_label(source: str, locale: str) -> None:
    english, keys = label_keys("en"), label_keys(locale)
    missing = sorted(
        _key(field, english)
        for field in SOURCE_FIELDS[source]
        if _shipped(field) and _key(field, english) not in keys
    )
    assert not missing, missing


def test_the_built_ins_that_vmqa_76_named_group_by_a_labelled_field() -> None:
    english = label_keys("en")
    group = BUILTIN["assets_by_product_type"].definition.group_by[0].field
    assert _key(group, english) == "report_field.product_type_id"
    assert "report_field.product_type_id" in english
