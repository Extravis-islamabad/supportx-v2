"""AD/LDAP federation end to end: a throwaway Keycloak and a test OpenLDAP (WP-040, D-130).

Builds the test-only slapd image (tests/fixtures/slapd), starts it and a fresh Keycloak 26.8.1
(the stack's version, the dev realm imported) on a private Docker network, and removes all of
it afterwards. Never the shared dev stack's Keycloak. Proves the component and mappers SupportX
writes are ones Keycloak accepts and syncs, that people come back with the attributes SupportX
maps, and that only `supportx-federation` may do it.

Runs with SUPPORTX_LDAP_FEDERATION_TESTS=1 (CI job "ldap federation"); needs Docker.
"""

import asyncio
import base64
import json
import os
import secrets
import shutil
import subprocess
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.modules.identity_access import (
    federated_users,
    put_ldap_federation,
    remove_ldap_federation,
    sync_ldap_federation,
)
from app.modules.identity_access.infra.keycloak_admin import (
    IdentityAdminRefused,
    IdentityAdminUnavailable,
    KeycloakAdmin,
)
from app.modules.integrations.domain import ldap
from app.modules.integrations.domain.directory import DirectoryPerson
from tooling.keycloak_identity import Target, run

if os.environ.get("SUPPORTX_LDAP_FEDERATION_TESTS") != "1" or shutil.which("docker") is None:
    pytest.skip("set SUPPORTX_LDAP_FEDERATION_TESTS=1 (needs Docker)", allow_module_level=True)

pytestmark = pytest.mark.ldap_federation

ROOT = Path(__file__).resolve().parents[3]
SLAPD = ROOT / "backend" / "tests" / "fixtures" / "slapd"
KEYCLOAK_FILES = ROOT / "deploy" / "helm" / "supportx" / "files" / "keycloak"
DENYLISTS = KEYCLOAK_FILES / "password-blacklists"
KEYCLOAK_IMAGE = "quay.io/keycloak/keycloak:26.8.1"  # the stack's (deploy/compose)
SLAPD_IMAGE = "supportx-test-slapd:local"


def _docker(*args: str) -> str:
    done = subprocess.run(["docker", *args], check=True, capture_output=True, text=True)  # noqa: S603, S607 - the test's own containers
    return done.stdout.strip()


@dataclass(frozen=True)
class Stack:
    """The throwaway Keycloak (admin URL) and the secrets this test made."""

    base_url: str
    admin_password: str
    identity_secret: str
    federation_secret: str
    ldap_password: str
    console_secret: str = ""
    # The dev realm's quick-sign-in client (D-200): the only one allowing the password grant,
    # which these tests sign in with (the console never allows it).
    quick_secret: str = ""
    slapd: str = ""


