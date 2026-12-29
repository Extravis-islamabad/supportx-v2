"""The data-wipe record's pure rules (B9 data-wipe, D-257). No I/O."""

import uuid
from datetime import date, timedelta

import pytest

from app.modules.assets.domain import disposal_wipe as w
from app.modules.assets.domain.catalogue import Problem
from app.modules.assets.domain.disposal_wipe import DataWipeMethod

TODAY = date(2026, 12, 29)
PERSON, VENDOR, FILE = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def _problems(
    *,
    method: str | None = "overwrite",
    wiped_on: date | None = TODAY,
    wiped_by: object = PERSON,
    vendor: object = None,
    note: str | None = None,
    certificate: object = None,
) -> set[tuple[str, str]]:
    found = w.wipe_problems(
        method=method,
        wiped_on=wiped_on,
        today=TODAY,
        wiped_by=wiped_by,
        vendor=vendor,
        note=note,
        certificate=certificate,
    )
    return {(p.field, p.code) for p in found}


@pytest.mark.parametrize(
    "method", ["overwrite", "cryptographic_erase", "degauss", "physical_destruction"]
)
def test_clear_purge_and_destroy_name_the_person_and_need_no_certificate(method: str) -> None:
    assert _problems(method=method) == set()
    assert _problems(method=method, wiped_by=None) == {
        ("wiped_by_id", "asset_wipe_person_required")
    }


def test_a_vendor_s_service_names_the_vendor_and_its_certificate_not_a_person() -> None:
    assert _problems(method="vendor_service", wiped_by=None, vendor=VENDOR, certificate=FILE) == (
        set()
    )
    assert _problems(method="vendor_service", wiped_by=None) == {
        ("vendor_id", "asset_wipe_vendor_required"),
        ("certificate_file_id", "asset_wipe_certificate_required"),
    }
    # A person may be named too (optional for a vendor's service).
    assert _problems(method="vendor_service", vendor=VENDOR, certificate=FILE) == set()


def test_other_says_what_was_done() -> None:
    assert _problems(method="other", note="Drilled through the platters") == set()
    assert _problems(method="other", note="   ") == {("note", "asset_wipe_note_required")}
    assert _problems(method="other", note=None) == {("note", "asset_wipe_note_required")}
    long = "x" * (w.NOTE_MAX + 1)
    assert ("note", "value_too_long") in _problems(method="other", note=long)


def test_the_day_is_required_and_never_after_today() -> None:
    assert _problems(wiped_on=TODAY - timedelta(days=30)) == set()
    assert _problems(wiped_on=TODAY + timedelta(days=1)) == {
        ("wiped_on", "asset_wipe_date_in_future")
    }
    assert _problems(wiped_on=None) == {("wiped_on", "required")}


def test_the_method_is_required_and_one_of_the_list() -> None:
    assert _problems(method=None) == {("method", "required")}
    assert _problems(method="shredded_by_hand") == {("method", "invalid_choice")}


def test_problems_come_all_at_once() -> None:
    found = w.wipe_problems(
        method="other",
        wiped_on=TODAY + timedelta(days=2),
        today=TODAY,
        wiped_by=None,
        vendor=None,
        note="",
        certificate=None,
    )
    assert found == [
        Problem("wiped_on", "asset_wipe_date_in_future"),
        Problem("wiped_by_id", "asset_wipe_person_required"),
        Problem("note", "asset_wipe_note_required"),
    ]


def test_the_certificate_rule_is_one_constant() -> None:
    """D-257 (open for Haider): required for a vendor's service only; emptying the constant
    makes it optional always, and nothing else changes."""
    assert frozenset({DataWipeMethod.VENDOR_SERVICE}) == w.CERTIFICATE_REQUIRED_FOR
    for method in DataWipeMethod:
        needs = ("certificate_file_id", "asset_wipe_certificate_required")
        assert (needs in _problems(method=method.value, vendor=VENDOR, note="n")) is (
            method in w.CERTIFICATE_REQUIRED_FOR
        )


def test_the_groups_cover_every_method_once() -> None:
    grouped = [m for _, methods in w.METHOD_GROUPS for m in methods]
    assert sorted(grouped) == sorted(DataWipeMethod)
    assert [g for g, _ in w.METHOD_GROUPS] == ["clear", "purge", "destroy", "elsewhere"]


def test_only_a_vendor_s_service_keeps_a_vendor() -> None:
    assert w.cleaned_vendor(DataWipeMethod.VENDOR_SERVICE, VENDOR) == VENDOR
    assert w.cleaned_vendor(DataWipeMethod.OVERWRITE, VENDOR) is None
