"""Passkeys and security keys in the realm (WP-057 S6a, REQ-SEC-023): the identity step's part.

The fake Keycloak starts from lane C's step-0 capture on 26.8.1 (tests/fixtures/keycloak). The
step switches on what SupportX relies on, changes nothing on a second run, puts back what someone
switched off, never weakens a stronger choice, and leaves every other flow step alone. Lane C's
#653 review: the RP ID is set once and never again (a passkey is bound to it), each step's `amr`
reference is set and put back, and a custom bound browser flow is skipped.
"""

import copy
import json
import logging
from pathlib import Path
from typing import Any

import httpx
import pytest

from tooling import keycloak_identity
from tooling.keycloak_identity import (
    AMR_MAPPER,
    AMR_MAX_AGE_KEY,
    AMR_REFERENCE_KEY,
    AMR_REFERENCES,
    APP_CLIENTS,
    PASSWORDLESS_POLICY,
    RP_ID,
    RP_ID_KEY,
    SSO_MAX_SECONDS,
    WEBAUTHN_ACTIONS,
    WEBAUTHN_STEP,
    RealmSettingIgnoredError,
    _enable_webauthn_step,
    _ensure_amr_claim,
    _ensure_amr_references,
    _ensure_passwordless_policy,
    _ensure_webauthn_actions,
    amr_counts,
    amr_window,
)

CAPTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "keycloak" / "s6a-26.8.1-capture.json").read_text()
)
REALM = "/admin/realms/supportx"
PASSWORDLESS_PREFIX = "webAuthnPolicyPasswordless"


