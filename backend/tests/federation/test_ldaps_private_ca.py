"""LDAPS to a directory signed by a private CA, trusted through D-250's list (bid item 61).

Two test OpenLDAP servers speak LDAPS: one with a certificate from a private CA that is on the
installation's trusted list, one from another private CA that is not. A fresh Keycloak 26.8.1
mounts the list where the chart and `supportx-install trust apply` put it (KC_TRUSTSTORE_PATHS),
in the bundle SupportX itself writes. Keycloak syncs and signs people in from the trusted one, and
refuses the other: the trust comes from the list, never from checks being off.

Throwaway containers on a private network, removed afterwards; never the shared dev stack.
Runs with SUPPORTX_LDAP_FEDERATION_TESTS=1 (CI job "ldap federation"); needs Docker.
"""

import os
import secrets
import shutil
import subprocess
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from pydantic import SecretStr

from app.core.config import Settings
from app.modules.identity_access import (
    FederationFailed,
    check_ldap_federation,
    federated_users,
    put_ldap_federation,
    remove_ldap_federation,
    sync_ldap_federation,
)
from app.modules.integrations.domain import ldap
from app.modules.integrations.domain import trusted_certificates as rules
from tooling.keycloak_identity import Target, run

if os.environ.get("SUPPORTX_LDAP_FEDERATION_TESTS") != "1" or shutil.which("docker") is None:
    pytest.skip("set SUPPORTX_LDAP_FEDERATION_TESTS=1 (needs Docker)", allow_module_level=True)

pytestmark = pytest.mark.ldap_federation

ROOT = Path(__file__).resolve().parents[3]
SLAPD = ROOT / "backend" / "tests" / "fixtures" / "slapd"
KEYCLOAK_FILES = ROOT / "deploy" / "helm" / "supportx" / "files" / "keycloak"
KEYCLOAK_IMAGE = "quay.io/keycloak/keycloak:26.8.1"  # the stack's (deploy/compose)
SLAPD_IMAGE = "supportx-test-slapd:local"
TRUST_DIR = "/opt/keycloak/conf/truststores"  # the chart's KC_TRUSTSTORE_PATHS
TRUST_FILE = "trusted-cas.pem"  # the installer's Secret key (deploy/installer/install_trust.py)
DENYLISTS = KEYCLOAK_FILES / "password-blacklists"


def _docker(*args: str) -> str:
    done = subprocess.run(["docker", *args], check=True, capture_output=True, text=True)  # noqa: S603, S607 - the test's own containers
    return done.stdout.strip()


def _logs(name: str) -> str:
    """A test container's own log (both streams), read here, never printed."""
    done = subprocess.run(["docker", "logs", name], check=False, capture_output=True, text=True)  # noqa: S603, S607 - the test's own container
    return done.stdout + done.stderr


def _pem(cert: x509.Certificate) -> bytes:
    return cert.public_bytes(serialization.Encoding.PEM)


_CA_USAGE = x509.KeyUsage(
    digital_signature=True,
    content_commitment=False,
    key_encipherment=False,
    data_encipherment=False,
    key_agreement=False,
    key_cert_sign=True,
    crl_sign=True,
    encipher_only=False,
    decipher_only=False,
)


def _ca(name: str) -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey]:
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(_CA_USAGE, critical=True)
        .sign(key, hashes.SHA256())
    )
    return cert, key


def _server(
    host: str, ca: x509.Certificate, ca_key: ec.EllipticCurvePrivateKey, folder: Path
) -> None:
    """A server certificate for `host`, signed by the CA, as slapd reads it (/opt/sx/tls)."""
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)]))
        .issuer_name(ca.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=30))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
        .sign(ca_key, hashes.SHA256())
    )
    folder.mkdir()
    (folder / "server.crt").write_bytes(_pem(cert))
    (folder / "server.key").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    # slapd runs as its own user in the container: a throwaway test key, readable to it.
    folder.chmod(0o755)
    for found in folder.iterdir():
        found.chmod(0o644)


@dataclass(frozen=True)
class Stack:
    """The throwaway Keycloak and the secrets this test made."""

    base_url: str
    admin_password: str
    identity_secret: str
    federation_secret: str
    ldap_password: str
    quick_secret: str
    trusted_slapd: str
    keycloak: str = ""


