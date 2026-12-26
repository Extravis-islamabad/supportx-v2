"""Event contracts of discovery (WP-065 I1; ADR-059). IDs, codes and field names only.

A run's progress is the shared core's `system.import_run.changed` (ADR-061 §4): discovery keeps
no run event of its own.
"""

import uuid
from typing import ClassVar, Literal

from pydantic import Field

from app.shared.events import DomainEvent

SourceChange = Literal[
    "added", "changed", "removed", "restored", "credential_set", "run_as_changed"
]


class ImportSourceChanged(DomainEvent):
    """An import source was added, changed, removed or restored (never its credential).

    `fields` names what an edit changed (never a value); empty for the other changes.
    """

    event_type: ClassVar[str] = "discovery.import_source.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "import_source"

    source_id: uuid.UUID
    change: SourceChange
    fields: list[str] = Field(default_factory=list)
    version: int


PickupOutcome = Literal["claimed", "imported", "failed", "checked", "duplicate", "refused"]


class PickupFileChanged(DomainEvent):
    """A folder source's file was claimed, finished, found a duplicate or refused (D-248).

    IDs and the outcome code only: never the file's name, size or content.
    """

    event_type: ClassVar[str] = "discovery.pickup_file.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "import_source"

    source_id: uuid.UUID
    file_id: uuid.UUID
    outcome: PickupOutcome
    version: int


EVENTS: tuple[type[DomainEvent], ...] = (ImportSourceChanged, PickupFileChanged)

__all__ = ["EVENTS", "ImportSourceChanged", "PickupFileChanged", "PickupOutcome", "SourceChange"]