class Keycloak:
    """The realm's actions, browser flow, policy and app clients' mappers; every write kept."""

    def __init__(self) -> None:
        self.actions = {a["alias"]: copy.deepcopy(a) for a in CAPTURE["required_actions"]}
        self.executions = copy.deepcopy(CAPTURE["browser_executions"])
        # The direct-grant flow's steps as 26.8.1 lists them (lane C's spike, 2026-12-01).
        self.direct_executions: list[dict[str, Any]] = [
            {"id": f"dg-{n}", "providerId": p, "configurable": False}
            for n, p in enumerate(
                [
                    "direct-grant-validate-username",
                    "direct-grant-validate-password",
                    None,
                    "conditional-user-configured",
                    "direct-grant-validate-otp",
                ]
            )
        ]
        self.direct_grant = True  # False: a Keycloak without the flow (answers 404)
        self.realm: dict[str, Any] = {
            "realm": "supportx",
            **copy.deepcopy(CAPTURE["webauthn_policy"]),
        }
        self.mappers: dict[str, list[dict[str, Any]]] = {f"id-{c}": [] for c in APP_CLIENTS}
        self.configs: dict[str, dict[str, Any]] = {}  # authenticator configs (amr references)
        self.refuse_configs = False  # a Keycloak that won't configure these steps
        self.ignore_policy = False  # a Keycloak that drops even a whole write of the policy
        self.ignore_actions = False  # a Keycloak that answers 204 to an action write, keeps it
        self.writes: list[tuple[str, str, Any]] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        body = json.loads(request.content) if request.content else None
        if method != "GET":
            self.writes.append((method, path, body))
        if path == REALM:
            return self._realm(method, body)
        if path.startswith(f"{REALM}/authentication/"):
            return self._auth(path.removeprefix(f"{REALM}/authentication/"), method, body)
        if path == f"{REALM}/clients":
            wanted = request.url.params["clientId"]
            return httpx.Response(200, json=[{"id": f"id-{wanted}", "clientId": wanted}])
        return self._mappers(path.removeprefix(f"{REALM}/clients/").split("/")[0], method, body)

    def _auth(self, rest: str, method: str, body: Any) -> httpx.Response:  # noqa: ANN401 - JSON
        flow = self.realm.get("browserFlow", "browser")
        if rest.startswith("required-actions/"):
            return self._action(rest.removeprefix("required-actions/"), method, body)
        if rest == f"flows/{flow}/executions":
            return self._flow(method, body)
        direct = self.realm.get("directGrantFlow", "direct grant")
        if rest == f"flows/{direct}/executions" and self.direct_grant:
            return httpx.Response(200, json=self.direct_executions)
        if rest.startswith("executions/"):
            return self._new_config(rest.split("/")[1], body)
        if rest.startswith("config/"):
            return self._config(rest.removeprefix("config/"), method, body)
        return httpx.Response(404)

    def _realm(self, method: str, body: Any) -> httpx.Response:  # noqa: ANN401 - JSON
        if method == "PUT":
            # As 26.8.1 does (lane C's pair run): the passwordless policy is taken only from a whole
            # representation; a partial PUT of those keys answers 204 and changes nothing.
            group = [k for k in self.realm if k.startswith(PASSWORDLESS_PREFIX)]
            whole = "realm" in body and all(k in body for k in group)
            taken = {
                k: v
                for k, v in body.items()
                if (whole and not self.ignore_policy) or not k.startswith(PASSWORDLESS_PREFIX)
            }
            self.realm.update(taken)
            return httpx.Response(204)
        return httpx.Response(200, json=self.realm)

    def _action(self, alias: str, method: str, body: Any) -> httpx.Response:  # noqa: ANN401 - JSON
        if alias not in self.actions:
            return httpx.Response(404)
        if method == "PUT":
            if not self.ignore_actions:
                self.actions[alias] = body
            return httpx.Response(204)
        return httpx.Response(200, json=self.actions[alias])

    def _flow(self, method: str, body: Any) -> httpx.Response:  # noqa: ANN401 - JSON
        if method == "PUT":
            step = next(e for e in self.executions if e["id"] == body["id"])
            step["requirement"] = body["requirement"]
            return httpx.Response(204)
        return httpx.Response(200, json=self.executions)

    def _new_config(self, step_id: str, body: Any) -> httpx.Response:  # noqa: ANN401 - JSON
        if self.refuse_configs:
            return httpx.Response(400)
        step = next(e for e in self.executions + self.direct_executions if e["id"] == step_id)
        step["authenticationConfig"] = f"c-{step_id}"
        self.configs[f"c-{step_id}"] = {**body, "id": f"c-{step_id}"}
        return httpx.Response(201)

    def _config(self, config_id: str, method: str, body: Any) -> httpx.Response:  # noqa: ANN401 - JSON
        if method == "PUT":
            self.configs[config_id] = body
            return httpx.Response(204)
        return httpx.Response(200, json=self.configs[config_id])

    def reference(self, provider: str) -> str | None:
        config = self.configs.get(str(self.step(provider).get("authenticationConfig")))
        return None if config is None else config["config"].get(AMR_REFERENCE_KEY)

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
        steps = self.executions + self.direct_executions
        return next(e for e in steps if e.get("providerId") == provider)


