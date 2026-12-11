"""`python -m workers.licence_activation`: its answers are JSON codes, never a traceback (S2b-2)."""

import json

import pytest

from app.core import database
from workers import licence_activation


async def test_an_unknown_command_is_a_code_and_exit_2(capsys: pytest.CaptureFixture[str]) -> None:
    assert await licence_activation.main("import") == 2  # `import` arrives with S2b-3
    assert json.loads(capsys.readouterr().out) == {"error": "unknown_command"}


async def test_outside_a_cluster_it_refuses_with_a_code(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No service account here: `not_in_cluster`, exit 1, no key made."""

    class Session:
        async def __aenter__(self) -> object:
            return object()

        async def __aexit__(self, *_: object) -> None:
            return None

    class FakeDatabase:
        def platform_session(self) -> Session:
            return Session()

        async def dispose(self) -> None:
            return None

    monkeypatch.setattr(database.Database, "from_settings", staticmethod(lambda _s: FakeDatabase()))
    monkeypatch.delenv("KUBERNETES_SERVICE_HOST", raising=False)
    assert await licence_activation.main("init") == 1
    # stdout is the answer alone (logs go to stderr): what the installer parses.
    assert json.loads(capsys.readouterr().out) == {"error": "not_in_cluster"}
