"""Custom asset fields in reports and exports (REQ-AST-004 AC3): how they group and are named.

Pure rules, no database: which custom field types group (choice by its admin label, yes/no by
Yes and No, a person by their name) and that their names reach report files through resolvers
this module registers (and takes back), as the CMDB does for CIs.
"""

from sqlalchemy import column

from app.modules.assets.service import reporting
from app.shared.api.filters import FieldType, FilterField
from app.shared.reporting import Dimension, DimensionKind, names_resolver

_D = DimensionKind


def _field(kind: FieldType, *, array: bool = False) -> FilterField:
    return FilterField(column("x"), kind, array=array, simple=True)


def test_choice_yes_no_and_person_group_and_the_rest_do_not() -> None:
    assert reporting.custom_dimension(_field(FieldType.ENUM)) == Dimension(_D.ADMIN_CODE)
    assert reporting.custom_dimension(_field(FieldType.BOOLEAN)) == Dimension(_D.BOOLEAN)
    person = reporting.custom_dimension(_field(FieldType.UUID))
    assert person == Dimension(_D.REFERENCE, reference="user")
    # Holdings per person, not performance: allowed for assets (people.NOT_ABOUT_PEOPLE).
    assert person is not None
    assert person.is_person
    # A multiple choice is not groupable (its cells are still named, one code at a time).
    assert reporting.custom_dimension(_field(FieldType.ENUM, array=True)) is None
    for kind in (FieldType.STRING, FieldType.DECIMAL, FieldType.DATE, FieldType.DATETIME):
        assert reporting.custom_dimension(_field(kind)) is None, kind


def test_custom_choices_and_field_names_are_registered_and_taken_back() -> None:
    kinds = ("asset.custom", "asset.custom_field")
    assert all(names_resolver(kind) is not None for kind in kinds)  # at import
    try:
        reporting.unregister()
        assert all(names_resolver(kind) is None for kind in kinds)
    finally:
        reporting.register()
    assert names_resolver("asset.custom") is reporting.custom_choice_names
    assert names_resolver("asset.custom_field") is reporting.custom_field_names