async def _run(kc: Keycloak) -> list[str]:
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(kc.handle), base_url="http://kc"
    ) as client:
        changes: list[str] = []
        for step in (
            _ensure_webauthn_actions,
            _enable_webauthn_step,
            _ensure_passwordless_policy,
            _ensure_amr_references,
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
    # Security-key registration was already on in 26.8.1: not written. Password-free passkey
    # registration was on too and is switched off (ruling (c): no passkey-only holder while the
    # username form offers no passkey sign-in).
    assert f"{WEBAUTHN_ACTIONS[1]}: disabled" in changes
    assert kc.actions[WEBAUTHN_ACTIONS[0]]["enabled"] is True
    assert kc.actions[WEBAUTHN_ACTIONS[1]]["enabled"] is False
    written = [w[1] for w in kc.writes if "required-actions" in w[1]]
    assert written == [
        f"/admin/realms/supportx/authentication/required-actions/{WEBAUTHN_ACTIONS[1]}"
    ]
    kc.writes.clear()
    assert await _run(kc) == []  # idempotent
    assert kc.writes == []


async def test_what_someone_switched_off_is_put_back() -> None:
    kc = Keycloak()
    await _run(kc)
    kc.actions[WEBAUTHN_ACTIONS[0]]["enabled"] = False
    kc.actions[WEBAUTHN_ACTIONS[1]]["enabled"] = True  # someone switched it on by hand
    kc.step(WEBAUTHN_STEP)["requirement"] = "DISABLED"
    kc.realm["webAuthnPolicyPasswordlessUserVerificationRequirement"] = "discouraged"
    kc.mappers["id-supportx-portal"][0]["config"] = {
        **AMR_MAPPER["config"],
        "userinfo.token.claim": "true",
    }
    changes = await _run(kc)
    assert f"{WEBAUTHN_ACTIONS[0]}: enabled" in changes
    assert f"{WEBAUTHN_ACTIONS[1]}: disabled" in changes
    assert "security keys offered as a second step" in changes
    assert "supportx-portal: authentication methods claim set back" in changes
    assert kc.actions[WEBAUTHN_ACTIONS[0]]["enabled"] is True
    assert kc.actions[WEBAUTHN_ACTIONS[1]]["enabled"] is False
    assert kc.realm["webAuthnPolicyPasswordlessUserVerificationRequirement"] == "required"
    assert kc.mappers["id-supportx-portal"][0]["config"] == AMR_MAPPER["config"]


async def test_a_stronger_choice_is_kept_and_only_the_policy_keys_are_written() -> None:
    kc = Keycloak()
    kc.step(WEBAUTHN_STEP)["requirement"] = "REQUIRED"  # an operator requires security keys
    await _run(kc)
    assert kc.step(WEBAUTHN_STEP)["requirement"] == "REQUIRED"  # never weakened
    (policy,) = [w for w in kc.writes if w[1] == REALM]
    sent, read = policy[2], CAPTURE["webauthn_policy"]
    changed = {k for k in sent if k in read and sent[k] != read[k]}
    assert changed <= set(PASSWORDLESS_POLICY)  # the whole representation, only these changed
    assert sent[RP_ID_KEY] == read[RP_ID_KEY]  # the realm already has one: never changed


async def test_a_keycloak_without_the_actions_or_flow_is_left_alone() -> None:
    kc = Keycloak()
    kc.actions.clear()
    kc.executions = [e for e in kc.executions if e.get("providerId") != WEBAUTHN_STEP]
    changes = await _run(kc)
    assert not [c for c in changes if "enabled" in c or "second step" in c]


async def test_the_rp_id_is_set_once_and_an_operators_value_is_kept_with_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    kc = Keycloak()
    del kc.realm[RP_ID_KEY]  # a realm that has none yet (the fake's whole-write rule allows it)
    await _run(kc)
    assert kc.realm[RP_ID_KEY] == RP_ID  # the first run sets it
    kc.realm[RP_ID_KEY] = "login.example.com"  # an operator's own, with keys bound to it
    kc.writes.clear()
    with caplog.at_level(logging.WARNING, logger="tooling.keycloak_identity"):
        await _run(kc)
    assert kc.realm[RP_ID_KEY] == "login.example.com"  # kept: changing it orphans every passkey
    assert not [w for w in kc.writes if w[1] == REALM]
    assert RP_ID_KEY in caplog.text
    assert "login.example.com" not in caplog.text  # the key name only, never the value


async def test_each_steps_amr_reference_is_set_and_put_back() -> None:
    kc = Keycloak()
    await _run(kc)
    for provider, value in AMR_REFERENCES.items():
        assert kc.reference(provider) == value
    # #659's e2e: a recovery-code sign-in must say it used a second factor.
    assert kc.reference("auth-recovery-authn-code-form") == "otp"
    # Dev quick sign-in: a direct grant with password and code says so (else #658 refused it).
    assert kc.reference("direct-grant-validate-password") == "pwd"
    assert kc.reference("direct-grant-validate-otp") == "otp"
    otp = str(kc.step("auth-otp-form")["authenticationConfig"])
    kc.configs[otp]["config"] = {AMR_REFERENCE_KEY: "pwd", "keep": "me"}
    kc.writes.clear()
    assert await _run(kc) == [
        "auth-otp-form: amr otp set back",
        "auth-otp-form: amr kept for the session",
    ]
    assert kc.configs[otp]["config"] == {
        AMR_REFERENCE_KEY: "otp",
        AMR_MAX_AGE_KEY: str(SSO_MAX_SECONDS),
        "keep": "me",  # any other setting on the step's config is kept
    }
    kc.writes.clear()
    assert await _run(kc) == []
    assert kc.writes == []


async def test_each_step_counts_in_amr_for_the_whole_session() -> None:
    """The amr flake (2026-12-15): Keycloak's maxAge defaulted to 0, so a step counted only in
    the second it finished; a code exchange a second later carried `amr: []`."""
    kc = Keycloak()
    await _run(kc)
    for provider in AMR_REFERENCES:
        config = kc.configs[str(kc.step(provider)["authenticationConfig"])]["config"]
        assert config[AMR_MAX_AGE_KEY] == str(SSO_MAX_SECONDS)
    # Keycloak's rule: with the default 0 a step one second old is gone; with ours it stays.
    finished = 1_765_800_000
    assert amr_counts(finished, finished, 0)
    assert not amr_counts(finished, finished + 1, 0)
    assert amr_counts(finished, finished + 1, SSO_MAX_SECONDS)
    assert amr_counts(finished, finished + SSO_MAX_SECONDS, SSO_MAX_SECONDS)


async def test_a_short_amr_max_age_is_raised_and_a_longer_one_kept() -> None:
    """Realms set up before the fix (no maxAge, or a short one) get the session's at the next
    deploy; a longer one someone set is left."""
    kc = Keycloak()
    await _run(kc)
    otp = str(kc.step("auth-otp-form")["authenticationConfig"])
    code = str(kc.step("auth-recovery-authn-code-form")["authenticationConfig"])
    del kc.configs[otp]["config"][AMR_MAX_AGE_KEY]  # as before the fix
    kc.configs[code]["config"][AMR_MAX_AGE_KEY] = "300"
    pwd = str(kc.step("auth-username-password-form")["authenticationConfig"])
    longer = str(SSO_MAX_SECONDS * 2)
    kc.configs[pwd]["config"][AMR_MAX_AGE_KEY] = longer
    assert sorted(await _run(kc)) == [
        "auth-otp-form: amr kept for the session",
        "auth-recovery-authn-code-form: amr kept for the session",
    ]
    assert kc.configs[otp]["config"][AMR_MAX_AGE_KEY] == str(SSO_MAX_SECONDS)
    assert kc.configs[code]["config"][AMR_MAX_AGE_KEY] == str(SSO_MAX_SECONDS)
    assert kc.configs[pwd]["config"][AMR_MAX_AGE_KEY] == longer


async def test_a_keycloak_that_refuses_a_steps_config_warns_and_goes_on(
    caplog: pytest.LogCaptureFixture,
) -> None:
    kc = Keycloak()
    kc.refuse_configs = True
    with caplog.at_level(logging.WARNING, logger="tooling.keycloak_identity"):
        changes = await _run(kc)
    assert not [c for c in changes if "amr" in c and ":" in c and "claim" not in c]
    assert "refused its amr reference" in caplog.text
    assert "security keys offered as a second step" in changes  # the rest still ran


async def test_a_custom_bound_browser_flow_is_skipped_and_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    kc = Keycloak()
    kc.realm["browserFlow"] = "corporate browser"
    with caplog.at_level(logging.WARNING, logger="tooling.keycloak_identity"):
        changes = await _run(kc)
    assert "security keys offered as a second step" not in changes
    # The direct-grant flow is its own: its amr references are still set.
    assert not [
        w
        for w in kc.writes
        if "/authentication/" in w[1]
        and "required-actions" not in w[1]
        and "/executions/dg-" not in w[1]
    ]
    assert kc.step(WEBAUTHN_STEP)["requirement"] == "DISABLED"
    assert "custom browser flow corporate browser" in caplog.text


async def test_a_partial_policy_write_would_not_take_so_the_whole_realm_is_written() -> None:
    kc = Keycloak()
    await _run(kc)
    # The fake drops partial passwordless PUTs as 26.8.1 does: these only took via a whole write.
    assert kc.realm["webAuthnPolicyPasswordlessResidentKey"] == "required"
    assert kc.realm["webAuthnPolicyPasswordlessAttestationConveyancePreference"] == "none"
    # The deprecated key is never written by SupportX.
    sent = [w[2] for w in kc.writes if w[1] == REALM]
    assert all(
        s.get("webAuthnPolicyPasswordlessRequireResidentKey") == "not specified" for s in sent
    )
    kc.writes.clear()
    assert await _run(kc) == []  # the second run changes nothing
    assert kc.writes == []


async def test_a_setting_keycloak_ignores_fails_the_run_naming_the_key_only() -> None:
    kc = Keycloak()
    kc.ignore_policy = True
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(kc.handle), base_url="http://kc"
    ) as client:
        with pytest.raises(RealmSettingIgnoredError) as failed:
            await _ensure_passwordless_policy(client, {}, "supportx")
    assert failed.value.key.startswith(PASSWORDLESS_PREFIX)
    assert "none" not in str(failed.value)  # the name, never the value


