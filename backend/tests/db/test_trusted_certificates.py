"""D-250 trusted certificates on real Postgres: the installation's list and its audit (12-25).

- The list is a platform table (no tenant_id): one list for the installation, read by every process.
- Add, list and remove (a soft delete); duplicates and a list past MAX_CERTIFICATES refused.
- Each change writes one platform audit entry (ADR-054) through 0291's narrow definer: two codes,
  exact typed keys, never free text; the app role still can't append any other platform code.
- The operator command (`python -m workers.trusted_certificates`) adds from stdin and prints the
  bundle the installer writes into the sign-in server's trust store.
- The console routes: a single-tenant installation's tenant admins; on a multi-tenant one only
  the home tenant's, and none without one set; each change in the admin's own audit log and a
  live signal to their console.
"""

import base64
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from sqlalchemy import text

from app.core.errors import NotFound, ValidationFailed
from app.modules.integrations.domain import trusted_certificates as rules
from app.modules.integrations.service import trusted_certificates as store
from app.shared.egress import trust
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import World
from workers import trusted_certificates as cli

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, used by name

FINGERPRINT = ":".join(["AB"] * 32)


def _ca(name: str) -> bytes:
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
        .not_valid_after(now + timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.PEM)


async def _clear(world: World) -> None:
    """Each test starts from an empty live list (the table is installation-wide)."""
    await world.sql(
        "UPDATE installation_trusted_certificates SET deleted_at = now() WHERE deleted_at IS NULL"
    )
    trust.forget()


async def _entries(world: World) -> list[dict[str, Any]]:
    rows = await world.sql(
        "SELECT action, module, details FROM platform_audit_entries"
        " WHERE module = 'integrations' ORDER BY seq"
    )
    return [
        {"action": r["action"], "module": r["module"], **json.loads(r["details"])} for r in rows
    ]


async def test_the_audit_definer_is_the_app_roles_alone(world: World) -> None:
    rows = await world.sql(
        "SELECT array_agg(CASE WHEN acl.grantee = 0 THEN 'PUBLIC' ELSE acl.grantee::regrole::text"
        " END) FILTER (WHERE acl.grantee <> p.proowner AND acl.privilege_type = 'EXECUTE') AS g"
        " FROM pg_proc p LEFT JOIN LATERAL aclexplode(p.proacl) acl ON true"
        " WHERE p.proname = 'platform_audit_integrations_append' GROUP BY p.proname"
    )
    assert [set(r["g"] or []) for r in rows] == [{"supportx_app"}]


@pytest.mark.parametrize(
    ("code", "details", "message"),
    [
        ("integrations.unknown", {}, "unknown integrations code"),
        ("licensing.keystore_missing", {}, "unknown integrations code"),  # never another module's
        ("identity.sign_in_client_drift", {}, "unknown integrations code"),
        ("integrations.trusted_certificate_added", {}, "exactly the code's keys"),
        (
            "integrations.trusted_certificate_added",
            {"fingerprint": FINGERPRINT, "not_after": "2027-01-01", "source": "console", "x": "y"},
            "exactly the code's keys",
        ),
        (
            "integrations.trusted_certificate_added",
            {"fingerprint": "not a fingerprint", "not_after": "2027-01-01", "source": "console"},
            "value not allowed",
        ),
        (
            "integrations.trusted_certificate_added",
            {"fingerprint": FINGERPRINT, "not_after": "01/01/2027", "source": "console"},
            "value not allowed",
        ),
        (
            "integrations.trusted_certificate_removed",
            {"fingerprint": FINGERPRINT, "not_after": "2027-01-01", "source": "someone"},
            "value not allowed",
        ),
    ],
)
async def test_the_audit_definer_refuses_anything_it_does_not_allow(
    world: World, code: str, details: dict[str, Any], message: str
) -> None:
    async with world.app.state.db.platform_session() as session:
        with pytest.raises(Exception, match=message):
            await session.execute(
                text("SELECT platform_audit_integrations_append(:c, CAST(:d AS jsonb))"),
                {"c": code, "d": json.dumps(details)},
            )


async def test_add_list_remove_audited_and_the_bundle_follows(world: World) -> None:
    await _clear(world)
    before = len(await _entries(world))
    async with world.app.state.db.platform_session() as session:
        added, details = await store.add(session, _ca("Bank Root CA"), None, source="console")
    [one] = added
    assert one.subject == "Bank Root CA"
    assert details["certificates"][0]["fingerprint"] == one.fingerprint  # type: ignore[index]
    async with world.app.state.db.platform_session() as session:
        assert [c.fingerprint for c in await store.listed(session)] == [one.fingerprint]
    bundle = await store.installation_bundle(world.app.state.db)
    assert bundle is not None
    assert bundle.count("BEGIN CERTIFICATE") == 1
    async with world.app.state.db.platform_session() as session:
        await store.remove(session, one.id, None, source="console")
    assert await store.installation_bundle(world.app.state.db) is None
    async with world.app.state.db.platform_session() as session:
        assert await store.listed(session) == []
        with pytest.raises(NotFound):
            await store.remove(session, one.id, None, source="console")  # already removed
    entries = (await _entries(world))[before:]
    assert [(e["action"], e["fingerprint"], e["source"]) for e in entries] == [
        ("integrations.trusted_certificate_added", one.fingerprint, "console"),
        ("integrations.trusted_certificate_removed", one.fingerprint, "console"),
    ]
    assert all(e["module"] == "integrations" for e in entries)


