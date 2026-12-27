"""The software catalogue's rules (WP-065 L1; REQ-SAM-001/002). Pure."""

from decimal import Decimal

from app.modules.assets.domain.software import (
    COMPLIANCE_MEANINGS,
    COUNTED_MEANINGS,
    DEFAULT_MEANING,
    SoftwareMeaning,
    clean_named,
    clean_title,
    money,
    version_key,
)


def test_an_imported_title_starts_unidentified() -> None:
    assert DEFAULT_MEANING is SoftwareMeaning.UNIDENTIFIED  # REQ-SAM-001 AC1


def test_excluded_titles_are_never_counted_and_only_managed_ones_are_in_compliance() -> None:
    assert SoftwareMeaning.EXCLUDED not in COUNTED_MEANINGS  # REQ-SAM-002 AC2
    assert {SoftwareMeaning.MANAGED} == COMPLIANCE_MEANINGS
    assert SoftwareMeaning.PROHIBITED in COUNTED_MEANINGS


def test_a_new_title_needs_a_name_and_trims_its_text() -> None:
    assert clean_title({}, creating=True).problems == [("name", "required")]
    cleaned = clean_title({"name": "  Office  ", "version_label": " 2024 "}, creating=True)
    assert cleaned.problems == []
    assert cleaned.values == {"name": "Office", "version_label": "2024"}


def test_an_edit_sends_only_what_changed_and_may_clear_optional_text() -> None:
    cleaned = clean_title({"version_label": None}, creating=False)
    assert cleaned.values == {"version_label": None}
    assert clean_title({"name": ""}, creating=False).problems == []  # absent name on edit: kept


def test_cost_is_money_or_refused() -> None:
    assert clean_title({"name": "X", "cost": "12.50"}, creating=True).values["cost"] == Decimal(
        "12.50"
    )
    bads: list[object] = ["-1", "1.234", "abc", True, [], "1e30"]
    for bad in bads:
        assert clean_title({"name": "X", "cost": bad}, creating=True).problems == [
            ("cost", "invalid_number")
        ], bad
    assert money(0) == Decimal("0.00")


def test_names_are_limited_and_typed() -> None:
    assert clean_title({"name": "x" * 301}, creating=True).problems == [("name", "too_long")]
    assert clean_title({"name": 5}, creating=True).problems == [("name", "invalid_type")]
    assert clean_title({"name": "X", "is_suite": "yes"}, creating=True).problems == [
        ("is_suite", "invalid_type")
    ]


def test_manufacturers_have_a_display_name_categories_do_not() -> None:
    made = clean_named({"name": "Microsoft", "display_name": "MS"}, creating=True, display=True)
    assert made.values == {"name": "Microsoft", "display_name": "MS"}
    category = clean_named({"name": "Graphics", "display_name": "G"}, creating=True, display=False)
    assert category.values == {"name": "Graphics"}


def test_versions_group_under_one_name_whatever_the_case_and_spacing() -> None:
    assert version_key("Microsoft  Office") == version_key("microsoft office")
