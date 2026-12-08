"""The pre-upgrade licence check (WP-013 condition 2): pass, fail and no licence file."""

import json
from datetime import date
from pathlib import Path

import pytest

from app.modules.licensing.domain.licence import LicenceRejectedError
from app.modules.licensing.tests.test_onprem import FakeCore
from app.modules.licensing.upgrade_check import Outcome
from app.modules.licensing.upgrade_check import run as run_check

FIELDS = {
    "licence_id": "LIC-1",
    "customer": "Example Bank",
    "edition": "professional",
    "issued_at": "2027-01-10",
    "expires_at": "2028-01-09",
    "maintenance_until": "2027-06-30",
}


def run(found: dict[str, str], core: FakeCore | None) -> Outcome:
    """The check with the build's release date given as these tests' SUPPORTX_RELEASE_DATE key
    (a test-only stand-in: the real hook reads app.build_info, never the environment)."""
    found = dict(found)
    release = found.pop("SUPPORTX_RELEASE_DATE", None)
    return run_check(found, core, date.fromisoformat(release) if release else None)


def licence(tmp_path: Path, **fields: object) -> str:
    path = tmp_path / "licence.json"
    path.write_text(json.dumps({**FIELDS, **fields, "signature": "ed25519:prod-2026:sig"}))
    return str(path)


def env(tmp_path: Path, release: str | None, **fields: object) -> dict[str, str]:
    found = {"SUPPORTX_PROFILE": "production", "SUPPORTX_LICENCE_FILE": licence(tmp_path, **fields)}
    return found if release is None else {**found, "SUPPORTX_RELEASE_DATE": release}


@pytest.mark.parametrize("release", ["2027-03-01", "2027-06-30"])  # the last day still counts
def test_a_release_within_maintenance_passes(tmp_path: Path, release: str) -> None:
    outcome = run(env(tmp_path, release), FakeCore())
    assert outcome.allowed
    assert "until 2027-06-30" in outcome.message


def test_a_release_after_maintenance_stops_the_upgrade_with_a_plain_message(
    tmp_path: Path,
) -> None:
    outcome = run(env(tmp_path, "2027-07-01"), FakeCore())
    assert not outcome.allowed
    assert outcome.message == (
        "This release is dated 2027-07-01, after the licence's maintenance_until (2027-06-30). "
        "Nothing has been changed. Import a renewed licence, then run the upgrade again."
    )


def test_a_licence_without_a_maintenance_end_never_stops_an_upgrade(tmp_path: Path) -> None:
    outcome = run(env(tmp_path, "2099-01-01", maintenance_until=None), FakeCore())
    assert outcome.allowed
    assert "no end date" in outcome.message


def test_no_licence_file_skips_the_check(tmp_path: Path) -> None:
    for found in (
        {"SUPPORTX_RELEASE_DATE": "2027-07-01"},
        {"SUPPORTX_RELEASE_DATE": "2027-07-01", "SUPPORTX_LICENCE_FILE": str(tmp_path / "none")},
    ):
        outcome = run(found, FakeCore())
        assert outcome.allowed
        assert outcome.message.startswith("No licence file: the licence check is skipped.")
        assert "maintenance_expired" in outcome.message


def test_a_dev_image_without_a_release_date_skips_the_check(tmp_path: Path) -> None:
    outcome = run(env(tmp_path, None), FakeCore())
    assert outcome.allowed
    assert "dev build" in outcome.message


def test_a_refused_licence_does_not_block_the_upgrade_but_says_so(tmp_path: Path) -> None:
    outcome = run(env(tmp_path, "2027-07-01"), FakeCore(refuse="signature_invalid"))
    assert outcome.allowed
    assert "signature_invalid" in outcome.message
    assert "read-only" in outcome.message
    assert "maintenance_expired" in outcome.message
    # Without any core in the image, the same.
    assert run(env(tmp_path, "2027-07-01"), None).allowed


def test_the_dev_core_is_honoured_in_dev_and_test_only(tmp_path: Path) -> None:
    dev_core = {"SUPPORTX_LICENCE_ALLOW_DEV_CORE": "true"}
    production = run({**env(tmp_path, "2027-07-01"), **dev_core}, FakeCore("dev"))
    assert production.allowed  # refused licence: read-only, never blocking
    assert "licence_core_dev_build" in production.message
    dev = run(
        {**env(tmp_path, "2027-07-01"), **dev_core, "SUPPORTX_PROFILE": "dev"}, FakeCore("dev")
    )
    assert not dev.allowed  # a dev core verified it, and the date is past maintenance


def test_the_environment_cannot_move_the_release_date(tmp_path: Path) -> None:
    """Lane C's #833 review: an operator's SUPPORTX_RELEASE_DATE (the chart's app.extraEnv)
    changes nothing; only the image's build constant counts."""
    found = {**env(tmp_path, None), "SUPPORTX_RELEASE_DATE": "2020-01-01"}
    assert "dev build" in run_check(found, FakeCore(), None).message  # ignored, not 2020
    past = run_check(found, FakeCore(), date(2027, 7, 1))
    assert not past.allowed  # the build's date decides


def test_a_release_build_never_takes_the_dev_path_whatever_the_profile(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app import build_info  # noqa: PLC0415
    from app.modules.licensing.upgrade_check import verifier_from  # noqa: PLC0415

    monkeypatch.setattr(build_info, "RELEASE_DATE", "2027-07-01")
    verifier = verifier_from(
        {"SUPPORTX_PROFILE": "dev", "SUPPORTX_LICENCE_ALLOW_DEV_CORE": "true"}, FakeCore("dev")
    )
    unsigned = json.dumps(FIELDS).encode()
    with pytest.raises(LicenceRejectedError) as caught:
        verifier.verify(unsigned)
    assert caught.value.reason == "licence_core_dev_build"
