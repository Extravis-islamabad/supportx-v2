"""Event contracts published by the knowledge module (WP-033; docs/architecture/events.md).

Payloads carry IDs, codes and changed field names only, never titles or text (rule c): a
listener that needs words reads them through the module with its own reader's rights.
Session 2 adds the workflow event: submitted, approved, rejected, withdrawn and more (D-108 (5)).
"""

import uuid
from datetime import date
from typing import ClassVar, Literal

from app.shared.events import DomainEvent


class KbTopicSaved(DomainEvent):
    """A topic was created or changed (moved, renamed, its audience)."""

    event_type: ClassVar[str] = "knowledge.topic.saved"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "kb_topic"

    topic_id: uuid.UUID
    created: bool
    changed_fields: list[str]


class KbTopicDeleted(DomainEvent):
    """A topic went to the trash; its articles moved to `moved_to` (REQ-KB-004 AC2)."""

    event_type: ClassVar[str] = "knowledge.topic.deleted"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "kb_topic"

    topic_id: uuid.UUID
    moved_to: uuid.UUID | None


class KbArticleSaved(DomainEvent):
    """An article or one of its drafts was created or changed (`language`: the draft's)."""

    event_type: ClassVar[str] = "knowledge.article.saved"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "kb_article"

    article_id: uuid.UUID
    topic_id: uuid.UUID
    owner_id: uuid.UUID
    language: str | None
    created: bool
    changed_fields: list[str]


class KbArticleWorkflow(DomainEvent):
    """A step of an article's review life (D-108 (5)), for notifications and live screens.

    Steps: submitted, approved, rejected, withdrawn, reviewed ("still correct"), deleted, restored,
    review due, and the advance reminders review soon and expiry soon (WP-060 S4, REQ-KB-036).
    """

    event_type: ClassVar[str] = "knowledge.article.workflow"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "kb_article"

    article_id: uuid.UUID
    topic_id: uuid.UUID
    owner_id: uuid.UUID
    step: str  # WorkflowStep
    language: str | None
    version_number: int | None
    author_id: uuid.UUID | None  # who wrote the version (submitted / decided ones)
    # Whether the change touched what readers see (approve, withdraw, delete, restore): the
    # requester-facing broadcast is sent only then.
    readers_affected: bool
    # The version the step is about (submitted, approved, rejected; WP-060 S1): the AI index
    # fetches an approved version's text by it. None for article-wide steps (withdrawn, deleted,
    # restored, reviewed, review due), which concern every language's published version at once.
    # Additive and optional, so schema_version stays 1.
    version_id: uuid.UUID | None = None


class KbSettingsChanged(DomainEvent):
    """The tenant's knowledge settings changed (the settings page and the editor refetch)."""

    event_type: ClassVar[str] = "knowledge.settings.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "kb_settings"

    changed_fields: list[str]


class KbTypeSaved(DomainEvent):
    """An article type was added or changed: names, review interval, retired (D-120)."""

    event_type: ClassVar[str] = "knowledge.type.saved"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "kb_type"

    code: str
    created: bool
    changed_fields: list[str]


class KbLinkSaved(DomainEvent):
    """An article was linked to a record (REQ-KB-064): by hand, by an insert, or made from it."""

    event_type: ClassVar[str] = "knowledge.link.saved"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "kb_article"

    link_id: uuid.UUID
    article_id: uuid.UUID
    record_type: str
    record_id: uuid.UUID
    source: str


class KbLinkRemoved(DomainEvent):
    """An article's link to a record was removed (D-121)."""

    event_type: ClassVar[str] = "knowledge.link.removed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "kb_article"

    link_id: uuid.UUID
    article_id: uuid.UUID
    record_type: str
    record_id: uuid.UUID


class KbVoteSaved(DomainEvent):
    """Someone voted on whether an article helped, or changed their vote (REQ-KB-069).

    No person, answer or comment: the article page refetches the counts with its reader's rights.
    `feedback` is true when this save is news for the article's owner (REQ-KB-070: a "no" with a
    new or changed comment, `domain.feedback.tells_owner`); the voter is the envelope's actor.
    """

    event_type: ClassVar[str] = "knowledge.vote.saved"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "kb_article"

    article_id: uuid.UUID
    version_id: uuid.UUID
    feedback: bool = False  # optional: added in WP-060 S5, older events read as False


class KbImportProgressed(DomainEvent):
    """An article import moved on (REQ-KB-088): its importer's screen updates live.

    Sent when it is queued, after each batch and when it ends (a dry run ends `checked`).
    IDs and counts only.
    """

    event_type: ClassVar[str] = "knowledge.import.progressed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "kb_import"

    import_id: uuid.UUID
    requested_by: uuid.UUID
    status: Literal["queued", "running", "checked", "done", "failed"]
    processed: int
    total: int
    created_count: int
    updated_count: int
    failed_count: int


class KbReminderDigest(DomainEvent):
    """One owner's advance reminders of one day, as one message (REQ-KB-036 AC2; WP-060 S4).

    Sent instead of single reminders when an owner has more than five in a day, claimed once per
    owner and day. Counts per kind only, never titles or article IDs (rule c): the link opens the
    console list, which reads the articles with the owner's own rights.
    """

    event_type: ClassVar[str] = "knowledge.reminder.digest"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "kb_reminder_digest"

    digest_id: uuid.UUID  # one per tenant, owner and day (the claim's key)
    owner_id: uuid.UUID
    day: date
    review_soon: int
    expiry_soon: int


EVENTS: tuple[type[DomainEvent], ...] = (
    KbTopicSaved,
    KbTopicDeleted,
    KbArticleSaved,
    KbArticleWorkflow,
    KbSettingsChanged,
    KbTypeSaved,
    KbLinkSaved,
    KbLinkRemoved,
    KbVoteSaved,
    KbImportProgressed,
    KbReminderDigest,
)
