"""`python -m workers.first_tenant`: refusals, the one JSON line, the password only when set."""

import json
import string
import uuid
from typing import Any

import pytest

from app.core.config import Settings
from app.core.database import Database
from app.core.errors import Conflict
from app.modules import licensing
from app.modules.identity_access import KeycloakAdmin
from app.modules.identity_access.service.first_admin import FirstAdmin, one_time_password
from workers import first_tenant as worker

TENANT = uuid.uuid4()


def test_the_one_time_password_has_every_class_and_never_repeats() -> None:
    seen = {one_time_password() for _ in range(200)}
    assert len(seen) == 200
    for password in seen:
        assert len(password) == 20
        assert any(c in string.ascii_uppercase for c in password)
        assert any(c in string.ascii_lowercase for c in password)
        assert any(c in string.digits for c in password)
        assert any(c in "-_.!@#" for c in password)


class _Session:
    async def __aenter__(self) -> object:
        return object()

    async def __aexit__(self, *exc: object) -> None:
        return None


class _Database:
    def tenant_session(self, _context: object) -> _Session:
        return _Session()

    async def dispose(self) -> None:
        return None


class _Admin:
    async def close(self) -> None:
        return None


@pytest.fixture
def wired(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:  # noqa: C901 - one fake per port
    seen: dict[str, Any] = {"result": FirstAdmin("created", "created", uuid.uuid4(), "Pw-once-1")}
    settings = Settings.model_construct(
        migration_database_url=__import__("pydantic").SecretStr("postgresql://m@db/x")
    )
    monkeypatch.setattr(Settings, "load", classmethod(lambda _c, **_k: settings))
    monkeypatch.setattr(worker, "configure_logging", lambda _s: None)
    monkeypatch.setattr(KeycloakAdmin, "from_settings", classmethod(lambda _c, _s: _Admin()))
    monkeypatch.setattr(Database, "from_settings", staticmethod(lambda _s: _Database()))

    async def ensure(_url: str, name: str, slug: str, **_: object) -> tuple[uuid.UUID, bool]:
        seen["tenant"] = (name, slug)
        return TENANT, True

    async def provisioned(_session: object) -> None:
        seen["provisioned"] = True

    async def bootstrap(_session: object, _admin: object, **kwargs: Any) -> FirstAdmin:  # noqa: ANN401
        seen["kwargs"] = kwargs
        if isinstance(seen["result"], Exception):
            raise seen["result"]
        result: FirstAdmin = seen["result"]
        return result

    async def started(*_: object) -> Any:  # noqa: ANN401 - the stop callable
        async def stop() -> None:
            seen["stopped"] = True

        return stop

    monkeypatch.setattr(worker, "start_worker_service", started)

    async def find(_url: str, _slug: str) -> uuid.UUID | None:
        found: uuid.UUID | None = seen.get("existing")
        return found

    class _Status:
        def __init__(self, ok: bool) -> None:
            self.allows_writes = ok

    async def state(_tenant: uuid.UUID) -> Any:  # noqa: ANN401 - Status-shaped
        return _Status(seen.get("writable", True))

    async def left(_session: object, _limit: object) -> int | None:
        value: int | None = seen.get("seats", 5)
        return value

    monkeypatch.setattr(worker, "find_tenant", find)
    monkeypatch.setattr(worker, "writable_state", state)
    monkeypatch.setattr(worker, "remaining", left)
    monkeypatch.setattr(worker, "ensure_tenant", ensure)
    monkeypatch.setattr(worker, "record_tenant_provisioned", provisioned)
    monkeypatch.setattr(worker, "bootstrap_first_admin", bootstrap)

    async def password_step(_session: object, _admin: object, done: FirstAdmin) -> FirstAdmin:
        seen["password_step"] = True
        return done

    monkeypatch.setattr(worker, "set_first_admin_password", password_step)
    return seen


async def test_a_first_run_answers_once_with_the_password(
    wired: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    code = await worker.main(
        "Bank",
        "bank",
        "bank.example",
        " IT.Admin@Bank.Example\n",
        first="Aisha",
        last="Khan",
        reset=False,
    )
    assert code == 0
    body = json.loads(capsys.readouterr().out)
    assert body == {"answer": worker.ANSWER_KIND, "tenant": "created", "tenant_id": str(TENANT),
                    "organization": "created",
                    "admin": "created", "one_time_password": "Pw-once-1"}  # fmt: skip
    assert wired["kwargs"]["email"] == "it.admin@bank.example"
    assert (wired["kwargs"]["first_name"], wired["kwargs"]["last_name"]) == ("Aisha", "Khan")
    assert wired["provisioned"] is True
    assert wired["stopped"] is True  # the entitlement service is stopped again


async def test_no_password_field_when_none_was_set(
    wired: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    wired["result"] = FirstAdmin("unchanged", "unchanged", uuid.uuid4(), None)
    assert (
        await worker.main(
            "Bank",
            "bank",
            "bank.example",
            "a@bank.example",
            first="Aisha",
            last="Khan",
            reset=False,
        )
        == 0
    )
    assert "one_time_password" not in json.loads(capsys.readouterr().out)


@pytest.mark.parametrize(
    ("slug", "domain", "email", "code"),
    [
        ("Bank!", "bank.example", "a@bank.example", "invalid_arguments"),
        ("bank", "bank.example", "not an email", "invalid_arguments"),
        ("bank", "other.example", "a@bank.example", "domain_not_the_admins"),
    ],
)
async def test_refusals_change_nothing(
    wired: dict[str, Any], capsys: pytest.CaptureFixture[str], slug: str, domain: str,
    email: str, code: str,
) -> None:  # fmt: skip
    assert (
        await worker.main("Bank", slug, domain, email, first="Aisha", last="Khan", reset=False) == 1
    )
    assert json.loads(capsys.readouterr().out) == {"answer": worker.ANSWER_KIND, "error": code}
    assert "tenant" not in wired


async def test_a_refusal_from_the_app_is_its_code(
    wired: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    wired["result"] = Conflict(code="licence_read_only")
    assert (
        await worker.main(
            "Bank",
            "bank",
            "bank.example",
            "a@bank.example",
            first="Aisha",
            last="Khan",
            reset=False,
        )
        == 1
    )
    assert json.loads(capsys.readouterr().out) == {
        "answer": worker.ANSWER_KIND,
        "error": "licence_read_only",
    }


@pytest.mark.parametrize(("first", "last"), [("", "Khan"), ("Aisha", " "), ("A" * 101, "Khan"),
                                             ("Ai\nsha", "Khan")])  # fmt: skip
async def test_the_admins_name_is_required_and_checked(
    wired: dict[str, Any], capsys: pytest.CaptureFixture[str], first: str, last: str
) -> None:
    """Keycloak's profile requires both names: without them its first screen was a form."""
    code = await worker.main("Bank", "bank", "bank.example", "a@bank.example", first=first,
                             last=last, reset=False)  # fmt: skip
    assert code == 1
    assert json.loads(capsys.readouterr().out) == {
        "answer": worker.ANSWER_KIND,
        "error": "invalid_admin_name",
    }
    assert "tenant" not in wired


@pytest.mark.parametrize(
    ("writable", "seats", "code"),
    [(False, 5, "licence_not_active"), (True, 0, "licence_no_technician_seats")],
)
async def test_without_a_licence_in_force_nothing_is_written(
    wired: dict[str, Any], capsys: pytest.CaptureFixture[str], writable: bool, seats: int,
    code: str,
) -> None:  # fmt: skip
    """Trial 10: checked first, through the entitlement interface, before any write."""
    wired.update(writable=writable, seats=seats)
    assert await worker.main("Bank", "bank", "bank.example", "a@bank.example", first="Aisha",
                             last="Khan", reset=False) == 1  # fmt: skip
    assert json.loads(capsys.readouterr().out) == {"answer": worker.ANSWER_KIND, "error": code}
    assert "tenant" not in wired  # no tenant row
    assert "kwargs" not in wired  # no admin


async def test_an_existing_tenant_needs_no_new_seat(
    wired: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    """A re-run or a reset: its admin already holds a seat."""
    wired.update(existing=TENANT, seats=0)
    assert await worker.main("Bank", "bank", "bank.example", "a@bank.example", first="Aisha",
                             last="Khan", reset=True) == 0  # fmt: skip
    capsys.readouterr()


async def test_the_rehearsal_plan_is_refused_outside_a_dev_build_reading_plans(
    wired: dict[str, Any], capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(licensing, "is_dev_build", lambda: False)  # a release image
    assert await worker.main("Bank", "bank", "bank.example", "a@bank.example", first="Aisha",
                             last="Khan", reset=False, rehearsal=True) == 1  # fmt: skip
    assert json.loads(capsys.readouterr().out) == {
        "answer": worker.ANSWER_KIND,
        "error": "rehearsal_plan_refused",
    }
    assert "tenant" not in wired  # refused before any write
    assert "kwargs" not in wired
