"""The on-prem verifier against a fake licence core (WP-013, D-212).

The fake follows `supportx_licence.pyi` (the private repository's published contract), so public
CI needs no private code. The real wheel runs these same cases in the `licence-build` job.
"""

import base64
import json
import os
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal

import pytest
import structlog

from app.core.modules import discover_modules
from app.modules import licensing as licensing_module
from app.modules.licensing.domain.entitlement import (
    Entitlement,
    EntitlementState,
    StateReason,
)
from app.modules.licensing.domain.licence import LicenceRejectedError
from app.modules.licensing.infra.onprem import (
    CORE_DEV_BUILD,
    CORE_MISSING,
    LicenceCoreVerifier,
    load_core,
)
from app.modules.licensing.infra.providers import LicenceFileProvider, NoInstallationCheck
from app.modules.licensing.service.entitlements import EntitlementService

DEV_KEY_BYTES = bytes(range(32))  # any 32 bytes stand in for the dev-test public key
DEV_KEY = base64.b64encode(DEV_KEY_BYTES).decode()
NOW = datetime(2027, 6, 1, tzinfo=UTC)
TENANT = uuid.UUID("00000000-0000-7000-8000-000000000001")
FIELDS = {
    "licence_id": "LIC-1",
    "customer": "Example Bank",
    "edition": "professional",
    "issued_at": "2027-01-10",
    "expires_at": "2028-01-09",
}


class FakeLicenceError(ValueError):
    """`supportx_licence.LicenceError`: args[0] is the reason code."""


@dataclass(frozen=True)
class FakeLicence:
    key_id: str
    payload: str


class FakeCore:
    """`supportx_licence` as its stub describes it: a release or dev build."""

    LicenceError = FakeLicenceError

    def __init__(self, profile: str = "release", refuse: str | None = None) -> None:
        self.profile = profile
        self.refuse = refuse
        self.dev_keys: list[bytes | None] = []

    def build_profile(self) -> str:
        return self.profile

    def verify(self, raw: bytes, *, dev_public_key: bytes | None = None) -> FakeLicence:
        self.dev_keys.append(dev_public_key)
        if self.refuse is not None:
            raise FakeLicenceError(self.refuse, "detail for logs")
        data = json.loads(raw)
        data.pop("signature", None)
        canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return FakeLicence("prod-2026", canonical)


def signed(**extra: Any) -> bytes:  # noqa: ANN401
    return json.dumps({**FIELDS, **extra, "signature": "ed25519:prod-2026:sig"}).encode()


def verifier(core: FakeCore | None, **kwargs: Any) -> LicenceCoreVerifier:  # noqa: ANN401
    options: dict[str, Any] = {"allow_unsigned": False, "allow_dev_core": False, **kwargs}
    return LicenceCoreVerifier(core, **options)


def test_a_release_core_vouches_for_the_signed_fields_only() -> None:
    payload = json.loads(verifier(FakeCore()).verify(signed()))
    assert payload == FIELDS
    assert "signature" not in payload


def test_no_core_is_a_refusal_never_a_crash() -> None:
    with pytest.raises(LicenceRejectedError) as caught:
        verifier(None).verify(signed())
    assert caught.value.reason == CORE_MISSING


@pytest.mark.parametrize(
    "reason",
    [
        "licence_malformed",
        "licence_unsigned",
        "signature_malformed",
        "signature_unknown_key",
        "signature_invalid",
    ],
)
def test_the_cores_refusal_keeps_its_reason_code(reason: str) -> None:
    with pytest.raises(LicenceRejectedError) as caught:
        verifier(FakeCore(refuse=reason)).verify(signed())
    assert caught.value.reason == reason
    assert "detail for logs" not in str(caught.value)  # the code only


def test_a_dev_build_of_the_core_is_refused_unless_the_setting_allows_it() -> None:
    with pytest.raises(LicenceRejectedError) as caught:
        verifier(FakeCore("dev")).verify(signed())
    assert caught.value.reason == CORE_DEV_BUILD
    core = FakeCore("dev")
    assert json.loads(verifier(core, allow_dev_core=True, dev_public_key=DEV_KEY).verify(signed()))
    assert core.dev_keys == [DEV_KEY_BYTES]


def test_a_release_core_is_never_handed_the_dev_key() -> None:
    core = FakeCore()
    verifier(core, allow_dev_core=False, dev_public_key=DEV_KEY).verify(signed())
    assert core.dev_keys == [None]