async def test_a_duplicate_or_a_list_past_the_limit_is_refused(world: World) -> None:
    await _clear(world)
    first = _ca("Root A")
    async with world.app.state.db.platform_session() as session:
        await store.add(session, first, None, source="console")
    async with world.app.state.db.platform_session() as session:
        with pytest.raises(ValidationFailed) as again:
            await store.add(session, first, None, source="console")
    assert again.value.errors[0].code == store.ALREADY
    many = b"".join(_ca(f"Root {n}") for n in range(rules.MAX_CERTIFICATES))
    async with world.app.state.db.platform_session() as session:
        with pytest.raises(ValidationFailed) as full:
            await store.add(session, many, None, source="console")
    assert full.value.errors[0].code == store.TOO_MANY
    await _clear(world)


async def test_the_operator_command_adds_from_stdin_and_prints_the_bundle(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    await _clear(world)
    monkeypatch.setenv("SUPPORTX_DATABASE_URL", world.db.app_url)
    assert await cli.main("add", _ca("Operator Root")) == 0
    added = json.loads(capsys.readouterr().out)["added"]
    assert [a["subject"] for a in added] == ["Operator Root"]
    assert await cli.main("bundle", b"") == 0
    assert "BEGIN CERTIFICATE" in json.loads(capsys.readouterr().out)["pem"]
    assert await cli.main("add", b"not a certificate") == 1
    assert json.loads(capsys.readouterr().out) == {"error": rules.NOT_A_CERTIFICATE}
    assert await cli.main("nonsense", b"") == 2
    entries = await _entries(world)
    assert entries[-1]["source"] == "operator"
    await _clear(world)


async def test_the_list_is_one_for_the_installation(world: World, tmp_path: Path) -> None:
    """No tenant owns a row: every tenant's connections read the same list (installation first)."""
    del tmp_path
    columns = await world.sql(
        "SELECT column_name FROM information_schema.columns"
        " WHERE table_name = 'installation_trusted_certificates'"
    )
    assert "tenant_id" not in {c["column_name"] for c in columns}


LIST = "/integrations/trusted-certificates"


def _upload(pem: bytes) -> dict[str, str]:
    return {"certificate": base64.b64encode(pem).decode("ascii")}


async def test_an_admin_adds_lists_and_removes_through_the_console(world: World) -> None:
    await _clear(world)
    a = world.a
    added = await world.call(
        "POST", LIST, a, a.admin, json=_upload(_ca("Console Root")),
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )  # fmt: skip
    assert added.status_code == 201, added.text
    [cert] = added.json()["added"]
    assert cert["subject"] == "Console Root"
    listed = await world.call("GET", LIST, a, a.admin)
    assert listed.status_code == 200, listed.text
    assert [c["id"] for c in listed.json()["certificates"]] == [cert["id"]]
    assert listed.json()["limit"] == rules.MAX_CERTIFICATES
    gone = await world.call("DELETE", f"{LIST}/{cert['id']}", a, a.admin)
    assert gone.status_code == 204, gone.text
    again = await world.call("DELETE", f"{LIST}/{cert['id']}", a, a.admin)
    assert again.status_code == 404
    assert again.json()["code"] == "trusted_certificate_not_found"
    audit = await world.sql(
        "SELECT action, outcome FROM audit_entries WHERE tenant_id = $1"
        " AND action LIKE 'trusted_certificate.%' AND object_id = $2 ORDER BY occurred_at",
        a.tenant,
        cert["id"],
    )
    # The second removal was refused (404) and is recorded as refused, never as done.
    assert [(r["action"], r["outcome"] == "done") for r in audit] == [
        ("trusted_certificate.added", True),
        ("trusted_certificate.removed", True),
        ("trusted_certificate.removed", False),
    ]
    signals = await world.sql(
        "SELECT envelope->'payload'->>'change' AS change FROM outbox_events"
        " WHERE tenant_id = $1 AND event_type = 'integrations.trusted_certificates.changed'"
        " AND envelope->'payload'->'certificate_ids' ? $2",
        a.tenant,
        cert["id"],
    )
    assert sorted(r["change"] for r in signals) == ["added", "removed"]


async def test_a_refused_file_says_why_and_keeps_nothing(world: World) -> None:
    await _clear(world)
    a = world.a
    refused = await world.call(
        "POST", LIST, a, a.admin, json={"certificate": "not base64!"},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )  # fmt: skip
    assert refused.status_code == 422
    assert refused.json()["errors"][0]["code"] == rules.NOT_A_CERTIFICATE
    listed = await world.call("GET", LIST, a, a.admin)
    assert listed.json()["certificates"] == []


async def test_only_admins_and_on_multi_tenant_only_the_home_tenants(world: World) -> None:
    a, b = world.a, world.b
    technician = await world.call("GET", LIST, a, a.tech_a)
    assert technician.status_code == 403
    state = world.app.state
    settings = state.settings  # the shared world's: put back whatever happens
    try:
        state.settings = settings.model_copy(update={"multi_tenant": True})
        nobody = await world.call("GET", LIST, a, a.admin)
        assert nobody.status_code == 403
        assert nobody.json()["code"] == rules.OPERATOR_ONLY
        state.settings = settings.model_copy(
            update={"multi_tenant": True, "home_tenant_id": a.tenant}
        )
        assert (await world.call("GET", LIST, a, a.admin)).status_code == 200
        other = await world.call(
            "POST", LIST, b, b.admin, json=_upload(_ca("Not Theirs")),
            headers={"Idempotency-Key": str(uuid.uuid4())},
        )  # fmt: skip
        assert other.status_code == 403
        assert other.json()["code"] == rules.NOT_INSTALLATION_ADMIN
    finally:
        state.settings = settings
