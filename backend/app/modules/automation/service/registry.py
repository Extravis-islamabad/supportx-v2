"""Record types that automation works on (WP-029; REQ-RUL-008 shape, incidents first).

A module registers each of its record types once, at import: which fields rules may test and
set (with custom fields), and how to check values a rule would set *now* (a group made inactive
since the rule was saved). The engine never reads the module's tables itself (CLAUDE.md rule e).
"""

import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.automation.domain.rules import JsonValue, RuleField
from app.modules.automation.domain.triggers import (
    WORK_ITEM_EVENTS,
    TriggerActionKind,
    TriggerEvent,
)
from app.modules.identity_access import Subject
from app.shared.events import EventEnvelope

FieldsProvider = Callable[[AsyncSession], Awaitable[Mapping[str, RuleField]]]
# field → problem code for the values given (only fields with a problem are returned).
ValueChecker = Callable[[AsyncSession, Mapping[str, JsonValue]], Awaitable[Mapping[str, str]]]


# The owning module's own access check, as the person (one policy layer, §11.2).
RecordEditCheck = Callable[[AsyncSession, Subject, uuid.UUID], Awaitable[bool]]
# Whether a person may see the record (its type's own view rule): a test run reads its facts.
RecordViewCheck = Callable[[AsyncSession, Subject, uuid.UUID], Awaitable[bool]]
# Records' display IDs and subjects by ID (the overview names a run's record, WP-048b S5a). Only
# ever shown for records the viewer may see (RecordViewCheck first).
RecordLabeler = Callable[
    [AsyncSession, Sequence[uuid.UUID]], Awaitable[Mapping[uuid.UUID, tuple[str, str]]]
]
# The record and the stopped instance.
WorkflowCloser = Callable[[AsyncSession, uuid.UUID, uuid.UUID], Awaitable[None]]
# WP-047a S4 (REQ-SR-044): a trigger's ad hoc ask. The record, the trigger, the approvers (as an
# approval node's: user_ids, group_ids, roles) and the rule; what came of it ("applied", or a
# code the run log keeps: approval_pending, record_closed).
ApprovalAsker = Callable[
    [AsyncSession, uuid.UUID, uuid.UUID, Mapping[str, Any], str], Awaitable[str]
]
# The IDs among these that are live templates of the type, in the session's tenant.
TemplateCheck = Callable[[AsyncSession, Sequence[uuid.UUID]], Awaitable[set[uuid.UUID]]]
# The record, the workflow's history ref, and the version it left and the one it is on now.
MigrationRecorder = Callable[
    [AsyncSession, uuid.UUID, Mapping[str, Any], int, int], Awaitable[None]
]
# The record, the workflow's history ref, and why it was stopped (REQ-SR-054; WP-047a S5).
StopRecorder = Callable[[AsyncSession, uuid.UUID, Mapping[str, Any], str, str], Awaitable[None]]


@dataclass(frozen=True)
class RecordType:
    """What automation needs to know about one record type."""

    code: str  # "incident"
    fields: FieldsProvider
    check_values: ValueChecker
    # Category → suggested group (routing, REQ-ASG-001), when the type has categories.
    category_group: Callable[[AsyncSession, str], Awaitable[str | None]] | None = None
    # Triggers and transition "after" actions (WP-029 part 2), run after the commit:
    facts: "FactsReader | None" = None
    apply: "Applier | None" = None
    add_note: "Noter | None" = None
    # Life-cycle actions a person runs (transition settings, REQ-WF-003, 004).
    transition_actions: tuple[str, ...] = ()
    # Workflow nodes' commands (WP-048b, ADR-043 §6): carried out through the owning module's
    # public services as the workflow's own identity, checked like a person's.
    run_command: "CommandRunner | None" = None
    # The approval node (REQ-WF-014): None when the type's approvals cannot be decided; else
    # the record roles an approval may name (empty: people and groups only).
    approval_roles: tuple[str, ...] | None = None
    notices: bool = False  # its notification source sends a workflow's notice (REQ-WF-022)
    # Whether a person may edit one record (ADR-043 §10): running, stopping or restarting a
    # workflow on it needs workflows.run and this. None: nobody may (the type has no workflows).
    may_edit: "RecordEditCheck | None" = None
    # A test run on a record shows its facts: only to someone who may see it (lane B, #374).
    may_view: "RecordViewCheck | None" = None
    labels: "RecordLabeler | None" = None  # the overview's record names (WP-048b S5a)
    # A stopped workflow's open parts on the record (its pending approvals) close (REQ-WF-026).
    close_workflow: "WorkflowCloser | None" = None
    # A trigger's "start an approval" (WP-047a S4, REQ-SR-044): None when the type has none.
    ask_approval: "ApprovalAsker | None" = None
    # A run moved to another version: the record's history says so, naming it (REQ-WF-021 AC2).
    record_migration: "MigrationRecorder | None" = None
    # A person stopped a run: the record's history says so, with the reason (REQ-SR-054 AC1).
    record_stop: "StopRecorder | None" = None
    # Which of these IDs are the type's templates, here (a workflow's start templates).
    known_templates: "TemplateCheck | None" = None
    # The trigger events this type offers (WP-053 S5d, lane C's shape): a trigger naming another
    # is refused on save and never runs. Work item types keep today's seven by default.
    offered_events: frozenset[TriggerEvent] = WORK_ITEM_EVENTS
    # Its status is an ordinary field saved with the others (a CI's state; lane C, S5d): a save
    # that changed it and other fields also counts for an "updated" trigger, once.
    status_is_an_edit: bool = False