def test_a_bad_dev_key_setting_fails_loudly() -> None:
    with pytest.raises(ValueError, match="base64"):
        verifier(FakeCore("dev"), allow_dev_core=True, dev_public_key="not base64!")
    with pytest.raises(ValueError, match="32-byte"):
        verifier(FakeCore("dev"), allow_dev_core=True, dev_public_key="AAAA")


def test_unsigned_files_pass_only_where_allowed() -> None:
    unsigned = json.dumps(FIELDS).encode()
    assert verifier(None, allow_unsigned=True).verify(unsigned) == unsigned
    with pytest.raises(LicenceRejectedError):
        verifier(None, allow_unsigned=False).verify(unsigned)
    # A signed file in dev still goes to the core.
    with pytest.raises(LicenceRejectedError) as caught:
        verifier(None, allow_unsigned=True).verify(signed())
    assert caught.value.reason == CORE_MISSING


def test_the_public_image_has_no_core() -> None:
    assert load_core("supportx_licence_not_installed") is None


async def test_the_provider_reads_only_what_the_core_vouched_for(tmp_path: Path) -> None:
    path = tmp_path / "licence.json"
    path.write_bytes(signed())
    provider = LicenceFileProvider(
        path, verifier=verifier(FakeCore()), installation=NoInstallationCheck()
    )
    assert provider.refusal is None
    entitlement = await provider.load(TENANT)
    assert entitlement.edition is not None
    assert entitlement.edition.value == "professional"
    assert entitlement.status(NOW).state is EntitlementState.ACTIVE


async def test_a_refused_licence_is_read_only_and_reloading_a_good_one_restores_it(
    tmp_path: Path,
) -> None:
    path = tmp_path / "licence.json"
    path.write_bytes(signed())
    core = FakeCore(refuse="signature_invalid")
    provider = LicenceFileProvider(
        path, verifier=verifier(core), installation=NoInstallationCheck()
    )
    assert provider.refusal == "signature_invalid"
    status = (await provider.load(TENANT)).status(NOW)
    assert (status.state, status.reason) == (
        EntitlementState.READ_ONLY,
        StateReason.LICENCE_REFUSED,
    )
    core.refuse = None
    provider.reload()
    after: str | None = provider.refusal  # a fresh name: mypy keeps the narrowing above
    assert after is None
    assert (await provider.load(TENANT)).status(NOW).state is EntitlementState.ACTIVE


def test_a_refused_entitlement_survives_the_cache_round_trip() -> None:
    refused = Entitlement.refused_licence()
    again = Entitlement.from_dict(json.loads(json.dumps(refused.to_dict())))
    assert again == refused
    assert again.status(NOW).reason is StateReason.LICENCE_REFUSED


# --- maintenance_until at run time (§13.5; lane C's #833 review, the coordinator's ruling) ------

RELEASE = datetime(2027, 7, 1, tzinfo=UTC)  # the running image's release date


def _provider(path: Path, core: FakeCore) -> LicenceFileProvider:
    return LicenceFileProvider(
        path, verifier=verifier(core), installation=NoInstallationCheck(), release_date=RELEASE
    )


async def test_a_release_past_maintenance_is_read_only_never_locked(tmp_path: Path) -> None:
    path = tmp_path / "licence.json"
    path.write_bytes(signed(maintenance_until="2027-06-30"))
    entitlement = await _provider(path, FakeCore()).load(TENANT)
    status = entitlement.status(NOW)
    assert (status.state, status.reason) == (
        EntitlementState.READ_ONLY,
        StateReason.MAINTENANCE_EXPIRED,
    )
    assert entitlement.has_feature("problem") or entitlement.features  # data stays readable
    # Its last day still covers a release dated that day.
    path.write_bytes(signed(maintenance_until="2027-07-01"))
    assert (await _provider(path, FakeCore()).load(TENANT)).status(NOW).state is (
        EntitlementState.ACTIVE
    )


