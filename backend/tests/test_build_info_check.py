"""The release pipeline's check of a built image's constants (WP-014c's blocker, ADR-057)."""

import pytest

from app import build_info
from tooling.build_info_check import main, problems


def _build(monkeypatch: pytest.MonkeyPatch, *, required: bool, date: str | None) -> None:
    monkeypatch.setattr(build_info, "LICENCE_FILE_REQUIRED", required)
    monkeypatch.setattr(build_info, "RELEASE_DATE", date)


def test_an_onprem_image_needs_the_flag_and_a_release_date(monkeypatch: pytest.MonkeyPatch) -> None:
    _build(monkeypatch, required=True, date="2027-03-01")
    assert problems("onprem") == []
    assert main(["onprem"]) == 0
    _build(monkeypatch, required=False, date="2027-03-01")
    assert problems("onprem") == ["an on-prem image must set LICENCE_FILE_REQUIRED"]
    _build(monkeypatch, required=True, date=None)
    assert problems("onprem") == ["an on-prem image must set RELEASE_DATE"]
    assert main(["onprem"]) == 1


def test_a_saas_image_never_carries_the_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    _build(monkeypatch, required=False, date="2027-03-01")
    assert main(["saas"]) == 0
    _build(monkeypatch, required=True, date="2027-03-01")
    assert problems("saas") == ["a SaaS image must not set LICENCE_FILE_REQUIRED"]


def test_a_flagged_build_is_never_a_dev_build_whatever_its_date(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Lane C: with the flag but no date, is_dev_build() would have opened the unsigned path."""
    _build(monkeypatch, required=True, date=None)
    assert not build_info.is_dev_build()
    _build(monkeypatch, required=False, date=None)
    assert build_info.is_dev_build()


def test_the_source_checkout_is_a_saas_and_dev_build() -> None:
    assert build_info.LICENCE_FILE_REQUIRED is False
    assert build_info.RELEASE_DATE is None


def test_a_bad_kind_or_no_kind_is_refused() -> None:
    assert main(["cloud"]) == 1
    assert main([]) == 2