@pytest.fixture(scope="module")
def stack() -> Iterator[Stack]:
    tag = uuid.uuid4().hex[:8]
    network, slapd, keycloak = f"sx-ldap-{tag}", f"sx-slapd-{tag}", f"sx-kc-{tag}"
    made = Stack(
        base_url="",
        admin_password=secrets.token_urlsafe(18),
        identity_secret=secrets.token_urlsafe(24),
        federation_secret=secrets.token_urlsafe(24),
        ldap_password=secrets.token_urlsafe(18),
        console_secret=secrets.token_urlsafe(24),
        quick_secret=secrets.token_urlsafe(24),
        slapd=slapd,
    )
    _docker("build", "-q", "-t", SLAPD_IMAGE, str(SLAPD))
    _docker("network", "create", network)
    try:
        _docker(
            "run", "-d", "--name", slapd, "--network", network, "--network-alias", "slapd",
            "-e", f"LDAP_ADMIN_PASSWORD={made.ldap_password}", SLAPD_IMAGE,
        )  # fmt: skip
        _docker(
            "run", "-d", "--name", keycloak, "--network", network, "-p", "127.0.0.1::8080",
            # The same three folders as deploy/compose: realm, theme, password denylist.
            "-v", f"{KEYCLOAK_FILES / 'dev'}:/opt/keycloak/data/import:ro",
            "-v", f"{KEYCLOAK_FILES / 'themes' / 'supportx'}:/opt/keycloak/themes/supportx:ro",
            "-v", f"{DENYLISTS}:/opt/keycloak/data/password-blacklists:ro",
            "-e", "KC_BOOTSTRAP_ADMIN_USERNAME=admin",
            "-e", f"KC_BOOTSTRAP_ADMIN_PASSWORD={made.admin_password}",
            "-e", "SUPPORTX_KC_CONSOLE_ORIGIN=http://localhost:5173",
            "-e", "SUPPORTX_KC_PORTAL_ORIGIN=http://localhost:5174",
            "-e", f"SUPPORTX_KC_CONSOLE_SECRET={made.console_secret}",
            "-e", f"SUPPORTX_KC_PORTAL_SECRET={secrets.token_urlsafe(24)}",
            "-e", f"SUPPORTX_KC_QUICK_SIGN_IN_SECRET={made.quick_secret}",
            KEYCLOAK_IMAGE, "start-dev", "--import-realm",
        )  # fmt: skip
        port = _docker("port", keycloak, "8080/tcp").rsplit(":", 1)[-1]
        yield Stack(**{**made.__dict__, "base_url": f"http://127.0.0.1:{port}"})
    finally:
        logs = os.environ.get("SUPPORTX_LDAP_FEDERATION_LOGS")  # CI: kept for the failure step
        for name in (keycloak, slapd):
            if logs:
                found = subprocess.run(["docker", "logs", name], check=False, capture_output=True)  # noqa: S603, S607
                Path(logs, f"ldap-federation-{name.split('-')[1]}.log").write_bytes(
                    found.stdout + found.stderr
                )
            subprocess.run(["docker", "rm", "-f", name], check=False, capture_output=True)  # noqa: S603, S607
        subprocess.run(["docker", "network", "rm", network], check=False, capture_output=True)  # noqa: S603, S607


@pytest.fixture
async def settings(stack: Stack) -> Settings:
    """The realm's two SupportX accounts made by the identity step, as an install with LDAP on."""
    await run(
        Target(
            stack.base_url,
            user="admin",
            password=stack.admin_password,
            secret=stack.identity_secret,
            federation_secret=stack.federation_secret,
        ),
        wait_seconds=240,
    )
    loaded = Settings.load(
        env_file=None, profile="test", oidc_issuer=f"{stack.base_url}/realms/supportx"
    )
    return loaded.model_copy(
        update={
            "keycloak_federation_client_secret": SecretStr(stack.federation_secret),
            "keycloak_identity_client_secret": SecretStr(stack.identity_secret),
        }
    )


def _directory() -> ldap.LdapSettings:
    # The test server has no TLS: plain, by the explicit choice the screen records.
    return ldap.LdapSettings(
        host="slapd",
        port=1389,  # the test server runs unprivileged (tests/fixtures/slapd)
        security=ldap.Security.PLAIN,
        allow_plain=True,
        vendor=ldap.Vendor.OTHER,
        bind_dn="cn=admin,dc=example,dc=org",
        users_dn="ou=People,dc=example,dc=org",
        department_from="departmentNumber",
        site_from="physicalDeliveryOfficeName",
    )


async def _people(settings: Settings, component_id: str) -> dict[str, DirectoryPerson]:
    found: dict[str, DirectoryPerson] = {}
    for user in await federated_users(settings, component_id):
        change = ldap.from_keycloak(user)
        assert isinstance(change, DirectoryPerson), change
        found[str(change.values["email"])] = change
    return found


