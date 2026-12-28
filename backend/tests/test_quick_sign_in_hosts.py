"""D-242: the dev quick sign-in on each demo tenant's own host (no database, no Keycloak).

The security owner's conditions, checked through the real routes and gate: a fixed host → tenant
allow-list, a persona only on its own tenant's host, the same loopback gate for bank.localhost,
each host listing only its own tenant's personas, and the bank offered only with its own secrets.
The tenant lookup and the AuthService are stand-ins; tests/db/test_quick_sign_in.py covers the
real sign-in path.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from app.core.config import Settings
from app.core.errors import ServiceUnavailable, install_error_handlers
from app.modules.identity_access.bff import quick as quick_bff
from app.modules.identity_access.domain.quick_sign_in import Persona
from app.modules.organization.service.hosts import HostTenant
from conftest import make_settings

SHOWCASE_ID = uuid.UUID("01900000-0000-7000-8000-00000005ca5e")
BANK_ID = uuid.UUID("01900000-0000-7000-8000-0000000ba4c0")
# Any: they are unpacked into _client's **settings beside its typed keywords.
SHOWCASE_ON: dict[str, Any] = {
    "dev_quick_sign_in": True,
    "showcase_password": "Showcase-Dev-2026!",
    "showcase_totp_key": "s" * 40,
}
BANK_ON: dict[str, Any] = {"bank_password": "Northwind-Dev-2026!", "bank_totp_key": "b" * 40}
PERSONAS = "/api/v1/auth/dev/personas"
SIGN_IN = "/api/v1/auth/dev/sign-in"


@dataclass
class FakeAuth:
    """Records the sign-in it is asked for, then stops it (the real path needs Keycloak)."""

    settings: Settings
    asked: list[tuple[str, uuid.UUID, str | None]] = field(default_factory=list)

    def origin(self, app: str) -> str:
        return "http://localhost:5173" if app == "console" else "http://localhost:5174"

    async def quick_sign_in(self, who: Persona, tenant_id: uuid.UUID, origin: str | None) -> Any:  # noqa: ANN401 - never returns: the stand-in stops here
        self.asked.append((who.code, tenant_id, origin))
        raise ServiceUnavailable(code="stopped_by_test")


async def _tenant_for_slug(database: object, slug: str) -> HostTenant | None:
    del database
    found = {"showcase": SHOWCASE_ID, "bank": BANK_ID}.get(slug)
    return None if found is None else HostTenant(found, slug)


async def _switched_on(database: object, settings: Settings, tenant_id: uuid.UUID) -> bool:
    del database, settings, tenant_id
    return True  # these tests are about hosts; tests/db/test_quick_sign_in.py tests the switch


@asynccontextmanager
async def _client(
    monkeypatch: pytest.MonkeyPatch,
    host: str,
    *,
    client: str = "127.0.0.1",
    **settings: Any,  # noqa: ANN401 - pydantic validates the values
) -> AsyncIterator[tuple[httpx.AsyncClient, FakeAuth]]:
    monkeypatch.setattr(quick_bff, "tenant_for_slug", _tenant_for_slug)
    monkeypatch.setattr(quick_bff, "switched_on", _switched_on)  # D-245's gate: its DB tests
    app = FastAPI()
    install_error_handlers(app)
    app.include_router(quick_bff.router, prefix="/api/v1")
    auth = FakeAuth(make_settings(profile="dev", **settings))
    app.state.auth = auth
    app.state.db = object()  # never queried: the tenant lookup is the stand-in above
    transport = httpx.ASGITransport(app=app, client=(client, 50000))
    async with httpx.AsyncClient(transport=transport, base_url=f"http://{host}") as http:
        yield http, auth


def _emails(answer: httpx.Response) -> set[str]:
    return {p["email"] for p in answer.json()}


# --- condition 3: each host lists only its own tenant's personas ------------------------------


@pytest.mark.parametrize("host", ["localhost:5173", "showcase.localhost:5174"])
async def test_the_showcase_hosts_list_only_the_showcases_personas(
    monkeypatch: pytest.MonkeyPatch, host: str
) -> None:
    async with _client(monkeypatch, host, **SHOWCASE_ON, **BANK_ON) as (http, _):
        answer = await http.get(PERSONAS)
    assert answer.status_code == 200
    assert _emails(answer)
    assert all(e.endswith("@showcase.test") for e in _emails(answer))
    assert "northwind-bank" not in answer.text


async def test_the_bank_host_lists_only_the_banks_personas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _client(monkeypatch, "bank.localhost:5173", **SHOWCASE_ON, **BANK_ON) as (http, _):
        answer = await http.get(PERSONAS)
    assert answer.status_code == 200
    assert {p["code"] for p in answer.json()} == {
        "bank_technician",
        "bank_requester",
        "bank_buyer",
        "bank_approver",
        "bank_storekeeper",
        "bank_asset_manager",
        "bank_contract_manager",
        "bank_finance",
    }
    assert all(e.endswith("@northwind-bank.test") for e in _emails(answer))
    assert "showcase" not in answer.text


async def test_another_tenants_host_lists_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    async with _client(monkeypatch, "demo.localhost:5173", **SHOWCASE_ON, **BANK_ON) as (http, _):
        assert (await http.get(PERSONAS)).status_code == 404


# --- condition 1: a persona signs in only on its own tenant's host ----------------------------


@pytest.mark.parametrize(
    ("host", "persona"),
    [
        ("localhost:5173", "bank_buyer"),  # a bank persona on the showcase's hosts
        ("showcase.localhost:5173", "bank_finance"),
        ("bank.localhost:5173", "admin"),  # a showcase persona on the bank's host
        ("bank.localhost:5173", "new_starter"),
    ],
)
async def test_a_persona_is_refused_on_another_tenants_host(
    monkeypatch: pytest.MonkeyPatch, host: str, persona: str
) -> None:
    async with _client(monkeypatch, host, **SHOWCASE_ON, **BANK_ON) as (http, auth):
        answer = await http.post(
            SIGN_IN, json={"persona": persona}, headers={"Origin": f"http://{host}"}
        )
    assert answer.status_code == 404
    assert auth.asked == []


async def test_a_bank_persona_signs_in_on_the_bank_host_and_lands_there(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The bank's own tenant for the membership check, and its own host for the landing."""
    host = "bank.localhost:5174"
    async with _client(monkeypatch, host, **SHOWCASE_ON, **BANK_ON) as (http, auth):
        answer = await http.post(
            SIGN_IN, json={"persona": "bank_buyer"}, headers={"Origin": f"http://{host}"}
        )
    assert answer.status_code == 503  # the stand-in stopped it after the gate
    assert auth.asked == [("bank_buyer", BANK_ID, "http://bank.localhost:5173")]