async def test_breaking_the_licence_to_upgrade_then_restoring_it_is_still_read_only(
    tmp_path: Path,
) -> None:
    """Break the licence, upgrade past maintenance (the hook lets a refused licence through),
    restore the valid one: maintenance_expired, until a renewed licence lifts it, no restart."""
    path = tmp_path / "licence.json"
    core = FakeCore(refuse="signature_invalid")  # the broken licence
    path.write_bytes(signed(maintenance_until="2027-06-30"))
    provider = _provider(path, core)
    assert (await provider.load(TENANT)).status(NOW).reason is StateReason.LICENCE_REFUSED
    core.refuse = None  # the valid licence restored on the new release
    provider.reload()
    assert (await provider.load(TENANT)).status(NOW).reason is StateReason.MAINTENANCE_EXPIRED
    path.write_bytes(signed(maintenance_until="2028-06-30"))  # a renewed licence imported
    provider.reload()
    assert (await provider.load(TENANT)).status(NOW).state is EntitlementState.ACTIVE


async def test_an_unexpected_core_failure_is_a_refusal_never_a_stopped_start(
    tmp_path: Path,
) -> None:
    class Broken(FakeCore):
        def verify(self, raw: bytes, *, dev_public_key: bytes | None = None) -> FakeLicence:
            del raw, dev_public_key
            msg = "panic in the core"
            raise RuntimeError(msg)

    path = tmp_path / "licence.json"
    path.write_bytes(signed())
    provider = _provider(path, Broken())
    assert provider.refusal == "licence_core_error"
    assert (await provider.load(TENANT)).status(NOW).reason is StateReason.LICENCE_REFUSED


def test_maintenance_expired_survives_the_cache_round_trip() -> None:
    from app.modules.licensing.domain.catalogue import Edition  # noqa: PLC0415
    from app.modules.licensing.domain.entitlement import Term  # noqa: PLC0415

    expired = Entitlement.build(
        Edition.PROFESSIONAL, term=Term(starts_at=NOW), maintenance_expired=True
    )
    again = Entitlement.from_dict(json.loads(json.dumps(expired.to_dict())))
    assert again.maintenance_expired
    assert again.status(NOW).reason is StateReason.MAINTENANCE_EXPIRED


def test_the_release_date_is_a_build_constant_never_a_setting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lane C's #833 review: the chart lets an operator set any SUPPORTX_* variable, so the date
    maintenance_until is held against must not be one."""
    from app import build_info  # noqa: PLC0415
    from app.core.config import Settings  # noqa: PLC0415
    from app.modules import licensing  # noqa: PLC0415

    monkeypatch.setenv("SUPPORTX_RELEASE_DATE", "2020-01-01")
    assert not hasattr(Settings(), "release_date")
    assert build_info.release_date() is None  # a source checkout: no build constant
    path = tmp_path / "licence.json"
    path.write_bytes(json.dumps({**FIELDS, "maintenance_until": "2020-06-30"}).encode())
    settings = Settings(entitlement_provider="licence_file", licence_file=path, profile="test")
    provider = licensing.build_provider(settings, database=None)
    assert isinstance(provider, LicenceFileProvider)
    # The env var did not make it read-only; the build constant does.
    assert provider._release_date is None  # noqa: SLF001 - the value the gate uses
    monkeypatch.setattr(build_info, "RELEASE_DATE", "2027-07-01")
    built = licensing.build_provider(settings, database=None)
    assert isinstance(built, LicenceFileProvider)
    assert built._release_date == datetime(2027, 7, 1, tzinfo=UTC)  # noqa: SLF001


async def test_a_release_build_refuses_unsigned_licences_and_dev_cores_whatever_the_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lane C's #833 review: `app.profile: dev` is an operator's chart value. In a release build
    an unsigned licence is refused and a dev core is never used, in every profile."""
    from app import build_info  # noqa: PLC0415
    from app.core.config import Settings  # noqa: PLC0415
    from app.modules import licensing  # noqa: PLC0415

    path = tmp_path / "licence.json"
    path.write_bytes(json.dumps(FIELDS).encode())  # unsigned, any edition, no expiry
    settings = Settings(
        entitlement_provider="licence_file",
        licence_file=path,
        profile="dev",
        licence_allow_dev_core=True,
    )
    dev_build = licensing.build_provider(settings, database=None)
    assert isinstance(dev_build, LicenceFileProvider)
    assert dev_build.refusal is None  # a source checkout: the dev path is open
    monkeypatch.setattr(build_info, "RELEASE_DATE", "2027-07-01")
    release = licensing.build_provider(settings, database=None)
    assert isinstance(release, LicenceFileProvider)
    # Unsigned, so only the core may vouch, and it refuses: with no core in the image (public CI)
    # `licence_core_missing`; with the real release wheel (the `licence core` job) its own
    # `licence_unsigned`. Either way the installation is read-only.
    assert release.refusal in {"licence_core_missing", "licence_unsigned"}
    if os.environ.get("SUPPORTX_LICENCE_CORE_REQUIRED") == "1":
        # The `licence core` job: the real core itself must have answered (lane C, #840).
        assert release.refusal == "licence_unsigned"
    status = (await release.load(TENANT)).status(NOW)
    assert (status.state, status.reason) == (
        EntitlementState.READ_ONLY,
        StateReason.LICENCE_REFUSED,
    )


