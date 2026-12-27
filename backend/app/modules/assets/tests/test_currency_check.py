"""D-253's upgrade check as a command: it reports and never fails the upgrade (no database here)."""

import asyncio
import uuid

import pytest

from app.core.config import Settings
from app.core.database import Database
from app.modules.assets import currency_check
from app.modules.assets.currency_check import Foreign, TenantFindings


class _Database:
    """Stands in for the app's database: only disposal is watched."""

    def __init__(self) -> None:
        self.disposed = False

    async def dispose(self) -> None:
        self.disposed = True


def _settings(monkeypatch: pytest.MonkeyPatch, database: _Database | None) -> None:
    monkeypatch.setattr(Settings, "load", staticmethod(lambda **_: object()))
    monkeypatch.setattr(Database, "from_settings", staticmethod(lambda _settings: database))


def test_no_database_reads_nothing_and_exits_0(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _settings(monkeypatch, None)
    assert asyncio.run(currency_check.main()) == 0
    assert "no database configured" in capsys.readouterr().out


def test_a_read_that_fails_still_exits_0_and_closes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _Database()
    _settings(monkeypatch, database)

    async def unreachable(_database: object) -> list[TenantFindings]:
        raise ConnectionRefusedError

    monkeypatch.setattr(currency_check, "check", unreachable)
    assert asyncio.run(currency_check.main()) == 0
    out = capsys.readouterr().out
    assert "could not read (ConnectionRefusedError); nothing was changed" in out
    assert database.disposed


def test_the_report_is_printed_tenant_by_tenant(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    database = _Database()
    _settings(monkeypatch, database)
    tenant = uuid.uuid4()
    found = [
        TenantFindings(tenant, "PKR", (Foreign("asset", "AST-1 Laptop", "USD"),)),
        TenantFindings(uuid.uuid4(), "USD", ()),  # nothing to say: no heading
    ]

    async def fixed(_database: object) -> list[TenantFindings]:
        return found

    monkeypatch.setattr(currency_check, "check", fixed)
    assert asyncio.run(currency_check.main()) == 0
    assert capsys.readouterr().out.splitlines() == [
        f"tenant {tenant} (base PKR): 1 asset(s) and 0 product(s) in another currency",
        "  asset AST-1 Laptop: USD",
        (
            "D-253 check: 1 record(s) priced in another currency than their tenant's base"
            " (nothing was changed)."
        ),
    ]
    assert database.disposed
