"""The import core's events (ADR-061 §4): IDs, codes and counts only, never row content.

Registered by the system module (as the files and mail events are).
"""

import uuid
from typing import ClassVar

from app.shared.events import DomainEvent


class ImportRunChanged(DomainEvent):
    """A run moved on: queued, a batch done, checked, done, failed or cancelled.

    Its actor's own channel and the run's channel hear it (the run screen moves live); the
    counts are numbers only.
    """

    event_type: ClassVar[str] = "system.import_run.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "import_run"

    run_id: uuid.UUID
    target: str
    actor_id: uuid.UUID
    status: str
    processed: int
    total: int | None
    awaiting_review: int
    version: int


class ImportRowDecided(DomainEvent):
    """A person decided a reviewed row (accept, merge, reject): the review queue moves on."""

    event_type: ClassVar[str] = "system.import_row.decided"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "import_run"

    run_id: uuid.UUID
    row_id: uuid.UUID
    decision: str
    decided_by: uuid.UUID


EVENTS = (ImportRunChanged, ImportRowDecided)

__all__ = ["EVENTS", "ImportRowDecided", "ImportRunChanged"]