async def test_a_showcase_persona_still_signs_in_on_localhost(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host = "localhost:5173"
    async with _client(monkeypatch, host, **SHOWCASE_ON, **BANK_ON) as (http, auth):
        await http.post(SIGN_IN, json={"persona": "admin"}, headers={"Origin": f"http://{host}"})
    assert auth.asked == [("admin", SHOWCASE_ID, "http://localhost:5173")]


# --- condition 2: bank.localhost goes through the same loopback gate --------------------------


async def test_a_non_loopback_client_on_the_bank_host_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host = "bank.localhost:5173"
    async with _client(monkeypatch, host, client="10.0.0.5", **SHOWCASE_ON, **BANK_ON) as (
        http,
        auth,
    ):
        assert (await http.get(PERSONAS)).status_code == 404
        answer = await http.post(
            SIGN_IN, json={"persona": "bank_buyer"}, headers={"Origin": f"http://{host}"}
        )
    assert answer.status_code == 404
    assert auth.asked == []


@pytest.mark.parametrize(
    "headers",
    [
        {"X-Forwarded-Host": "bank.example.com"},
        {"X-Forwarded-Host": "localhost:5173"},  # another tenant's host: fail closed
        {"X-Forwarded-For": "203.0.113.9"},
        {"Forwarded": 'for="198.51.100.2";proto=http'},
    ],
)
async def test_a_forwarded_header_naming_elsewhere_is_refused_on_the_bank_host(
    monkeypatch: pytest.MonkeyPatch, headers: dict[str, str]
) -> None:
    async with _client(monkeypatch, "bank.localhost:5173", **SHOWCASE_ON, **BANK_ON) as (http, _):
        assert (await http.get(PERSONAS, headers=headers)).status_code == 404


async def test_the_bank_host_answers_nothing_with_the_setting_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with _client(monkeypatch, "bank.localhost:5173", **BANK_ON) as (http, _):
        assert (await http.get(PERSONAS)).status_code == 404


# --- condition 4: the bank only with its own password and key ---------------------------------


@pytest.mark.parametrize(
    "bank",
    [{}, {"bank_password": "Northwind-Dev-2026!"}, {"bank_totp_key": "b" * 40}],
)
async def test_without_both_bank_secrets_the_bank_is_not_offered(
    monkeypatch: pytest.MonkeyPatch, bank: dict[str, str]
) -> None:
    """Never the showcase's key instead: no list, no sign-in on bank.localhost."""
    host = "bank.localhost:5173"
    async with _client(monkeypatch, host, **SHOWCASE_ON, **bank) as (http, auth):
        assert (await http.get(PERSONAS)).status_code == 404
        answer = await http.post(
            SIGN_IN, json={"persona": "bank_buyer"}, headers={"Origin": f"http://{host}"}
        )
    assert answer.status_code == 404
    assert auth.asked == []
    # The showcase is unaffected.
    async with _client(monkeypatch, "localhost:5173", **SHOWCASE_ON, **bank) as (http, _):
        assert (await http.get(PERSONAS)).status_code == 200