@pytest.fixture(scope="module")
def stack(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Stack]:
    tag = uuid.uuid4().hex[:8]
    network, keycloak = f"sx-ldaps-{tag}", f"sx-kc-ldaps-{tag}"
    trusted, untrusted = f"sx-slapd-trusted-{tag}", f"sx-slapd-untrusted-{tag}"
    folder = tmp_path_factory.mktemp("ldaps")
    bank_ca, bank_key = _ca("Bank Internal Root CA")
    other_ca, other_key = _ca("Some Other CA")
    _server("slapd-trusted", bank_ca, bank_key, folder / "trusted")
    _server("slapd-untrusted", other_ca, other_key, folder / "untrusted")
    # The list as SupportX keeps and writes it: checked by the console's rules, then bundled.
    parsed = rules.parse(_pem(bank_ca))
    assert isinstance(parsed, list), parsed
    bundle = rules.bundle([p.pem for p in parsed])
    assert bundle is not None
    store = folder / "truststores"
    store.mkdir()
    (store / TRUST_FILE).write_text(bundle)
    store.chmod(0o755)
    (store / TRUST_FILE).chmod(0o644)

    made = Stack(
        base_url="",
        admin_password=secrets.token_urlsafe(18),
        identity_secret=secrets.token_urlsafe(24),
        federation_secret=secrets.token_urlsafe(24),
        ldap_password=secrets.token_urlsafe(18),
        quick_secret=secrets.token_urlsafe(24),
        trusted_slapd=trusted,
    )
    _docker("build", "-q", "-t", SLAPD_IMAGE, str(SLAPD))
    _docker("network", "create", network)
    try:
        for name, alias, certs in (
            (trusted, "slapd-trusted", folder / "trusted"),
            (untrusted, "slapd-untrusted", folder / "untrusted"),
        ):
            _docker(
                "run", "-d", "--name", name, "--network", network, "--network-alias", alias,
                "-v", f"{certs}:/opt/sx/tls:ro",
                "-e", f"LDAP_ADMIN_PASSWORD={made.ldap_password}", SLAPD_IMAGE,
            )  # fmt: skip
        _docker(
            "run", "-d", "--name", keycloak, "--network", network, "-p", "127.0.0.1::8080",
            "-v", f"{KEYCLOAK_FILES / 'dev'}:/opt/keycloak/data/import:ro",
            "-v", f"{KEYCLOAK_FILES / 'themes' / 'supportx'}:/opt/keycloak/themes/supportx:ro",
            "-v", f"{DENYLISTS}:/opt/keycloak/data/password-blacklists:ro",
            # Where the chart mounts the trust Secret and `trust apply` writes it (D-250).
            "-v", f"{store}:{TRUST_DIR}:ro",
            "-e", f"KC_TRUSTSTORE_PATHS={TRUST_DIR}",
            "-e", "KC_BOOTSTRAP_ADMIN_USERNAME=admin",
            "-e", f"KC_BOOTSTRAP_ADMIN_PASSWORD={made.admin_password}",
            "-e", "SUPPORTX_KC_CONSOLE_ORIGIN=http://localhost:5173",
            "-e", "SUPPORTX_KC_PORTAL_ORIGIN=http://localhost:5174",
            "-e", f"SUPPORTX_KC_CONSOLE_SECRET={secrets.token_urlsafe(24)}",
            "-e", f"SUPPORTX_KC_PORTAL_SECRET={secrets.token_urlsafe(24)}",
            "-e", f"SUPPORTX_KC_QUICK_SIGN_IN_SECRET={made.quick_secret}",
            KEYCLOAK_IMAGE, "start-dev", "--import-realm",
        )  # fmt: skip
        port = _docker("port", keycloak, "8080/tcp").rsplit(":", 1)[-1]
        yield Stack(
            **{**made.__dict__, "base_url": f"http://127.0.0.1:{port}", "keycloak": keycloak}
        )
    finally:
        logs = os.environ.get("SUPPORTX_LDAP_FEDERATION_LOGS")  # CI: kept for the failure step
        for name in (keycloak, trusted, untrusted):
            if logs:
                found = subprocess.run(["docker", "logs", name], check=False, capture_output=True)  # noqa: S603, S607
                Path(logs, f"ldap-federation-{name.split('-', 1)[1]}.log").write_bytes(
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


def _directory(host: str) -> ldap.LdapSettings:
    """LDAPS, the screen's default protection, on the test server's unprivileged port."""
    return ldap.LdapSettings(
        host=host,
        port=1636,
        security=ldap.Security.LDAPS,
        vendor=ldap.Vendor.OTHER,
        bind_dn="cn=admin,dc=example,dc=org",
        users_dn="ou=People,dc=example,dc=org",
        department_from="departmentNumber",
        site_from="physicalDeliveryOfficeName",
    )


async def _connect(
    settings: Settings, stack: Stack, host: str, name: str, *, bind_password: str | None = None
) -> str:
    directory = _directory(host)
    password = stack.ldap_password if bind_password is None else bind_password
    return await put_ldap_federation(
        settings,
        component=lambda realm: ldap.component(
            directory, name=name, realm_id=realm, bind_password=password
        ),
        mappers=lambda found: ldap.mappers(directory, component_id=found),
    )


async def test_a_directory_signed_by_a_trusted_private_ca_syncs_and_signs_in(
    settings: Settings, stack: Stack
) -> None:
    component_id = await _connect(settings, stack, "slapd-trusted", "supportx-ldaps-trusted")
    try:
        await check_ldap_federation(settings, component_id)  # VMQA-70: Keycloak's test passes
        counts = await sync_ldap_federation(settings, component_id, full=True)
        assert counts.get("added") == 2, counts
        # A password sign-in binds to the directory over the same LDAPS connection.
        password = "Dir-Pass-2026!" + secrets.token_hex(4)
        _docker(
            "exec", stack.trusted_slapd, "ldappasswd", "-x", "-H", "ldap://localhost:1389",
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
        assert token.status_code == 200, token.status_code
    finally:
        await remove_ldap_federation(settings, component_id)


async def test_a_directory_signed_by_any_other_ca_is_refused(
    settings: Settings, stack: Stack
) -> None:
    """The same Keycloak, the same settings: only the CA differs, so the list is what trusts.

    Keycloak's sync answers 200 with nobody imported when it can't connect (its own counts carry
    no error). VMQA-70: so Keycloak's LDAP test runs first, and the answer the directory page
    reads is our code for an untrusted certificate, never a success. The refusal is also read
    where Keycloak records it: a PKIX path failure for this server in its log. Read here only,
    never printed (CI logs are public).
    """
    component_id = await _connect(settings, stack, "slapd-untrusted", "supportx-ldaps-untrusted")
    try:
        with pytest.raises(FederationFailed) as tested:
            await check_ldap_federation(settings, component_id)
        assert tested.value.code == "ldap_certificate_untrusted"
        with pytest.raises(FederationFailed) as synced:
            await sync_ldap_federation(settings, component_id, full=True)
        assert synced.value.code == "ldap_certificate_untrusted"  # not "0 imported"
        assert await federated_users(settings, component_id) == []  # nobody came over
        logs = _logs(stack.keycloak)
        refused = [
            line
            for line in logs.splitlines()
            if "slapd-untrusted:1636" in line and "PKIX path building failed" in line
        ]
        assert refused, "Keycloak did not refuse the untrusted directory's certificate"
    finally:
        await remove_ldap_federation(settings, component_id)


async def test_vmqa70_a_refused_bind_and_an_unreachable_server_have_their_own_codes(
    settings: Settings, stack: Stack
) -> None:
    """Keycloak's test tells a wrong bind password from a server it cannot reach (BID-061)."""
    wrong = await _connect(
        settings,
        stack,
        "slapd-trusted",
        "supportx-ldaps-wrong-bind",
        bind_password=secrets.token_urlsafe(18),
    )
    try:
        with pytest.raises(FederationFailed) as refused:
            await sync_ldap_federation(settings, wrong, full=True)
        assert refused.value.code == "ldap_bind_refused"
    finally:
        await remove_ldap_federation(settings, wrong)
    nowhere = await _connect(settings, stack, "slapd-nowhere", "supportx-ldaps-nowhere")
    try:
        with pytest.raises(FederationFailed) as unreachable:
            await check_ldap_federation(settings, nowhere)
        assert unreachable.value.code == "ldap_connection_failed"
    finally:
        await remove_ldap_federation(settings, nowhere)
