"""D-220: what the security overview is told about the loaded virus signatures."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.shared.files.infra.scanner import FakeScanner, NoScanner, ScannerVersion, Verdict
from app.shared.files.service import signatures
from app.shared.files.service.core import FileServices
from app.shared.files.service.signatures import SignatureState, signature_status

BUILT = datetime(2026, 12, 1, 6, 26, tzinfo=UTC)


def _services(scanner: object) -> FileServices:
    return FileServices(
        storage=None,
        keyring=None,
        scanner=scanner,  # type: ignore[arg-type]  # each stand-in speaks the Scanner protocol
        signature_max_age=timedelta(days=7),
        signature_critical_age=timedelta(days=14),
    )


class _NoDate:
    """clamd that answers VERSION without a date: nothing to judge the age by."""

    available = True

    async def scan(self, data: AsyncIterator[bytes]) -> Verdict:
        del data
        return Verdict(infected=False)

    async def version(self) -> ScannerVersion:
        return ScannerVersion("1.5.4", 28207, None)


class _Slow(_NoDate):
    async def version(self) -> ScannerVersion:
        await asyncio.sleep(30)
        return ScannerVersion("1.5.4", 1, BUILT)


@pytest.fixture(autouse=True)
def _fresh_cache() -> None:
    signatures.forget()


async def test_loaded_signatures_give_their_version_and_build_date() -> None:
    found = await signature_status(_services(FakeScanner(signature_date=BUILT)))
    assert (found.state, found.version, found.built_at) == (SignatureState.LOADED, 27800, BUILT)
    assert (found.warn_days, found.critical_days) == (7, 14)


async def test_no_scanner_or_none_answering_is_one_state_never_an_error() -> None:
    """Before the first load clamd is not even listening: the same as down, from here."""
    for scanner in (NoScanner(), FakeScanner(down=True)):
        signatures.forget()
        found = await signature_status(_services(scanner))
        assert (found.state, found.version, found.built_at) == (
            SignatureState.NOT_ANSWERING,
            None,
            None,
        )


async def test_an_answer_without_a_date_is_unknown_never_fresh() -> None:
    found = await signature_status(_services(_NoDate()))
    assert (found.state, found.version, found.built_at) == (SignatureState.UNKNOWN, 28207, None)


async def test_a_slow_scanner_is_given_up_on_quickly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(signatures, "ASK_TIMEOUT_SECONDS", 0.05)
    found = await signature_status(_services(_Slow()))
    assert found.state is SignatureState.NOT_ANSWERING


class _Broken(_NoDate):
    async def version(self) -> ScannerVersion:
        msg = "an unexpected failure"
        raise RuntimeError(msg)


async def test_any_failure_reads_as_not_answering_never_an_error() -> None:
    """Lane B (#897): the overview never breaks on its scanner, whatever goes wrong."""
    found = await signature_status(_services(_Broken()))
    assert found.state is SignatureState.NOT_ANSWERING


async def test_the_answer_is_kept_for_a_minute() -> None:
    """Opening the overview again does not ask clamd again (lane B's condition 1)."""
    scanner = FakeScanner(signature_date=BUILT)
    services = _services(scanner)
    first = await signature_status(services)
    scanner.down = True  # a later outage is seen only once the minute is up
    assert await signature_status(services) == first
    signatures.forget()
    assert (await signature_status(services)).state is SignatureState.NOT_ANSWERING


def test_the_warning_age_must_be_below_the_critical_one() -> None:
    """D-220 (lane B): a critical age at or under the warning one would silence the warning."""
    with pytest.raises(ValidationError, match="FILES_SIGNATURE_MAX_AGE_DAYS"):
        Settings(files_signature_max_age_days=14, files_signature_critical_age_days=14)
    assert Settings(files_signature_max_age_days=3, files_signature_critical_age_days=4)