async def test_keycloak_accepts_syncs_and_removes_the_directory(
    settings: Settings, stack: Stack
) -> None:
    directory = _directory()

    def component(realm: str) -> dict[str, object]:
        return ldap.component(
            directory, name="supportx-test", realm_id=realm, bind_password=stack.ldap_password
        )

    def mappers(component_id: str) -> list[dict[str, object]]:
        return ldap.mappers(directory, component_id=component_id)

    component_id = await put_ldap_federation(settings, component=component, mappers=mappers)
    again = await put_ldap_federation(settings, component=component, mappers=mappers)
    assert again == component_id  # found by its name and replaced, never a second one

    counts = await sync_ldap_federation(settings, component_id, full=True)
    assert counts.get("added") == 2, counts
    people = await _people(settings, component_id)
    assert set(people) == {"sam.lee@example.org", "noor.khan@example.org"}
    sam = people["sam.lee@example.org"]
    assert sam.values["first_name"] == "Sam"
    assert dict(sam.refs) == {"department": "IT", "site": "HQ"}  # SupportX's mappers at work
    assert sam.external_id != ""  # the directory's own ID (entryUUID)
    assert people["noor.khan@example.org"].refs["site"] is None

    await remove_ldap_federation(settings, component_id)
    for _ in range(20):  # Keycloak drops the people it imported with the component
        if not await federated_users(settings, component_id):
            break
        await asyncio.sleep(0.5)
    assert await federated_users(settings, component_id) == []


async def test_a_directory_password_token_never_carries_the_sso_claim(
    settings: Settings, stack: Stack
) -> None:
    """WP-057 S1b (lane B): a directory sign-in is a password one, never single sign-on.

    `sx_idp` (the realm mapper) is what the BFF reads single sign-on from; a person who signs in
    with their AD/LDAP password must not carry it, or "single sign-on required" would let them by.
    """
    directory = _directory()
    component_id = await put_ldap_federation(
        settings,
        component=lambda realm: ldap.component(
            directory, name="supportx-claim", realm_id=realm, bind_password=stack.ldap_password
        ),
        mappers=lambda found: ldap.mappers(directory, component_id=found),
    )
    try:
        await sync_ldap_federation(settings, component_id, full=True)
        password = "Dir-Pass-2026!" + secrets.token_hex(4)
        _docker(
            "exec", stack.slapd, "ldappasswd", "-x", "-H", "ldap://localhost:1389",
            "-D", "cn=admin,dc=example,dc=org", "-w", stack.ldap_password,
            "-s", password, "uid=sam.lee,ou=People,dc=example,dc=org",
        )  # fmt: skip
        async with httpx.AsyncClient() as http:
            token = await http.post(
                f"{stack.base_url}/realms/supportx/protocol/openid-connect/token",
                data={
                    "grant_type": "password",
                    "client_id": "supportx-quick-sign-in",
                    "client_secret": stack.quick_secret,
                    "username": "sam.lee",
                    "password": password,
                    "scope": "openid",
                },
            )
        assert token.status_code == 200, token.text
        for kind in ("access_token", "id_token"):
            payload = token.json()[kind].split(".")[1]
            claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
            assert "sx_idp" not in claims, kind
    finally:
        await remove_ldap_federation(settings, component_id)


def _ad_directory() -> ldap.LdapSettings:
    """The fixture's Active Directory-style OU: AD's attributes and the account-controls mapper."""
    return ldap.LdapSettings(
        host="slapd",
        port=1389,
        security=ldap.Security.PLAIN,
        allow_plain=True,
        vendor=ldap.Vendor.ACTIVE_DIRECTORY,
        bind_dn="cn=admin,dc=example,dc=org",
        users_dn="ou=Staff,dc=example,dc=org",
        department_from="departmentNumber",
    )


AISHA = "cn=Aisha Raza,ou=Staff,dc=example,dc=org"


def _account_control(stack: Stack, value: int) -> None:
    """Set the AD account's userAccountControl in the test directory (514 = disabled)."""
    change = (
        f"dn: {AISHA}\nchangetype: modify\n"
        f"replace: userAccountControl\nuserAccountControl: {value}\n"
    )
    command = [
        "docker", "exec", "-i", stack.slapd, "ldapmodify", "-x", "-H", "ldap://localhost:1389",
        "-D", "cn=admin,dc=example,dc=org", "-w", stack.ldap_password,
    ]  # fmt: skip
    subprocess.run(  # noqa: S603 - the test's own container
        command,
        input=change,
        text=True,
        check=True,
        capture_output=True,
    )