# --- LICENCE_FILE_REQUIRED (WP-014c's release blocker, ADR-057) -------------------------------


def _required(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import build_info  # noqa: PLC0415

    monkeypatch.setattr(build_info, "LICENCE_FILE_REQUIRED", True)
    monkeypatch.setattr(build_info, "RELEASE_DATE", "2027-07-01")


def test_an_onprem_build_reads_its_licence_file_whatever_the_provider_setting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An operator's provider=subscription never reaches plan rows they could write themselves."""
    import structlog  # noqa: PLC0415

    from app.core.config import Settings  # noqa: PLC0415
    from app.modules import licensing  # noqa: PLC0415

    _required(monkeypatch)

    def never(*_args: object, **_kwargs: object) -> None:
        msg = "an on-prem build must never read subscription plan rows"
        raise AssertionError(msg)

    monkeypatch.setattr(licensing, "SubscriptionProvider", never)
    path = tmp_path / "licence.json"
    path.write_bytes(signed())
    settings = Settings(entitlement_provider="subscription", licence_file=path, profile="test")
    with structlog.testing.capture_logs() as logs:
        provider = licensing.build_provider(settings, database=object())  # type: ignore[arg-type]  # never used
    assert isinstance(provider, LicenceFileProvider)
    ignored = [e for e in logs if e["event"] == "entitlement_provider_ignored"]
    assert [(e["configured"], e["used"]) for e in ignored] == [("subscription", "licence_file")]


async def test_an_onprem_build_with_no_licence_file_is_read_only_never_stopped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D-212: no file at the chart's path → licence_unreadable → read-only, the start goes on."""
    from app.core.config import Settings  # noqa: PLC0415
    from app.modules import licensing  # noqa: PLC0415

    _required(monkeypatch)
    monkeypatch.setattr(licensing, "DEFAULT_LICENCE_FILE", Path("/nonexistent/licence.json"))
    provider = licensing.build_provider(Settings(profile="test"), database=None)
    assert isinstance(provider, LicenceFileProvider)
    assert provider.refusal == "licence_unreadable"
    status = (await provider.load(TENANT)).status(NOW)
    assert (status.state, status.reason) == (
        EntitlementState.READ_ONLY,
        StateReason.LICENCE_REFUSED,
    )


def test_an_onprem_build_never_takes_the_dev_paths_even_with_a_dev_profile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The coordinator: is_dev_build() is False with the flag, so an unsigned file is refused
    and a dev core is never used, whatever the profile and settings say."""
    from app import build_info  # noqa: PLC0415
    from app.core.config import Settings  # noqa: PLC0415
    from app.modules import licensing  # noqa: PLC0415

    monkeypatch.setattr(build_info, "LICENCE_FILE_REQUIRED", True)
    monkeypatch.setattr(build_info, "RELEASE_DATE", None)  # even without a date (lane C)
    assert not build_info.is_dev_build()
    path = tmp_path / "licence.json"
    path.write_bytes(json.dumps(FIELDS).encode())  # unsigned
    settings = Settings(
        entitlement_provider="licence_file",
        licence_file=path,
        profile="dev",
        licence_allow_dev_core=True,
    )
    provider = licensing.build_provider(settings, database=None)
    assert isinstance(provider, LicenceFileProvider)
    assert provider.refusal in {"licence_core_missing", "licence_unsigned"}


# --- plans_assignable (the installer's CI rehearsal plan, #908) ---------------------------------


@pytest.mark.parametrize(
    ("release_date", "file_required", "provider", "expected"),
    [
        (None, False, "subscription", True),  # a source checkout or dev image reading plans
        (None, False, "licence_file", False),  # a dev build reading its licence file
        ("2027-07-01", False, "subscription", False),  # a release image (SaaS), even with plans
        (None, True, "subscription", False),  # an on-prem build without a date
        ("2027-07-01", True, "subscription", False),  # the real on-prem release image
    ],
)
def test_plans_are_assignable_only_in_a_dev_build_reading_plans(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    release_date: str | None,
    file_required: bool,
    provider: Literal["subscription", "licence_file"],
    expected: bool,
) -> None:
    from app import build_info  # noqa: PLC0415
    from app.core.config import Settings  # noqa: PLC0415
    from app.modules import licensing  # noqa: PLC0415

    # The real build constants, not a patched is_dev_build: the function reads them as shipped.
    monkeypatch.setattr(build_info, "RELEASE_DATE", release_date)
    monkeypatch.setattr(build_info, "LICENCE_FILE_REQUIRED", file_required)
    path = tmp_path / "licence.json"
    path.write_text("{}")
    settings = Settings(entitlement_provider=provider, licence_file=path, profile="test")
    assert licensing.plans_assignable(settings) is expected


# --- an imported licence with no file mounted, at start (the after-Monday item, 12-13) -------


class FakeStored:
    """StoredBinding's `current`, as the licence worker left it (its decision is not read here)."""

    def __init__(self, document: bytes | None, *, fails: bool = False) -> None:
        self.document, self.fails, self.reads = document, fails, 0

    async def current(self, now: datetime) -> Any:  # noqa: ANN401 - a Current-shaped stand-in
        del now
        self.reads += 1
        if self.fails:
            msg = "database away"
            raise ConnectionError(msg)
        return SimpleNamespace(
            document=self.document, document_sha256="sha" if self.document else None
        )


def _imported(tmp_path: Path, stored: FakeStored) -> LicenceFileProvider:
    return LicenceFileProvider(
        tmp_path / "not-mounted.json",  # the file is absent: the licence went into the database
        verifier=verifier(FakeCore()),
        installation=NoInstallationCheck(),
        binding=stored,  # type: ignore[arg-type]  # StoredBinding's one method, faked
    )


async def test_an_imported_licence_with_no_file_is_not_refused_at_start(tmp_path: Path) -> None:
    provider = _imported(tmp_path, FakeStored(signed()))
    assert provider.refusal == "licence_unreadable"  # the file alone, before the start's prime
    await provider.prime()
    after: str | None = provider.refusal  # a fresh name: mypy keeps the narrowing above
    assert after is None  # the start logs nothing; /ready and the system log neither
    assert provider.document is not None  # the imported licence, verified by the core


async def test_no_file_and_nothing_imported_stays_refused(tmp_path: Path) -> None:
    provider = _imported(tmp_path, FakeStored(None))
    await provider.prime()
    assert provider.refusal == "licence_unreadable"  # truly unlicensed: read-only, and said so


async def test_a_failed_stored_read_at_start_changes_nothing_and_never_stops_it(
    tmp_path: Path,
) -> None:
    stored = FakeStored(signed(), fails=True)
    provider = _imported(tmp_path, stored)
    await provider.prime()  # no exception (D-212)
    assert stored.reads == 1
    assert provider.refusal == "licence_unreadable"  # the file's answer stands; load tries again


@pytest.mark.parametrize(("stored", "logged"), [(signed(), 0), (None, 1)])
async def test_the_start_logs_a_refusal_only_after_the_stored_licence_is_applied(
    tmp_path: Path, stored: bytes | None, logged: int
) -> None:
    # The start's prime runs before the system module reads the refusal (it starts after
    # licensing): an imported licence logs nothing and leaves no system log entry.
    service = EntitlementService(_imported(tmp_path, FakeStored(stored)))
    with structlog.testing.capture_logs() as logs:
        await licensing_module._prime(service)  # noqa: SLF001 - the start's own step
    refused = [e for e in logs if e["event"] == "licence_refused"]
    assert len(refused) == logged
    assert all(e["reason"] == "licence_unreadable" for e in refused)


def test_licensing_starts_before_the_system_module() -> None:
    # The fix above depends on this order (lane C's #929 review): licensing's start primes the
    # stored licence, then system's start reads `licence_refusal()` and writes the per-tenant
    # `system.licence_refused` log entry. Modules start in name order (discover_modules); a
    # rename that put system first would bring back that entry on every licensed restart.
    names = [spec.name for spec in discover_modules()]
    assert names.index("licensing") < names.index("system")
    started = {spec.name for spec in discover_modules() if spec.on_startup}
    assert {"licensing", "system"} <= started
