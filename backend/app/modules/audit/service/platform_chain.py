"""The platform audit chain (ADR-054): append, anchor, verify and purge, all through definers.

No role holds a grant on `platform_audit_entries` or its anchors: the append definer is the only
way in (its writers: `supportx_addresses`); the integrity job reads, anchors and purges through its
own definers, as `supportx_app`. Nothing here is behind an HTTP route: reading is the integrity job
and the CLI (tooling/platform_audit.py). The rules are domain/integrity.py's, unchanged: the
chain's reserved ID stands where a tenant chain has its tenant ID.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from opentelemetry import metrics
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.modules.audit.domain.integrity import (
    ChainCheck,
    ChainLink,
    Finding,
    Problem,
    anchor_message,
    check_anchor,
)
from app.modules.audit.domain.platform import (
    PLATFORM_CHAIN_ID,
    PLATFORM_CHAIN_NAME,
    PLATFORM_CODES,
)
from app.modules.audit.infra.signing import AnchorSigner, signature_valid
from app.shared.clock import Clock, system_clock

log = get_logger(__name__)
_meter = metrics.get_meter("supportx.audit")
_failures = _meter.create_counter(
    "supportx_audit_platform_verification_failures",
    description="Platform audit chain verifications that found a problem (ADR-054).",
)
PAGE = 1000


async def append(session: AsyncSession, code: str, details: Mapping[str, Any]) -> int:
    """One entry; its position. The definer checks the code and the details and computes the rest.

    The seam every platform writer uses (the sign-in address job; later platform jobs).
    """
    if code not in PLATFORM_CODES:
        msg = f"unknown platform audit code {code!r}"
        raise ValueError(msg)
    seq = await session.scalar(
        text("SELECT platform_audit_append(:code, CAST(:details AS jsonb))"),
        {"code": code, "details": json.dumps(dict(details))},
    )
    return int(seq)


def _entry(row: Mapping[str, Any]) -> dict[str, Any]:
    """A stored row as integrity.entry_content() reads it: the chain ID as tenant_id."""
    entry = dict(row)
    entry["tenant_id"] = row["chain_id"]
    entry["entry_hash"] = bytes(row["entry_hash"])
    return entry


def link_of(row: Mapping[str, Any]) -> ChainLink:
    """A stored row as the chain verifier's link."""
    return ChainLink(
        seq=int(row["seq"]),
        entry_id=row["id"],
        entry_hash=bytes(row["entry_hash"]),
        prev_hash=bytes(row["prev_hash"]),
        chain_hash=bytes(row["chain_hash"]),
        entry=_entry(row),
        personal={},
    )


async def rows(session: AsyncSession, after: int = 0) -> list[dict[str, Any]]:
    """Every kept row after `after`, in order (paged through the reading definer)."""
    found: list[dict[str, Any]] = []
    while True:
        page = (
            (
                await session.execute(
                    text("SELECT * FROM platform_audit_rows(:after, :limit)"),
                    {"after": after, "limit": PAGE},
                )
            )
            .mappings()
            .all()
        )
        found += [dict(r) for r in page]
        if len(page) < PAGE:
            return found
        after = int(page[-1]["seq"])


async def anchors(session: AsyncSession) -> list[dict[str, Any]]:
    """Every anchor, in order."""
    found = (await session.execute(text("SELECT * FROM platform_audit_anchors()"))).mappings()
    return [dict(r) for r in found.all()]


async def anchor(
    session: AsyncSession, signer: AnchorSigner, *, every: timedelta, clock: Clock = system_clock
) -> int | None:
    """Sign the newest position if it moved and the last anchor is older than `every`."""
    head = (await session.execute(text("SELECT * FROM platform_audit_head()"))).first()
    if head is None:
        return None
    seq, chain = int(head[0]), bytes(head[1])
    last = (await anchors(session))[-1:] or None
    now = clock.now()
    if last is not None and (last[0]["seq"] >= seq or now - last[0]["created_at"] < every):
        return None
    await session.execute(
        text("SELECT platform_audit_store_anchor(:seq, :hash, :at, :key, :public, :signature)"),
        {
            "seq": seq,
            "hash": chain,
            "at": now,
            "key": signer.key_id,
            "public": signer.public_key,
            "signature": signer.sign(anchor_message(PLATFORM_CHAIN_ID, seq, chain, now)),
        },
    )
    return seq


@dataclass(frozen=True)
class PlatformVerification:
    """One verification of the kept chain."""

    checked: int
    finding: Finding | None


def verify_rows(
    kept: Sequence[Mapping[str, Any]],
    anchor_rows: Sequence[Mapping[str, Any]],
    trusted: Mapping[str, bytes],
) -> PlatformVerification:
    """The kept rows and their anchors, as the tenant chain is checked (pure: no I/O).

    After a purge the chain starts at its oldest kept row, whose previous hash is trusted only
    because an anchor at or after it still matches (anchor before purge, ADR-054).
    """
    if not kept:
        return PlatformVerification(0, None)
    first = kept[0]
    check = ChainCheck(PLATFORM_CHAIN_ID, int(first["seq"]), bytes(first["prev_hash"]))
    hashes: dict[int, bytes] = {}
    for row in kept:
        if not check.feed(link_of(row)):
            return PlatformVerification(check.checked, check.finding)
        hashes[int(row["seq"])] = bytes(row["chain_hash"])
    last_seq = int(kept[-1]["seq"])
    for row in anchor_rows:
        if int(row["seq"]) < int(first["seq"]):
            continue  # its rows were purged after it was made
        public = trusted.get(str(row["key_id"]))
        message = anchor_message(
            PLATFORM_CHAIN_ID, int(row["seq"]), bytes(row["chain_hash"]), row["created_at"]
        )
        if (
            public is None
            or public != bytes(row["public_key"])
            or not signature_valid(public, message, bytes(row["signature"]))
        ):
            return PlatformVerification(
                check.checked, Finding(int(row["seq"]), None, Problem.ANCHOR_SIGNATURE)
            )
        problem = check_anchor(hashes, int(row["seq"]), bytes(row["chain_hash"]), last_seq)
        if problem is not None:
            return PlatformVerification(check.checked, Finding(int(row["seq"]), None, problem))
    return PlatformVerification(check.checked, None)


async def verify(session: AsyncSession, trusted: Mapping[str, bytes]) -> PlatformVerification:
    """Verify the kept platform chain; a problem raises the integrity alert (log and metric)."""
    result = verify_rows(await rows(session), await anchors(session), trusted)
    if result.finding is not None:
        _failures.add(1, {"chain": PLATFORM_CHAIN_NAME, "problem": result.finding.problem.value})
        log.error(
            "audit_verification_failed",
            chain=PLATFORM_CHAIN_NAME,
            problem=result.finding.problem.value,
            first_broken_seq=result.finding.seq,
        )
    return result


async def purge(session: AsyncSession) -> int:
    """Rows past the platform retention, by the definer's own rules (ADR-054, lane C).

    The retention is its constant (`PLATFORM_RETENTION_DAYS`); only rows it has just re-verified
    go; never the newest anchored segment; and `platform_audit.purged` is appended first.
    """
    gone = await session.scalar(text("SELECT platform_audit_purge()"))
    return int(gone or 0)


__all__ = [
    "PLATFORM_CHAIN_ID",
    "PlatformVerification",
    "anchor",
    "anchors",
    "append",
    "link_of",
    "purge",
    "rows",
    "verify",
    "verify_rows",
]