async def _password_sign_in(stack: Stack, username: str, password: str) -> httpx.Response:
    async with httpx.AsyncClient() as http:
        return await http.post(
            f"{stack.base_url}/realms/supportx/protocol/openid-connect/token",
            data={
                "grant_type": "password",
                "client_id": "supportx-quick-sign-in",
                "client_secret": stack.quick_secret,
                "username": username,
                "password": password,
                "scope": "openid",
            },
        )


async def test_a_disabled_ad_account_is_refused_once_keycloak_reads_the_change(
    settings: Settings, stack: Stack
) -> None:
    """REQ-SEC-012 AC1, and AC2 as far as a test directory can show it (REQ-INT-064).

    AC1: a person with an AD-style account signs in with their directory password
    (sAMAccountName, through SupportX's AD component and mappers), on a throwaway Keycloak,
    never a real realm.

    AC2: once the account's userAccountControl says disabled (514), SupportX's
    `msad-user-account-control-mapper` refuses it as "Account disabled" from the next
    changed-users sync on (every CHANGED_SYNC_SECONDS by default, D-118); 512 lets it back in.

    What this does not show (lane B, 2026-12-07, measured here): with the component read-only,
    Keycloak applies userAccountControl only when it imports or syncs the user, never at sign-in,
    with or without its cache. Before that sync, "at its next attempt" rests on the directory
    refusing the disabled account's own password bind, which a real AD does (LDAP 49, data 533)
    and this test slapd does not: here the attempt before the sync still signs in. A live
    Keycloak SSO session (idle up to 1800 s) also gets back in with no bind until the sync. Worst
    case: about 30 minutes to the sync, then up to 5 for an access token already issued.
    """
    directory = _ad_directory()
    component_id = await put_ldap_federation(
        settings,
        component=lambda realm: ldap.component(
            directory, name="supportx-ad", realm_id=realm, bind_password=stack.ldap_password
        ),
        mappers=lambda found: ldap.mappers(directory, component_id=found),
    )
    try:
        counts = await sync_ldap_federation(settings, component_id, full=True)
        assert counts.get("added") == 1, counts
        password = "Ad-Pass-2026!" + secrets.token_hex(4)
        _docker(
            "exec", stack.slapd, "ldappasswd", "-x", "-H", "ldap://localhost:1389",
            "-D", "cn=admin,dc=example,dc=org", "-w", stack.ldap_password, "-s", password, AISHA,
        )  # fmt: skip

        signed_in = await _password_sign_in(stack, "aisha.raza", password)
        assert signed_in.status_code == 200, signed_in.text  # AC1

        _account_control(stack, 514)  # disabled in the directory
        changed = await sync_ldap_federation(settings, component_id, full=False)
        assert changed.get("updated") == 1, changed  # the periodic changed-users sync
        refused = await _password_sign_in(stack, "aisha.raza", password)
        assert refused.status_code in {400, 401}, refused.text  # AC2
        # Not only invalid_grant, which a wrong password or a lockout also gives: disabled.
        assert refused.json().get("error") == "invalid_grant", refused.text
        assert refused.json().get("error_description") == "Account disabled", refused.text
        # An open session ends too: the refresh token from before is refused once the sync
        # disabled the person (lane A's measurement), so a live access token lasts at most its
        # 5-minute lifetime.
        async with httpx.AsyncClient() as http:
            renewed = await http.post(
                f"{stack.base_url}/realms/supportx/protocol/openid-connect/token",
                data={
                    "grant_type": "refresh_token",
                    "client_id": "supportx-quick-sign-in",
                    "client_secret": stack.quick_secret,
                    "refresh_token": signed_in.json()["refresh_token"],
                },
            )
        assert renewed.status_code in {400, 401}, renewed.text
        assert renewed.json().get("error") == "invalid_grant", renewed.text

        _account_control(stack, 512)
        await sync_ldap_federation(settings, component_id, full=False)
        again = await _password_sign_in(stack, "aisha.raza", password)
        assert again.status_code == 200, again.text
    finally:
        await remove_ldap_federation(settings, component_id)


