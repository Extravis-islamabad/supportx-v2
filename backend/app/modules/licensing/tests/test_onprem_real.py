"""The provider against the REAL licence core wheel (WP-013, ADR-057).

Skipped where the wheel is not installed (every public CI job and dev machine); the `licence core`
job in CI (merge queue and main only) installs the SHA-256-pinned release wheel and sets
SUPPORTX_LICENCE_CORE_REQUIRED=1, so there a missing wheel fails instead of skipping. The dev-test
key pair is made here at run time: a release wheel must refuse what it signs.
"""

import base64
import json
import os
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.modules.licensing.domain.licence import LicenceRejectedError
from app.modules.licensing.infra.onprem import LicenceCoreVerifier, load_core
from app.modules.licensing.infra.providers import LicenceFileProvider, NoInstallationCheck

CORE = load_core()
if CORE is None:
    if os.environ.get("SUPPORTX_LICENCE_CORE_REQUIRED") == "1":
        msg = "SUPPORTX_LICENCE_CORE_REQUIRED=1 but the supportx_licence wheel is not installed"
        raise RuntimeError(msg)
    pytest.skip("the licence core wheel is not installed here", allow_module_level=True)

FIELDS: dict[str, Any] = {
    "licence_id": "LIC-REAL-1",
    "customer": "Example Bank",
    "installation_id": "0b9c4f1e-7d2a-4c11-9e21-5a6b7c8d9e21",
    "edition": "professional",
    "issued_at": "2027-01-10",
    "expires_at": "2028-01-09",
}


def _canonical(fields: dict[str, Any]) -> bytes:
    return json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _signed(key: Ed25519PrivateKey, key_id: str) -> bytes:
    signature = base64.b64encode(key.sign(_canonical(FIELDS))).decode()
    return json.dumps({**FIELDS, "signature": f"ed25519:{key_id}:{signature}"}).encode()


def _public(key: Ed25519PrivateKey) -> str:
    raw = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return base64.b64encode(raw).decode()


def _refusal(verifier: LicenceCoreVerifier, raw: bytes) -> str:
    with pytest.raises(LicenceRejectedError) as caught:
        verifier.verify(raw)
    return caught.value.reason


def test_the_pinned_wheel_is_a_release_build_with_the_production_key() -> None:
    assert CORE is not None
    assert CORE.build_profile() == "release"
    assert "prod-2026" in CORE.key_ids()  # type: ignore[attr-defined]  # the stub's, not used here


def test_a_release_wheel_refuses_a_runtime_dev_key_even_when_allowed_to_try() -> None:
    key = Ed25519PrivateKey.generate()
    # Even a dev-profile verifier hands the key over, and the release wheel ignores it.
    verifier = LicenceCoreVerifier(
        CORE, allow_unsigned=False, allow_dev_core=True, dev_public_key=_public(key)
    )
    assert _refusal(verifier, _signed(key, "dev-test")) == "signature_unknown_key"
    assert _refusal(verifier, _signed(key, "prod-2026")) == "signature_invalid"


def test_the_cores_refusal_codes_reach_the_provider(tmp_path: Path) -> None:
    verifier = LicenceCoreVerifier(CORE, allow_unsigned=False, allow_dev_core=False)
    assert _refusal(verifier, json.dumps(FIELDS).encode()) == "licence_unsigned"
    assert _refusal(verifier, b"{") == "licence_malformed"
    malformed = json.dumps({**FIELDS, "signature": "ed25519:prod-2026:nope"}).encode()
    assert _refusal(verifier, malformed) == "signature_malformed"
    path = tmp_path / "licence.json"
    path.write_bytes(_signed(Ed25519PrivateKey.generate(), "prod-2026"))
    provider = LicenceFileProvider(path, verifier=verifier, installation=NoInstallationCheck())
    assert provider.refusal == "signature_invalid"