@dataclass(frozen=True)
class AutomatedChange:
    """Who is making an automated change, for the record's history and the event's cause."""

    ref: Mapping[str, Any]  # automation_ref in history: kind, trigger or action, its name
    cause_id: uuid.UUID  # the run log entry; the change's event carries it as causation


# The record's current values as rules see them (None: gone or in the trash).
FactsReader = Callable[[AsyncSession, uuid.UUID], Awaitable[Mapping[str, JsonValue] | None]]
# Set fields through the record's own save path (business rules run again); returns the names
# of the fields that changed (empty: nothing to change).
Applier = Callable[
    [AsyncSession, uuid.UUID, Mapping[str, JsonValue], AutomatedChange], Awaitable[list[str]]
]
Noter = Callable[[AsyncSession, uuid.UUID, str, AutomatedChange], Awaitable[None]]


@dataclass(frozen=True)
class CommandResult:
    """What came of a workflow command: done (with outputs) or refused with a stable code."""

    ok: bool
    error: str | None = None
    outputs: Mapping[str, JsonValue] = field(default_factory=dict)
    # Accepted, decided later (an approval node): the node waits; the owning module's event
    # continues it with the result (REQ-WF-014).
    pending: bool = False
    # The node's output when the command decides it (WP-047a S4: an approval's expiry names
    # `timed_out`, or the decision that got there first); None: the node's usual next.
    port: str | None = None
    # What the step's log line keeps (VMQA-44, D-247: who a notice skipped): codes, counts and
    # IDs only, never record content; the run view turns IDs into names when it is read.
    detail: Mapping[str, JsonValue] = field(default_factory=dict)


# (session, the workflow's subject, record, command kind, payload, automation_ref) -> result.
# A refusal is a result, never an exception: the node's error output decides (ADR-043 §6).
CommandRunner = Callable[
    [AsyncSession, Subject, uuid.UUID, str, Mapping[str, Any], Mapping[str, Any]],
    Awaitable[CommandResult],
]


def offered_actions(kind: RecordType) -> list[TriggerActionKind]:
    """The trigger actions this type offers (WP-047a S4; lane C's #627 review).

    The editor lists only these, and saving refuses any other (`action_not_offered`).

    A field change where it can apply one, a note where it has notes, a workflow where it runs
    them, and an approval ask where its approvals can be decided.
    """
    found: list[TriggerActionKind] = []
    if kind.apply is not None:
        found.append(TriggerActionKind.SET)
    if kind.add_note is not None:
        found.append(TriggerActionKind.NOTE)
    if kind.run_command is not None:
        found.append(TriggerActionKind.START_WORKFLOW)
    if kind.approval_roles is not None and kind.ask_approval is not None:
        found.append(TriggerActionKind.START_APPROVAL)
    return found


@dataclass(frozen=True)
class RecordEvent:
    """A committed event, read by the module that published it (REQ-RUL-009)."""

    record_type: str
    record_id: uuid.UUID
    event: TriggerEvent | None  # None: nothing a trigger reacts to (still "after" a move)
    changed: Sequence[str] = ()  # field names the event says changed
    known_before: Mapping[str, JsonValue] = field(default_factory=dict)  # old values it carries
    action: str | None = None  # the life-cycle action of a status move


# One event, as triggers see it: a record each (WP-053 S5d, lane C's (b)). Most events touch one
# record; a CI relationship touches both ends. Empty: nothing to react to.
EventReader = Callable[[AsyncSession, EventEnvelope], Awaitable[Sequence[RecordEvent]]]
_READERS: dict[str, EventReader] = {}


def each_record(found: Sequence[RecordEvent]) -> list[RecordEvent]:
    """Each record an event touched, once, in ID order: how both consumers walk them (S5d)."""
    once = {(h.record_type, h.record_id): h for h in found}
    return [once[key] for key in sorted(once, key=lambda k: (k[0], str(k[1])))]


def register_event_reader(event_types: Sequence[str], reader: EventReader) -> None:
    """The publishing module says how to read its events for triggers (at import)."""
    for event_type in event_types:
        _READERS[event_type] = reader


def event_reader(event_type: str) -> EventReader | None:
    """The reader of an event type, or None."""
    return _READERS.get(event_type)


_TYPES: dict[str, RecordType] = {}


def register_record_type(record_type: RecordType) -> None:
    """Called by the owning module when it is imported (idempotent)."""
    _TYPES[record_type.code] = record_type


def record_type(code: str) -> RecordType | None:
    """A registered record type, or None."""
    return _TYPES.get(code)


def record_types() -> list[str]:
    """Every registered record type code."""
    return sorted(_TYPES)