async def test_the_identity_account_may_not_federate(settings: Settings, stack: Stack) -> None:
    """Least privilege (D-130): only supportx-federation holds manage-realm."""
    federation = KeycloakAdmin.federation_from_settings(settings)
    assert federation is not None  # LDAP is on in these settings
    try:
        realm_id = await federation.realm_id()
    finally:
        await federation.close()
    admin = KeycloakAdmin(
        stack.base_url,
        "supportx",
        client_id="supportx-identity",
        client_secret=stack.identity_secret,
    )
    try:
        component = ldap.component(
            _directory(),
            name="supportx-forbidden",
            realm_id=realm_id,
            bind_password=stack.ldap_password,
        )
        with pytest.raises((IdentityAdminRefused, IdentityAdminUnavailable)):  # 403
            await admin.put_federation_component(component)
    finally:
        await admin.close()


async def test_the_federation_account_has_no_user_rights(settings: Settings) -> None:
    """D-130: supportx-federation writes the component only; people are the identity account's."""
    federation = KeycloakAdmin.federation_from_settings(settings)
    assert federation is not None
    try:
        with pytest.raises(Exception, match="identity_admin"):
            await federation.federated_users("any")
    finally:
        await federation.close()


@pytest.mark.xfail(
    strict=True,
    reason="Keycloak asks every directory of the realm about a username it has no account for; "
    "acceptable only where the realm serves one tenant (D-118/D-177: refused on a multi-tenant "
    "installation by the integrations service and by put_ldap_federation). Per-organisation "
    "sign-in routing (the WP item) removes this mark.",
)
async def test_a_name_never_imported_is_not_checked_against_a_directory(
    settings: Settings, stack: Stack
) -> None:
    """Every tenant shares one realm (ADR-006); a tenant's directory is a realm component.

    A sign-in for a username with no local account must not be checked against a directory that
    never imported it: the typed password would go to a directory another tenant runs. Nothing is
    synced here, so noor.khan exists only in the directory.
    """
    directory = _directory()
    component_id = await put_ldap_federation(
        settings,
        component=lambda realm: ldap.component(
            directory, name="supportx-realm-wide", realm_id=realm, bind_password=stack.ldap_password
        ),
        mappers=lambda found: ldap.mappers(directory, component_id=found),
    )
    try:
        # Setting up the directory imports its people; noor.khan's local account is removed, so
        # the name is again one Keycloak has no account for.
        async with httpx.AsyncClient(base_url=stack.base_url) as http:
            admin_token = (
                await http.post(
                    "/realms/master/protocol/openid-connect/token",
                    data={
                        "grant_type": "password",
                        "client_id": "admin-cli",
                        "username": "admin",
                        "password": stack.admin_password,
                    },
                )
            ).json()["access_token"]
            auth = {"Authorization": f"Bearer {admin_token}"}
            found = (
                await http.get(
                    "/admin/realms/supportx/users",
                    params={"username": "noor.khan", "exact": "true"},
                    headers=auth,
                )
            ).json()
            for user in found:
                removed = await http.delete(
                    f"/admin/realms/supportx/users/{user['id']}", headers=auth
                )
                assert removed.status_code == 204, removed.text
            left = await http.get(
                "/admin/realms/supportx/users",
                params={"username": "noor.khan", "exact": "true", "briefRepresentation": "true"},
                headers=auth,
            )
            assert left.json() == []
        password = "Dir-Pass-2026!" + secrets.token_hex(4)
        _docker(
            "exec", stack.slapd, "ldappasswd", "-x", "-H", "ldap://localhost:1389",
            "-D", "cn=admin,dc=example,dc=org", "-w", stack.ldap_password,
            "-s", password, "uid=noor.khan,ou=People,dc=example,dc=org",
        )  # fmt: skip
        async with httpx.AsyncClient() as http:
            token = await http.post(
                f"{stack.base_url}/realms/supportx/protocol/openid-connect/token",
                data={
                    "grant_type": "password",
                    "client_id": "supportx-quick-sign-in",
                    "client_secret": stack.quick_secret,
                    "username": "noor.khan",
                    "password": password,
                    "scope": "openid",
                },
            )
        assert token.status_code != 200, (
            "a username never imported was checked against a tenant's directory"
        )
    finally:
        await remove_ldap_federation(settings, component_id)