async def test_a_registration_action_keycloak_keeps_on_fails_the_run_naming_it() -> None:
    """Lane B (#658): ruling (c) rests on the password-free action being off; read it back."""
    kc = Keycloak()
    kc.ignore_actions = True
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(kc.handle), base_url="http://kc"
    ) as client:
        with pytest.raises(RealmSettingIgnoredError) as failed:
            await _ensure_webauthn_actions(client, {}, "supportx")
    assert failed.value.key == f"required action {WEBAUTHN_ACTIONS[1]}"
    assert kc.actions[WEBAUTHN_ACTIONS[1]]["enabled"] is True  # still on: the run said so


async def test_a_realm_set_up_before_the_recovery_reference_gets_it_on_the_next_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#661: realms #653's tooling set up (no recovery-code reference) get it at the next deploy."""
    kc = Keycloak()
    as_653 = {k: v for k, v in AMR_REFERENCES.items() if k != "auth-recovery-authn-code-form"}
    monkeypatch.setattr(keycloak_identity, "AMR_REFERENCES", as_653)
    await _run(kc)
    assert kc.reference("auth-recovery-authn-code-form") is None  # as #653 left it
    monkeypatch.undo()
    kc.writes.clear()
    assert "auth-recovery-authn-code-form: amr otp" in await _run(kc)
    assert kc.reference("auth-recovery-authn-code-form") == "otp"
    kc.writes.clear()
    assert await _run(kc) == []  # then nothing more


