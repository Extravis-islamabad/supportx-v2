"""The activation request (WP-013 S2b-2): the shape licence-draft checks, signed, hashes only."""

import json
from datetime import UTC, datetime

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.modules.licensing.domain.activation import (
    ActivationError,
    build_request,
    check_request,
)

HASH = "h:" + "0a" * 32
NOW = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)


def _key() -> tuple[Ed25519PrivateKey, bytes]:
    private = Ed25519PrivateKey.generate()  # a fresh key per run: none is ever committed
    public = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return private, public


def _verify(public: bytes, signature: bytes, message: bytes) -> bool:
    try:
        Ed25519PublicKey.from_public_bytes(public).verify(signature, message)
    except InvalidSignature:
        return False
    return True


def _request() -> dict[str, object]:
    private, public = _key()
    return build_request(
        installation_id="0b9c4f1e-7d2a-4c11-9e21-5a6b7c8d9e21",
        cluster_uid_hash=HASH,
        public_key=public,
        sign=private.sign,
        now=NOW,
    )


def test_the_request_has_licence_drafts_shape_and_verifies() -> None:
    request = _request()
    assert set(request) == {
        "format",
        "version",
        "installation_id",
        "fingerprint",
        "installation_public_key",
        "created_at",
        "signature",
    }
    assert request["fingerprint"] == {"algo": "k8s-v1", "components": {"cluster_uid": HASH}}
    assert request["created_at"] == "2026-12-10T09:30:00Z"
    check_request(request, _verify)  # whole: no exception


def test_an_edited_request_does_not_verify() -> None:
    request = _request()
    request["installation_id"] = "another-installation"
    with pytest.raises(ActivationError, match="signature_invalid"):
        check_request(request, _verify)


def test_only_hashes_leave_the_install() -> None:
    text = json.dumps(_request())
    assert "6f0c1d2e" not in text  # no raw UID could be there: only the salted hash was given
    with pytest.raises(ActivationError, match="cluster_unverified"):
        build_request(
            installation_id="x",
            cluster_uid_hash="6f0c1d2e-3a4b-4c5d-8e9f-0a1b2c3d4e5f",  # a raw UID: refused
            public_key=b"\x01" * 32,
            sign=lambda _m: b"\x00" * 64,
            now=NOW,
        )


def test_an_unread_cluster_cannot_be_activated() -> None:
    with pytest.raises(ActivationError, match="cluster_unverified"):
        build_request(
            installation_id="x",
            cluster_uid_hash=None,
            public_key=b"\x01" * 32,
            sign=lambda _m: b"\x00" * 64,
            now=NOW,
        )
