"""The installation record (WP-013 S2b; 0238): read and written through its two definers only.

`licence_installation` is a platform table no runtime role may touch directly (ADR-054's pattern,
tooling/rls_guard.py `DEFINER_ONLY_TABLES`); the app role holds EXECUTE on
`licence_installation_get()` and `licence_installation_record(...)` alone. Neither takes tenant
input, so this works in any session (no `app.tenant_id` needed).
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class InstallationRecord:
    """The one installation this database was activated as."""

    installation_id: uuid.UUID
    public_key: bytes  # the installation key's Ed25519 public key (32 bytes)
    last_seen: str | None  # the database's copy of the signed last-seen seal
    mismatch_since: datetime | None  # when the cluster first could not be verified
    cluster_uid_hash: str | None  # the activation's salted cluster hash, never the raw UID


async def read(session: AsyncSession) -> InstallationRecord | None:
    """The installation, or None before `activation init`."""
    row = (
        await session.execute(
            text(
                "SELECT installation_id, public_key, last_seen, mismatch_since, cluster_uid_hash"
                " FROM licence_installation_get()"
            )
        )
    ).first()
    if row is None:
        return None
    return InstallationRecord(
        installation_id=row.installation_id,
        public_key=bytes(row.public_key),
        last_seen=row.last_seen,
        mismatch_since=row.mismatch_since,
        cluster_uid_hash=row.cluster_uid_hash,
    )


async def record(session: AsyncSession, installation: InstallationRecord) -> None:
    """Create the installation, or update it; another installation ID is refused (23505)."""
    await session.execute(
        text(
            "SELECT licence_installation_record(:installation_id, :public_key, :last_seen,"
            " :mismatch_since, :cluster_uid_hash)"
        ),
        {
            "installation_id": installation.installation_id,
            "public_key": installation.public_key,
            "last_seen": installation.last_seen,
            "mismatch_since": installation.mismatch_since,
            "cluster_uid_hash": installation.cluster_uid_hash,
        },
    )