async def test_a_custom_or_missing_direct_grant_flow_is_left_alone(
    caplog: pytest.LogCaptureFixture,
) -> None:
    kc = Keycloak()
    kc.realm["directGrantFlow"] = "operator grant"
    with caplog.at_level(logging.WARNING, logger="tooling.keycloak_identity"):
        await _run(kc)
    assert kc.reference("direct-grant-validate-otp") is None
    assert kc.reference("auth-otp-form") == "otp"  # the browser flow still done
    assert "custom direct grant flow" in caplog.text
    missing = Keycloak()
    missing.direct_grant = False
    await _run(missing)
    assert missing.reference("auth-otp-form") == "otp"


async def test_the_amr_window_follows_a_longer_realm_session() -> None:
    """Lane A's #967 review: a realm whose sessions live longer than SupportX's maximum (or
    remember-me's, when on) keeps each step in `amr` for that long."""
    assert amr_window({}) == SSO_MAX_SECONDS
    assert amr_window({"ssoSessionMaxLifespan": 3600}) == SSO_MAX_SECONDS
    longer = SSO_MAX_SECONDS * 2
    assert amr_window({"ssoSessionMaxLifespan": longer}) == longer
    remember = {"rememberMe": True, "ssoSessionMaxLifespanRememberMe": longer}
    assert amr_window(remember) == longer
    assert amr_window({**remember, "rememberMe": False}) == SSO_MAX_SECONDS
    kc = Keycloak()
    kc.realm["ssoSessionMaxLifespan"] = longer
    await _run(kc)
    otp = str(kc.step("auth-otp-form")["authenticationConfig"])
    assert kc.configs[otp]["config"][AMR_MAX_AGE_KEY] == str(longer)
