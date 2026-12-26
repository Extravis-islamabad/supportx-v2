"""Trusted certificates: which uploads may be trusted (D-250, Haider 12-25). Pure, no I/O.

An installation admin uploads their organisation's internal CA certificates (PEM or DER, one or
several), and every outbound connection then trusts them beside the system's public CAs. Only a
certificate authority is accepted: a server's own certificate would pin one host, and trusting
an arbitrary leaf is not what this is for. Each refusal is one code the console explains.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import dsa, ec, ed448, ed25519, rsa
from cryptography.x509.oid import NameOID

MAX_CERTIFICATES = 20  # in the installation's list at once
MAX_UPLOAD_BYTES = 64 * 1024  # one upload (a bundle of a few CAs is a few kilobytes)
EXPIRY_WARNING = timedelta(days=30)
MIN_RSA_BITS = 2048
MIN_EC_BITS = 256
PEM_BEGIN = b"-----BEGIN CERTIFICATE-----"
PRIVATE_KEY_MARK = b"PRIVATE KEY-----"

# Refusal codes (errors.field.<code>).
NOT_A_CERTIFICATE = "trusted_certificate_unreadable"
PRIVATE_KEY = "trusted_certificate_private_key"
NOT_A_CA = "trusted_certificate_not_ca"
EXPIRED = "trusted_certificate_expired"
NOT_YET_VALID = "trusted_certificate_not_yet_valid"
WEAK_KEY = "trusted_certificate_weak_key"
WEAK_SIGNATURE = "trusted_certificate_weak_signature"
TOO_LARGE = "trusted_certificate_too_large"
EMPTY = "trusted_certificate_empty"
NOT_INSTALLATION_ADMIN = "trusted_certificates_installation_admin_only"
OPERATOR_ONLY = "trusted_certificates_operator_only"


@dataclass(frozen=True)
class Parsed:
    """One accepted CA certificate, as the console shows it and the store keeps it."""

    pem: str
    fingerprint: str  # SHA-256, upper-case hex pairs joined by ":" (as browsers show it)
    subject: str
    issuer: str
    not_before: datetime
    not_after: datetime


@dataclass(frozen=True)
class Refused:
    """Why an upload (or one certificate in it, `index` from 0) can't be trusted."""

    code: str
    index: int | None = None


def _name(name: x509.Name) -> str:
    common = name.get_attributes_for_oid(NameOID.COMMON_NAME)
    return str(common[0].value) if common else name.rfc4514_string()


def _fingerprint(cert: x509.Certificate) -> str:
    digest = cert.fingerprint(hashes.SHA256()).hex()
    return ":".join(digest[i : i + 2] for i in range(0, len(digest), 2)).upper()


def _load(data: bytes) -> list[x509.Certificate] | Refused:
    if PRIVATE_KEY_MARK in data:
        return Refused(PRIVATE_KEY)  # never accept (or keep) a key, even beside a certificate
    try:
        if PEM_BEGIN in data:
            return list(x509.load_pem_x509_certificates(data))
        return [x509.load_der_x509_certificate(data)]
    except ValueError:
        return Refused(NOT_A_CERTIFICATE)


def _key_problem(cert: x509.Certificate) -> str | None:
    key = cert.public_key()
    if isinstance(key, rsa.RSAPublicKey):
        return WEAK_KEY if key.key_size < MIN_RSA_BITS else None
    if isinstance(key, ec.EllipticCurvePublicKey):
        return WEAK_KEY if key.curve.key_size < MIN_EC_BITS else None
    if isinstance(key, ed25519.Ed25519PublicKey | ed448.Ed448PublicKey):
        return None
    if isinstance(key, dsa.DSAPublicKey):
        return WEAK_KEY  # DSA isn't used for TLS any more
    return WEAK_KEY


def _problem(cert: x509.Certificate, now: datetime) -> str | None:
    try:
        constraints = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
    except x509.ExtensionNotFound:
        return NOT_A_CA
    if not constraints.ca:
        return NOT_A_CA
    if cert.not_valid_after_utc <= now:
        return EXPIRED
    if cert.not_valid_before_utc > now:
        return NOT_YET_VALID
    signed = cert.signature_hash_algorithm
    if isinstance(signed, hashes.SHA1 | hashes.MD5):
        return WEAK_SIGNATURE
    return _key_problem(cert)


def parse(data: bytes, *, now: datetime | None = None) -> list[Parsed] | Refused:
    """The upload's CA certificates, each checked; the first refusal stops it (nothing is kept)."""
    if not data.strip():
        return Refused(EMPTY)
    if len(data) > MAX_UPLOAD_BYTES:
        return Refused(TOO_LARGE)
    loaded = _load(data)
    if isinstance(loaded, Refused):
        return loaded
    if not loaded:
        return Refused(NOT_A_CERTIFICATE)
    moment = now or datetime.now(UTC)
    accepted: list[Parsed] = []
    for index, cert in enumerate(loaded):
        problem = _problem(cert, moment)
        if problem is not None:
            return Refused(problem, index)
        accepted.append(
            Parsed(
                pem=cert.public_bytes(serialization.Encoding.PEM).decode("ascii"),
                fingerprint=_fingerprint(cert),
                subject=_name(cert.subject),
                issuer=_name(cert.issuer),
                not_before=cert.not_valid_before_utc,
                not_after=cert.not_valid_after_utc,
            )
        )
    return accepted


def expired(not_after: datetime, now: datetime) -> bool:
    """Past its end: trusted no more by any connection's check (lane C's #1103 review)."""
    return not_after <= now


def expiring(not_after: datetime, now: datetime) -> bool:
    """Still valid, but within the warning window (30 days) of its end; never once expired."""
    return not expired(not_after, now) and not_after - now <= EXPIRY_WARNING


def bundle(pems: list[str]) -> str | None:
    """The certificates as one PEM bundle for an SSL context, or None when there are none."""
    joined = "".join(p if p.endswith("\n") else p + "\n" for p in pems)
    return joined or None


def installation_admin_refusal(  # noqa: PLR0913 - one fact each, all keyword-only
    *,
    tenant_admin: bool,
    person: bool,
    support_grant: bool,
    multi_tenant: bool,
    home_tenant_id: uuid.UUID | None,
    tenant_id: uuid.UUID,
) -> str | None:
    """Why this caller may not change the installation's list, or None (Haider 12-25, D-250).

    The list is installation-wide, so only the organisation that runs the installation decides
    it: a single-tenant installation's tenant admins; on a multi-tenant one, the home tenant's
    (`SUPPORTX_HOME_TENANT_ID`), and with none set, nobody in the console (the operator's
    `supportx-install trust add`). Never a service identity or a vendor support account.
    """
    if not person or support_grant or not tenant_admin:
        return NOT_INSTALLATION_ADMIN
    if not multi_tenant:
        return None
    if home_tenant_id is None:
        return OPERATOR_ONLY
    return None if tenant_id == home_tenant_id else NOT_INSTALLATION_ADMIN
