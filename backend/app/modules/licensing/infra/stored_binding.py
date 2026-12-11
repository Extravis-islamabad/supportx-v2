"""The licence worker's stored decision, as an API process reads it (WP-013 S2b-3; lane C).

API processes never read the installation key, so they never decide the binding: they read what
the licence worker stored (`licence_state`, `licence_installation`) through their own platform
session, at most every `REFRESH` (30 s), one read for all concurrent requests, and apply it with
`domain/stored_decision.apply`. A failed read keeps the last state this process knew; a cold
start with none is grace, never plain active (lane C, 12-11).
"""

import asyncio
from dataclasses import dataclass
from datetime import datetime

from app.core.database import Database
from app.core.logging import get_logger
from app.modules.licensing.domain.stored_decision import REFRESH, Applied, Read, Stored, apply
from app.modules.licensing.infra import installation, licence_state

log = get_logger(__name__)


@dataclass(frozen=True)
class Current:
    """The binding's effect now, and the stored licence (if any) with its hash."""

    applied: Applied
    document: bytes | None
    document_sha256: str | None


class StoredBinding:
    """Reads and applies the stored decision; refreshed at most every 30 seconds."""

    def __init__(self, database: Database) -> None:
        self._database = database
        self._lock = asyncio.Lock()
        self._current: Current | None = None
        self._read_at: datetime | None = None
        self._failed_logged = False

    async def current(self, now: datetime) -> Current:
        """The binding's effect at `now` (re-read when the last read is 30 s old or more)."""
        fresh = self._fresh(now)
        if fresh is not None:
            return fresh
        async with self._lock:  # one read covers every request waiting on it
            fresh = self._fresh(now)
            if fresh is not None:
                return fresh
            self._current = await self._read(now)
            self._read_at = now
            return self._current

    def _fresh(self, now: datetime) -> Current | None:
        """The last read, while it is younger than `REFRESH`."""
        if self._current is None or self._read_at is None or now - self._read_at >= REFRESH:
            return None
        return self._current

    async def _read(self, now: datetime) -> Current:
        last = self._current.applied if self._current is not None else None
        try:
            async with self._database.platform_session() as session:
                record = await installation.read(session)
                state = await licence_state.read(session)
        except Exception as error:  # noqa: BLE001 - a failed read never decides the state
            if not self._failed_logged:
                log.warning("licence_state_unreadable", error=type(error).__name__)
                self._failed_logged = True
            applied = apply(
                activated=True if last is not None else self._activated_guess(),
                read=Read.UNREADABLE,
                stored=None,
                last_known=last,
                mismatch_since=None,
                now=now,
            )
            kept = self._current
            return Current(
                applied,
                kept.document if kept else None,
                kept.document_sha256 if kept else None,
            )
        self._failed_logged = False
        stored = (
            None
            if state is None
            else Stored(state.last_state, state.last_reasons, state.decided_at, state.uploaded_at)
        )
        applied = apply(
            activated=record is not None,
            read=Read.MISSING if state is None else Read.FOUND,
            stored=stored,
            last_known=last,
            mismatch_since=record.mismatch_since if record is not None else None,
            now=now,
        )
        return Current(
            applied,
            state.document if state is not None else None,
            state.document_sha256 if state is not None else None,
        )

    def _activated_guess(self) -> bool:
        """A cold start that can't read the database: treat it as activated (grace, not active).

        Lane C: an unreadable row at a cold start is grace (`licence_unverified`), never plain
        active. Before activation that costs nothing: grace still writes, and the next successful
        read (no installation) clears it.
        """
        return True
