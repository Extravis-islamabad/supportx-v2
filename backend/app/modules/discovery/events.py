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


EVENTS: tuple[type[DomainEvent], ...] = (ImportSourceChanged,)

__all__ = ["EVENTS", "ImportSourceChanged", "SourceChange"]
