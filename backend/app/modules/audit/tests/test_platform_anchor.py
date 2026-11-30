"""ADR-054 condition 4: an anchor names its chain, so one signed for the platform chain can't be
replayed against a tenant chain (or the other way round). Pure: no database."""

import base64
import os
import uuid
from datetime import UTC, datetime

from app.modules.audit.domain.integrity import anchor_message
from app.modules.audit.domain.platform import PLATFORM_CHAIN_ID
from app.modules.audit.infra.signing import LocalSigner, signature_valid

SIGNER = LocalSigner.from_config("k1:" + base64.b64encode(os.urandom(32)).decode())


def test_a_platform_anchor_does_not_verify_against_a_tenant_chain() -> None:
    chain, at = bytes(range(32)), datetime(2026, 11, 30, tzinfo=UTC)
    signed = SIGNER.sign(anchor_message(PLATFORM_CHAIN_ID, 7, chain, at))
    assert signature_valid(
        SIGNER.public_key, anchor_message(PLATFORM_CHAIN_ID, 7, chain, at), signed
    )
    tenant = uuid.uuid4()
    assert not signature_valid(SIGNER.public_key, anchor_message(tenant, 7, chain, at), signed)
