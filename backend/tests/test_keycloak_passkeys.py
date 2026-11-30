"""Passkeys and security keys in the realm (WP-057 S6a, REQ-SEC-023): the identity step's part.

The fake Keycloak starts from lane C's step-0 capture on 26.8.1 (tests/fixtures/keycloak). The
step switches on what SupportX relies on, changes nothing on a second run, puts back what someone
switched off, never weakens a stronger choice, and leaves every other flow step alone.
"""

import copy
import json
from pathlib import Path
from typing import Any

import httpx

from tooling.keycloak_identity import (
    AMR_MAPPER,
    APP_CLIENTS,
    PASSWORDLESS_POLICY,
    WEBAUTHN_ACTIONS,
    WEBAUTHN_STEP,
    _enable_webauthn_step,
    _ensure_amr_claim,
    _ensure_passwordless_policy,
    _ensure_webauthn_actions,
)

CAPTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "keycloak" / "s6a-26.8.1-capture.json").read_text()
)
REALM = "/admin/realms/supportx"


class Keycloak:
    """The realm's actions, browser flow, policy and app clients' mappers; every write kept."""

    def __init__(self) -> None:
        self.actions = {a["alias"]: copy.deepcopy(a) for a in CAPTURE["required_actions"]}
        self.executions = copy.deepcopy(CAPTURE["browser_executions"])
        self.realm: dict[str, Any] = {
            "realm": "supportx",
            **copy.deepcopy(CAPTURE["webauthn_policy"]),
        }
        self.mappers: dict[str, list[dict[str, Any]]] = {f"id-{c}": [] for c in APP_CLIENTS}
        self.writes: list[tuple[str, str, Any]] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        body = json.loads(request.content) if request.content else None
        if method != "GET":
            self.writes.append((method, path, body))
        actions = f"{REALM}/authentication/required-actions/"
        if path == REALM:
            return self._realm(method, body)
        if path.startswith(actions):
            return self._action(path.removeprefix(actions), method, body)
        if path == f"{REALM}/authentication/flows/browser/executions":
            return self._flow(method, body)
        if path == f"{REALM}/clients":
            wanted = request.url.params["clientId"]
            return httpx.Response(200, json=[{"id": f"id-{wanted}", "clientId": wanted}])
        return self._mappers(path.removeprefix(f"{REALM}/clients/").split("/")[0], method, body)

    def _realm(self, method: str, body: Any) -> httpx.Response:  # noqa: ANN401 - JSON
        if method == "PUT":
            self.realm.update(body)
            return httpx.Response(204)
        return httpx.Response(200, json=self.realm)

    def _action(self, alias: str, method: str, body: Any) -> httpx.Response:  # noqa: ANN401 - JSON
        if alias not in self.actions:
            return httpx.Response(404)
        if method == "PUT":
            self.actions[alias] = body
            return httpx.Response(204)
        return httpx.Response(200, json=self.actions[alias])

    def _flow(self, method: str, body: Any) -> httpx.Response:  # noqa: ANN401 - JSON
        if method == "PUT":
            step = next(e for e in self.executions if e["id"] == body["id"])
            step["requirement"] = body["requirement"]
            return httpx.Response(204)
        return httpx.Response(200, json=self.executions)

    def _mappers(self, internal: str, method: str, body: Any) -> httpx.Response:  # noqa: ANN401 - JSON
        found = self.mappers[internal]
        if method == "POST":
            found.append({**body, "id": f"m-{internal}"})
            return httpx.Response(201)
        if method == "PUT":
            found[0] = body
            return httpx.Response(204)
        return httpx.Response(200, json=found)

    def step(self, provider: str) -> dict[str, Any]:
        return next(e for e in self.executions if e.get("providerId") == provider)


async def _run(kc: Keycloak) -> list[str]:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(kc.handle), base_url="http://kc"
    ) as client:
        changes: list[str] = []
        for step in (
            _ensure_webauthn_actions,
            _enable_webauthn_step,
            _ensure_passwordless_policy,
            _ensure_amr_claim,
        ):
            changes += await step(client, {}, "supportx")
        return changes


async def test_a_fresh_26_8_1_realm_gets_everything_once() -> None:
    kc = Keycloak()
    before = {e["id"]: e["requirement"] for e in kc.executions}
    changes = await _run(kc)
    assert "security keys offered as a second step" in changes
    assert "passkey policy: discoverable, user-verified, no attestation" in changes
    assert kc.step(WEBAUTHN_STEP)["requirement"] == "ALTERNATIVE"
    assert all(kc.realm[key] == value for key, value in PASSWORDLESS_POLICY.items())
    for mappers in kc.mappers.values():
        (mapper,) = mappers
        assert mapper["protocolMapper"] == "oidc-amr-mapper"
        assert mapper["config"]["id.token.claim"] == "true"
        assert mapper["config"]["access.token.claim"] == "false"
        assert mapper["config"]["userinfo.token.claim"] == "false"
    # Nothing else in the flow moved: the code generator, recovery codes, the password form.
    after = {e["id"]: e["requirement"] for e in kc.executions}
    moved = {i for i in before if before[i] != after[i]}
    assert moved == {kc.step(WEBAUTHN_STEP)["id"]}
    # The registration actions were already on in 26.8.1: not written.
    assert not [w for w in kc.writes if "required-actions" in w[1]]
    kc.writes.clear()
    assert await _run(kc) == []  # idempotent
    assert kc.writes == []


async def test_what_someone_switched_off_is_put_back() -> None:
    kc = Keycloak()
    await _run(kc)
    kc.actions[WEBAUTHN_ACTIONS[1]]["enabled"] = False
    kc.step(WEBAUTHN_STEP)["requirement"] = "DISABLED"
    kc.realm["webAuthnPolicyPasswordlessUserVerificationRequirement"] = "discouraged"
    kc.mappers["id-supportx-portal"][0]["config"] = {
        **AMR_MAPPER["config"],
        "userinfo.token.claim": "true",
    }
    changes = await _run(kc)
    assert f"{WEBAUTHN_ACTIONS[1]}: enabled" in changes
    assert "security keys offered as a second step" in changes
    assert "supportx-portal: authentication methods claim set back" in changes
    assert kc.actions[WEBAUTHN_ACTIONS[1]]["enabled"] is True
    assert kc.realm["webAuthnPolicyPasswordlessUserVerificationRequirement"] == "required"
    assert kc.mappers["id-supportx-portal"][0]["config"] == AMR_MAPPER["config"]


async def test_a_stronger_choice_is_kept_and_only_the_policy_keys_are_written() -> None:
    kc = Keycloak()
    kc.step(WEBAUTHN_STEP)["requirement"] = "REQUIRED"  # an operator requires security keys
    await _run(kc)
    assert kc.step(WEBAUTHN_STEP)["requirement"] == "REQUIRED"  # never weakened
    (policy,) = [w for w in kc.writes if w[1] == REALM]
    assert set(policy[2]) == set(PASSWORDLESS_POLICY)  # the realm PUT carries nothing else


async def test_a_keycloak_without_the_actions_or_flow_is_left_alone() -> None:
    kc = Keycloak()
    kc.actions.clear()
    kc.executions = [e for e in kc.executions if e.get("providerId") != WEBAUTHN_STEP]
    changes = await _run(kc)
    assert not [c for c in changes if "enabled" in c or "second step" in c]
