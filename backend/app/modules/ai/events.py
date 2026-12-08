"""Events of the ai module (WP-037, 038). Payloads carry IDs and names, never text or prompts."""

import uuid
from typing import ClassVar

from app.shared.events import DomainEvent


class AiSettingsChanged(DomainEvent):
    """The tenant's AI switches or retention changed: screens hide or show AI features live."""

    event_type: ClassVar[str] = "ai.settings.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "ai_settings"

    changed_fields: list[str]


class AiSummaryChanged(DomainEvent):
    """A record's conversation summary was made or became stale: its page refetches it."""

    event_type: ClassVar[str] = "ai.summary.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "ai_summary"

    record_type: str
    record_id: uuid.UUID
    stale: bool


class AiCallLogged(DomainEvent):
    """A call was written to the AI log, or its outcome or rating was given (WP-059a S4).

    The call's ID only, never its feature, person, text or outcome: the log page refetches
    through the API, which checks `ai.view_logs` again (rule b, rule c; #667 review).
    """

    event_type: ClassVar[str] = "ai.call.logged"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "ai_call"

    call_id: uuid.UUID


EVENTS: tuple[type[DomainEvent], ...] = (AiSettingsChanged, AiSummaryChanged, AiCallLogged)
