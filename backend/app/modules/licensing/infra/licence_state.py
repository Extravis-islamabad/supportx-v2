"""The licence state (WP-013 S2b-3; 0242): read and written through its three definers only.

`licence_state` is a platform table no runtime role may touch directly (ADR-054's pattern,
tooling/rls_guard.py `DEFINER_ONLY_TABLES`); the app role holds EXECUTE on `licence_state_get()`,
`licence_state_put_document(...)` and `licence_state_put_decision(...)` alone. None takes tenant
input, so this works in any session (no `app.tenant_id` needed).

The definer computes the document's SHA-256 itself (lane C): a caller never supplies it.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

MAX_DOCUMENT_BYTES = 65536  # as 0242's CHECK and definer


@dataclass(frozen=True)
class LicenceState:
    """The accepted licence (if any) and the licence check's last decision (if any)."""

    document: bytes | None = None
    document_sha256: str | None = None
    uploaded_at: datetime | None = None
    uploaded_by: uuid.UUID | None = None
    uploaded_tenant: uuid.UUID | None = None
    stamp: str | None = None  # LicenceStamp.text() of the accepted licence
    last_state: str | None = None  # active | grace | read_only
    last_reasons: tuple[str, ...] = field(default_factory=tuple)
    decided_at: datetime | None = None


async def read(session: AsyncSession) -> LicenceState | None:
    """The state, or None before the first import or check."""
    row = (
        await session.execute(
            text(
                "SELECT document, document_sha256, uploaded_at, uploaded_by, uploaded_tenant,"
                " stamp, last_state, last_reasons, decided_at FROM licence_state_get()"
            )
        )
    ).first()
    if row is None:
        return None
    return LicenceState(
        document=bytes(row.document) if row.document is not None else None,
        document_sha256=row.document_sha256,
        uploaded_at=row.uploaded_at,
        uploaded_by=row.uploaded_by,
        uploaded_tenant=row.uploaded_tenant,
        stamp=row.stamp,
        last_state=row.last_state,
        last_reasons=tuple(row.last_reasons or ()),
        decided_at=row.decided_at,
    )


async def put_document(
    session: AsyncSession,
    document: bytes,
    stamp: str,
    *,
    uploaded_by: uuid.UUID | None = None,
    uploaded_tenant: uuid.UUID | None = None,
) -> None:
    """Store an ACCEPTED licence (the caller verified it and checked its order first)."""
    await session.execute(
        text("SELECT licence_state_put_document(:document, :stamp, :by, :tenant)"),
        {"document": document, "stamp": stamp, "by": uploaded_by, "tenant": uploaded_tenant},
    )


async def put_decision(session: AsyncSession, state: str, reasons: Sequence[str]) -> None:
    """Store the licence check's decision (codes only)."""
    await session.execute(
        text("SELECT licence_state_put_decision(:state, :reasons)"),
        {"state": state, "reasons": list(reasons)},
    )
