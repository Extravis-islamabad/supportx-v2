"""D-250 trusted certificates: which uploads are accepted (Haider 12-25), without I/O."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID

from app.modules.integrations.domain import trusted_certificates as tc

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)


def _cert(
    *,
    ca: bool | None = True,
    days: int = 365,
    start_in: int = -1,
    key: object | None = None,
    algorithm: hashes.HashAlgorithm | None = None,
    name: str = "Bank Internal Root CA",
) -> tuple[x509.Certificate, object]:
    private = key or ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(private.public_key())  # type: ignore[attr-defined]  # a test key
        .serial_number(x509.random_serial_number())
        .not_valid_before(NOW + timedelta(days=start_in))
        .not_valid_after(NOW + timedelta(days=start_in + days))
    )
    if ca is not None:
        builder = builder.add_extension(
            x509.BasicConstraints(ca=ca, path_length=None), critical=True
        )
    return builder.sign(private, algorithm or hashes.SHA256()), private  # type: ignore[arg-type]


def _pem(cert: x509.Certificate) -> bytes:
    return cert.public_bytes(serialization.Encoding.PEM)


def test_a_ca_in_pem_or_der_is_accepted_with_its_fingerprint_and_dates() -> None:
    cert, _ = _cert()
    for data in (_pem(cert), cert.public_bytes(serialization.Encoding.DER)):
        found = tc.parse(data, now=NOW)
        assert isinstance(found, list)
        [one] = found
        assert one.subject == "Bank Internal Root CA"
        assert one.not_after == cert.not_valid_after_utc
        digest = cert.fingerprint(hashes.SHA256()).hex().upper()
        assert one.fingerprint.replace(":", "") == digest
        assert one.pem.startswith("-----BEGIN CERTIFICATE-----")


def test_a_bundle_of_several_cas_is_accepted_together() -> None:
    root, _ = _cert(name="Root")
    issuing, _ = _cert(name="Issuing")
    found = tc.parse(_pem(root) + _pem(issuing), now=NOW)
    assert isinstance(found, list)
    assert [p.subject for p in found] == ["Root", "Issuing"]


def test_each_unsafe_upload_is_refused_with_its_own_reason() -> None:
    leaf, _ = _cert(ca=False)
    no_constraints, _ = _cert(ca=None)
    expired, _ = _cert(start_in=-400, days=30)
    future, _ = _cert(start_in=10)
    # A 1024-bit key, the weak one being refused (never used for anything).
    small, _ = _cert(key=rsa.generate_private_key(public_exponent=65537, key_size=1024))  # noqa: S505
    cases = {
        tc.NOT_A_CA: _pem(leaf),
        tc.EXPIRED: _pem(expired),
        tc.NOT_YET_VALID: _pem(future),
        tc.WEAK_KEY: _pem(small),
        tc.NOT_A_CERTIFICATE: b"not a certificate at all",
        tc.EMPTY: b"  \n",
        tc.TOO_LARGE: b"x" * (tc.MAX_UPLOAD_BYTES + 1),
    }
    for code, data in cases.items():
        refused = tc.parse(data, now=NOW)
        assert isinstance(refused, tc.Refused), code
        assert refused.code == code
    assert tc.parse(_pem(no_constraints), now=NOW) == tc.Refused(tc.NOT_A_CA, 0)
    # A SHA-1 signature can't even be made with this cryptography build, so it has no case
    # here; `_problem` still refuses one (WEAK_SIGNATURE) should an older file carry it.


def test_one_bad_certificate_refuses_the_whole_upload_and_names_its_place() -> None:
    good, _ = _cert(name="Good")
    leaf, _ = _cert(ca=False, name="Leaf")
    assert tc.parse(_pem(good) + _pem(leaf), now=NOW) == tc.Refused(tc.NOT_A_CA, 1)


def test_a_private_key_is_refused_even_beside_a_certificate() -> None:
    cert, private = _cert()
    key = private.private_bytes(  # type: ignore[attr-defined]  # a test key
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    assert tc.parse(_pem(cert) + key, now=NOW) == tc.Refused(tc.PRIVATE_KEY)


def test_the_expiry_warning_starts_thirty_days_before_the_end() -> None:
    assert tc.expiring(NOW + timedelta(days=30), NOW)
    assert not tc.expiring(NOW + timedelta(days=31), NOW)


def test_an_expired_certificate_is_expired_not_expiring() -> None:
    """Lane C's #1103 review: past its end it says Expired, never "ends within 30 days"."""
    assert tc.expired(NOW, NOW)
    assert tc.expired(NOW - timedelta(days=1), NOW)
    assert not tc.expiring(NOW - timedelta(days=1), NOW)
    assert not tc.expired(NOW + timedelta(seconds=1), NOW)


def test_the_bundle_joins_each_certificate_on_its_own_lines() -> None:
    assert tc.bundle([]) is None
    assert tc.bundle(["A", "B\n"]) == "A\nB\n"


HOME = uuid.UUID(int=1)
OTHER = uuid.UUID(int=2)


def _who(**changes: object) -> str | None:
    facts: dict[str, object] = {
        "tenant_admin": True,
        "person": True,
        "support_grant": False,
        "multi_tenant": False,
        "home_tenant_id": None,
        "tenant_id": HOME,
    }
    facts.update(changes)
    return tc.installation_admin_refusal(**facts)  # type: ignore[arg-type]  # the test's facts


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, None),  # single-tenant: its tenant admins
        ({"tenant_admin": False}, tc.NOT_INSTALLATION_ADMIN),
        ({"person": False}, tc.NOT_INSTALLATION_ADMIN),  # a service identity
        ({"support_grant": True}, tc.NOT_INSTALLATION_ADMIN),  # vendor support, even as admin
        ({"multi_tenant": True}, tc.OPERATOR_ONLY),  # no home tenant: operator commands only
        ({"multi_tenant": True, "home_tenant_id": HOME}, None),
        ({"multi_tenant": True, "home_tenant_id": OTHER}, tc.NOT_INSTALLATION_ADMIN),
        (
            {"multi_tenant": True, "home_tenant_id": HOME, "tenant_admin": False},
            tc.NOT_INSTALLATION_ADMIN,
        ),
        ({"home_tenant_id": OTHER}, None),  # single-tenant: the setting isn't needed or used
    ],
)
def test_who_may_change_the_installations_list(
    changes: dict[str, object], expected: str | None
) -> None:
    assert _who(**changes) == expected
