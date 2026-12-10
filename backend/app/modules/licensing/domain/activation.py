"""The activation request (WP-013 S2b-2; D-213, D-214). Pure: no I/O, no key handling.

What an install sends Extravis to be licensed. `licence-draft` (licence core v0.2.0's tool, on
the product owner's Mac) checks exactly this shape, then drafts a licence bound to it:

    {"format": "supportx-activation-request", "version": 1,
     "installation_id": "<uuid>",
     "fingerprint": {"algo": "k8s-v1", "components": {"cluster_uid": "h:<64 hex>"}},
     "installation_public_key": "<base64, 32 bytes>",
     "created_at": "<ISO 8601 UTC>",
     "signature": "<base64 Ed25519 over the canonical JSON of every other field>"}

The canonical JSON is `licence.signed_payload`'s, byte for byte the licence core's. The signature
proves only that the file is whole and comes from the holder of the installation key; Extravis
still reads the installation ID and fingerprint before signing a licence. Only salted hashes
leave the install, never a raw cluster UID or hardware value.
"""

import base64
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from app.modules.licensing.domain.licence import signed_payload

FORMAT = "supportx-activation-request"
VERSION = 1
HASH = re.compile(r"^h:[0-9a-f]{64}$")

Signer = Callable[[bytes], bytes]  # the installation key's Ed25519 sign (64-byte signature)


class ActivationError(ValueError):
    """The request can't be built or doesn't hold; `args[0]` is a stable code."""


def fingerprint_of(cluster_uid_hash: str | None) -> dict[str, Any]:
    """The k8s-v1 fingerprint; an unread cluster identity can't be activated."""
    if cluster_uid_hash is None or not HASH.fullmatch(cluster_uid_hash):
        # Activation binds the licence to the cluster: without a UID read, nothing to bind.
        msg = "cluster_unverified"
        raise ActivationError(msg)
    return {"algo": "k8s-v1", "components": {"cluster_uid": cluster_uid_hash}}


def build_request(
    *,
    installation_id: str,
    cluster_uid_hash: str | None,
    public_key: bytes,
    sign: Signer,
    now: datetime,
) -> dict[str, Any]:
    """The signed activation request."""
    if len(public_key) != 32:  # noqa: PLR2004 - an Ed25519 public key
        msg = "bad_public_key"
        raise ActivationError(msg)
    request: dict[str, Any] = {
        "format": FORMAT,
        "version": VERSION,
        "installation_id": installation_id,
        "fingerprint": fingerprint_of(cluster_uid_hash),
        "installation_public_key": base64.b64encode(public_key).decode(),
        "created_at": now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    signature = sign(signed_payload(request))
    if len(signature) != 64:  # noqa: PLR2004 - an Ed25519 signature
        msg = "bad_signature"
        raise ActivationError(msg)
    request["signature"] = base64.b64encode(signature).decode()
    return request


def check_request(request: dict[str, Any], verify: Callable[[bytes, bytes, bytes], bool]) -> None:
    """Refuse a request that isn't whole: `verify(public_key, signature, message)`."""
    if request.get("format") != FORMAT or request.get("version") != VERSION:
        msg = "not_a_request"
        raise ActivationError(msg)
    try:
        public_key = base64.b64decode(request["installation_public_key"], validate=True)
        signature = base64.b64decode(request["signature"], validate=True)
    except (KeyError, ValueError) as exc:
        msg = "not_a_request"
        raise ActivationError(msg) from exc
    if not verify(public_key, signature, signed_payload(request)):
        msg = "signature_invalid"
        raise ActivationError(msg)
