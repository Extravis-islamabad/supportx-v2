"""ADR-054 condition 4: an anchor names its chain, so one signed for the platform chain can't be
replayed against a tenant chain (or the other way round). Pure: no database."""

import base64
import os
import uuid
from datetime import UTC, datetime

from app.modules.audit.domain.integrity import (
    GENESIS_HASH,
    Problem,
    anchor_message,
    chain_hash,
    entry_hash,
)
from app.modules.audit.domain.platform import PLATFORM_CHAIN_ID
from app.modules.audit.infra.signing import LocalSigner, signature_valid
from app.modules.audit.service.platform_chain import verify_rows

SIGNER = LocalSigner.from_config("k1:" + base64.b64encode(os.urandom(32)).decode())


def test_a_platform_anchor_does_not_verify_against_a_tenant_chain() -> None:
    chain, at = bytes(range(32)), datetime(2026, 11, 30, tzinfo=UTC)
    signed = SIGNER.sign(anchor_message(PLATFORM_CHAIN_ID, 7, chain, at))
    assert signature_valid(
        SIGNER.public_key, anchor_message(PLATFORM_CHAIN_ID, 7, chain, at), signed
    )
    tenant = uuid.uuid4()
    assert not signature_valid(SIGNER.public_key, anchor_message(tenant, 7, chain, at), signed)


def _chain_of_one() -> dict[str, object]:
    """One genuine platform entry, hashed by integrity.py itself."""
    at = datetime(2026, 11, 30, 10, tzinfo=UTC)
    row: dict[str, object] = {
        "chain_id": PLATFORM_CHAIN_ID, "seq": 1, "id": uuid.uuid4(), "occurred_at": at,
        "action": "identity.sign_in_addresses_run", "category": "security",
        "module": "identity_access", "outcome": "success", "actor_type": "system",
        "object_type": "platform", "details": {"mode": "cron"}, "prev_hash": GENESIS_HASH,
    }  # fmt: skip
    entry = entry_hash({**row, "tenant_id": PLATFORM_CHAIN_ID})
    row["entry_hash"] = entry
    row["chain_hash"] = chain_hash(PLATFORM_CHAIN_ID, 1, GENESIS_HASH, entry)
    return row


def _anchor_by(signer: LocalSigner, row: dict[str, object]) -> dict[str, object]:
    at = datetime(2026, 11, 30, 11, tzinfo=UTC)
    chain = row["chain_hash"]
    assert isinstance(chain, bytes)
    return {
        "seq": 1, "chain_hash": chain, "created_at": at, "key_id": signer.key_id,
        "public_key": signer.public_key,
        "signature": signer.sign(anchor_message(PLATFORM_CHAIN_ID, 1, chain, at)),
    }  # fmt: skip


def test_the_verifier_trusts_only_configured_keys_never_the_stored_one() -> None:
    """Lane C: store_anchor is first-writer-wins, so a forged first anchor must FAIL verification.
    The platform verifier checks the configured key for the anchor's key ID (`trusted.get`), not
    the public key stored beside it."""
    row = _chain_of_one()
    trusted = {SIGNER.key_id: SIGNER.public_key}
    assert verify_rows([row], [_anchor_by(SIGNER, row)], trusted).finding is None
    forger = LocalSigner.from_config(
        f"{SIGNER.key_id}:" + base64.b64encode(os.urandom(32)).decode()
    )  # the same key ID, its own key, its own valid signature stored beside it
    found = verify_rows([row], [_anchor_by(forger, row)], trusted).finding
    assert found is not None
    assert found.problem == Problem.ANCHOR_SIGNATURE
    unknown = LocalSigner.from_config("other:" + base64.b64encode(os.urandom(32)).decode())
    found = verify_rows([row], [_anchor_by(unknown, row)], trusted).finding
    assert found is not None
    assert found.problem == Problem.ANCHOR_SIGNATURE
