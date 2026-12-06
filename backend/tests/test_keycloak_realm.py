"""The production realm never carries demo users or organizations (WP-014)."""

import json

from app.core.config import DEV_QUICK_SIGN_IN_CLIENT_ID, DEV_QUICK_SIGN_IN_CLIENT_UUID
from tooling.keycloak_dev_sync import QUICK_SIGN_IN_CLIENT
from tooling.keycloak_identity import AMR_MAPPER
from tooling.keycloak_realm import BASE_REALM, DEV_REALM, base_realm, render


def test_base_realm_is_the_dev_realm_without_demo_data() -> None:
    dev = json.loads(DEV_REALM.read_text(encoding="utf-8"))
    base = json.loads(BASE_REALM.read_text(encoding="utf-8"))
    assert "users" in dev
    assert "organizations" in dev
    assert "users" not in base
    assert "organizations" not in base
    # The same clients, but the quick sign-in's own client (D-200) only in the dev file.
    assert base["clients"] == [
        c for c in dev["clients"] if c["clientId"] != DEV_QUICK_SIGN_IN_CLIENT_ID
    ]
    assert base["passwordPolicy"] == dev["passwordPolicy"]
    # Committed file is current (make keycloak-realm regenerates it).
    assert BASE_REALM.read_text(encoding="utf-8") == render(base_realm(dev))


def test_no_hard_coded_ui_origins_in_either_realm() -> None:
    for path in (DEV_REALM, BASE_REALM):
        text = path.read_text(encoding="utf-8")
        assert "localhost" not in text
        assert "${SUPPORTX_KC_CONSOLE_ORIGIN}/api/v1/auth/callback" in text
        assert "${SUPPORTX_KC_PORTAL_ORIGIN}/api/v1/auth/callback" in text


def test_the_production_realm_never_allows_the_password_grant() -> None:
    """D-151: the base realm forbids it on every client, and keeps its own session limits."""
    base = json.loads(BASE_REALM.read_text(encoding="utf-8"))
    assert all(c.get("directAccessGrantsEnabled") is not True for c in base["clients"])
    assert (base["rememberMe"], base["ssoSessionIdleTimeout"], base["ssoSessionMaxLifespan"]) == (
        False,
        1800,
        43200,
    )
    assert "ssoSessionIdleTimeoutRememberMe" not in base


def test_both_realms_rotate_refresh_tokens() -> None:
    """Audit row 26: every refresh token works once; the BFF stores each new one."""
    for path in (BASE_REALM, DEV_REALM):
        realm = json.loads(path.read_text(encoding="utf-8"))
        assert (realm["revokeRefreshToken"], realm["refreshTokenMaxReuse"]) == (True, 0), path


def test_the_dev_realm_has_the_quick_sign_in_settings() -> None:
    dev = json.loads(DEV_REALM.read_text(encoding="utf-8"))
    week = 7 * 86400
    assert (dev["rememberMe"], dev["ssoSessionIdleTimeout"], dev["ssoSessionMaxLifespan"]) == (
        True,
        week,
        week,
    )
    # D-200: only the quick sign-in's own client allows the password grant; never the console
    # or portal, in the dev file too.
    granted = {c["clientId"] for c in dev["clients"] if c.get("directAccessGrantsEnabled")}
    assert granted == {DEV_QUICK_SIGN_IN_CLIENT_ID}


def test_the_quick_sign_in_client_is_dev_only_and_what_dev_sync_adds() -> None:
    """D-200: in the dev realm file only, the same client `make keycloak-dev-sync` adds."""
    dev = json.loads(DEV_REALM.read_text(encoding="utf-8"))
    base = json.loads(BASE_REALM.read_text(encoding="utf-8"))
    assert DEV_QUICK_SIGN_IN_CLIENT_ID not in {c["clientId"] for c in base["clients"]}
    assert DEV_QUICK_SIGN_IN_CLIENT_ID not in BASE_REALM.read_text(encoding="utf-8")
    [quick] = [c for c in dev["clients"] if c["clientId"] == DEV_QUICK_SIGN_IN_CLIENT_ID]
    assert quick["id"] == str(DEV_QUICK_SIGN_IN_CLIENT_UUID)
    assert quick["secret"] == "${SUPPORTX_KC_QUICK_SIGN_IN_SECRET}"  # from the dev .env only
    assert (quick["publicClient"], quick["standardFlowEnabled"], quick["redirectUris"]) == (
        False,
        False,
        [],
    )
    without_secret = {k: v for k, v in quick.items() if k != "secret"}
    assert without_secret == QUICK_SIGN_IN_CLIENT
    # The claims the console session needs, from the same mappers (the amr one included, which
    # the realm Job adds to the console and portal only).
    console = next(c for c in dev["clients"] if c["clientId"] == "supportx-console")
    console_mappers = {m["name"]: m for m in console["protocolMappers"]}
    quick_mappers = {m["name"]: m for m in quick["protocolMappers"]}
    assert quick_mappers.keys() == {*console_mappers, "authentication-methods"}
    for name, mapper in console_mappers.items():
        assert quick_mappers[name] == mapper, name
    assert quick_mappers["authentication-methods"] == AMR_MAPPER
