"""Notification tables (WP-023): rules, in-app entries, the delivery log and preferences.

All tenant-scoped with RLS (migration 0033). In-app entries and delivery rows are removed by the
retention schedule (90 and 180 days, Appendix A), not soft-deleted: they are a log, not records.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db.models import (
    Base,
    TenantEntity,
    TenantKeyed,
    TenantScoped,
    Timestamps,
    UuidPrimaryKey,
)


class NotificationRule(TenantEntity):
    """A tenant's saved rule for one event; events without a row use the shipped default."""

    __tablename__ = "notification_rules"
    __table_args__ = (
        UniqueConstraint("tenant_id", "event_code", name="uq_notification_rules_event"),
        CheckConstraint("char_length(event_code) BETWEEN 3 AND 80", name="event_code_length"),
    )

    event_code: Mapped[str] = mapped_column(String(80))
    enabled: Mapped[bool] = mapped_column(Boolean)
    recipients: Mapped[list[str]] = mapped_column(ARRAY(String(40)))
    channels: Mapped[list[str]] = mapped_column(ARRAY(String(10)))
    user_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), server_default="{}")
    group_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), server_default="{}")
    conditions: Mapped[list[dict[str, object]]] = mapped_column(JSONB, server_default="[]")
    notify_actor: Mapped[bool] = mapped_column(Boolean, server_default="false")


class Notification(UuidPrimaryKey, TenantScoped, Timestamps, Base):
    """One entry in a person's notification centre (REQ-INC-131), in their language."""

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_notifications_tenant_id_id"),
        Index("ix_notifications_tenant_user_created", "tenant_id", "user_id", "created_at"),
        Index(
            "ix_notifications_tenant_user_unread",
            "tenant_id",
            "user_id",
            postgresql_where=text("read_at IS NULL"),
        ),
        Index("ix_notifications_tenant_created", "tenant_id", "created_at"),
        ForeignKeyConstraint(
            ["tenant_id", "user_id"], ["users.tenant_id", "users.id"], name="fk_notifications_user"
        ),
    )

    user_id: Mapped[uuid.UUID]
    event_code: Mapped[str] = mapped_column(String(80))
    record_type: Mapped[str] = mapped_column(String(40))
    record_id: Mapped[uuid.UUID]
    display_id: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(300))
    link: Mapped[str] = mapped_column(String(300))
    urgent: Mapped[bool] = mapped_column(Boolean, server_default="false")
    read_at: Mapped[datetime | None]


class NotificationDelivery(UuidPrimaryKey, TenantScoped, Timestamps, Base):
    """One message to one person on one channel, with its state and reason (REQ-NTF-020)."""

    __tablename__ = "notification_deliveries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_notification_deliveries_tenant_id_id"),
        Index(
            "ix_notification_deliveries_tenant_record",
            "tenant_id",
            "record_id",
            "created_at",
        ),
        Index(
            "ix_notification_deliveries_tenant_waiting",
            "tenant_id",
            "created_at",
            postgresql_where=text("state = 'waiting'"),
        ),
        Index("ix_notification_deliveries_tenant_created", "tenant_id", "created_at"),
        Index(
            "ix_notification_deliveries_tenant_entry",
            "tenant_id",
            "entry_id",
            postgresql_where=text("entry_id IS NOT NULL"),
        ),
        Index(
            "ix_notification_deliveries_tenant_mail",
            "tenant_id",
            "mail_id",
            postgresql_where=text("mail_id IS NOT NULL"),
        ),
        CheckConstraint("channel IN ('in_app', 'email')", name="channel_code"),
        CheckConstraint(
            "state IN ('queued', 'waiting', 'sent', 'failed', 'suppressed')", name="state_code"
        ),
    )

    event_id: Mapped[uuid.UUID]
    event_code: Mapped[str] = mapped_column(String(80))
    record_type: Mapped[str] = mapped_column(String(40))
    record_id: Mapped[uuid.UUID]
    display_id: Mapped[str] = mapped_column(String(40))
    user_id: Mapped[uuid.UUID | None]
    reasons: Mapped[list[str]] = mapped_column(ARRAY(String(40)))  # how the rule reached them
    channel: Mapped[str] = mapped_column(String(10))
    state: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str | None] = mapped_column(String(40))
    language: Mapped[str | None] = mapped_column(String(5))
    notification_id: Mapped[uuid.UUID | None]
    mail_id: Mapped[uuid.UUID | None]
    # The part of the record the message carries (a reply), so its delivery state can follow.
    entry_id: Mapped[uuid.UUID | None]
    resent_from: Mapped[uuid.UUID | None]
    resent_by: Mapped[uuid.UUID | None]
    # The rendered e-mail while it waits for outgoing mail to be set up; cleared once it is
    # handed to the mail sender (which keeps its own copy for its retention period).
    subject: Mapped[str | None] = mapped_column(String(300))
    text_body: Mapped[str | None] = mapped_column(Text)
    html_body: Mapped[str | None] = mapped_column(Text)
    # D-132: one-time links to make at send (no token: bodies hold markers where they go).
    links: Mapped[list[dict[str, object]] | None] = mapped_column(JSONB)


class NotificationPreference(TenantKeyed, Timestamps, Base):
    """One person's notification choices (REQ-NTF-016); no row means the defaults."""

    __tablename__ = "notification_preferences"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            name="fk_notification_preferences_user",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    # [["conversation", "email"], ...]: (category, channel) pairs switched off
    off: Mapped[list[list[str]]] = mapped_column(JSONB, server_default="[]")
    do_not_disturb: Mapped[bool] = mapped_column(Boolean, server_default="false")
    version: Mapped[int] = mapped_column(BigInteger, server_default="1")


# --- WP-056 S1: a tenant's own templates (REQ-NTF-011, REQ-NTF-013; migration 0239) ----------

_TEXT_CAPS = (
    "char_length(subject) <= 1000 AND char_length(body) <= 20000 AND char_length(in_app) <= 1000"
)
_LANGUAGES = "language IN ('en', 'ar', 'ur')"


class NotificationTemplate(TenantEntity):
    """A tenant's edit of one event's template in one language; it wins over the shipped label.

    `default_hash`: the shipped default it was based on, so an upgrade that changes the default
    marks this edit "new default available" and never overwrites it (REQ-NTF-013 AC3).
    """

    __tablename__ = "notification_templates"
    __table_args__ = (
        Index(
            "ix_notification_templates_tenant_event_language_live",
            "tenant_id",
            "event_code",
            "language",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        CheckConstraint(_TEXT_CAPS, name="text_caps"),
        CheckConstraint(_LANGUAGES, name="language_code"),
    )

    event_code: Mapped[str] = mapped_column(String(100))
    language: Mapped[str] = mapped_column(String(5))
    subject: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    in_app: Mapped[str] = mapped_column(Text)
    default_hash: Mapped[str] = mapped_column(String(64))


class NotificationTemplateVersion(UuidPrimaryKey, TenantScoped, Base):
    """Every save of a template, append only, numbered per (event, language) (REQ-NTF-013 AC2)."""

    __tablename__ = "notification_template_versions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "event_code",
            "language",
            "number",
            name="uq_notification_template_versions_number",
        ),
        CheckConstraint(_TEXT_CAPS, name="text_caps"),
        CheckConstraint(_LANGUAGES, name="language_code"),
        CheckConstraint("number >= 1", name="number_positive"),
    )

    event_code: Mapped[str] = mapped_column(String(100))
    language: Mapped[str] = mapped_column(String(5))
    number: Mapped[int] = mapped_column(Integer)
    subject: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    in_app: Mapped[str] = mapped_column(Text)
    default_hash: Mapped[str] = mapped_column(String(64))
    restored_from: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    created_by: Mapped[uuid.UUID | None]


class NotificationLayout(TenantEntity):
    """The shared header and footer of a tenant's notifications, per language (REQ-NTF-011 AC4)."""

    __tablename__ = "notification_layouts"
    __table_args__ = (
        Index(
            "ix_notification_layouts_tenant_language_live",
            "tenant_id",
            "language",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        CheckConstraint(
            "char_length(header) <= 4000 AND char_length(footer) <= 4000", name="text_caps"
        ),
        CheckConstraint(_LANGUAGES, name="language_code"),
    )

    language: Mapped[str] = mapped_column(String(5))
    header: Mapped[str] = mapped_column(Text, server_default="")
    footer: Mapped[str] = mapped_column(Text, server_default="")


class NotificationGroupSubscription(TenantEntity):
    """A support group's own notification subscriptions (WP-056 S2c, REQ-NTF-026).

    One row per group: `events` maps an event code to its audience ("members" or "head"); an
    event not in it is off for the group. One version for the group (rule g).
    """

    __tablename__ = "notification_group_subscriptions"
    __table_args__ = (
        Index(
            "ix_notification_group_subscriptions_tenant_group_live",
            "tenant_id",
            "group_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        ForeignKeyConstraint(
            ["tenant_id", "group_id"],
            ["support_groups.tenant_id", "support_groups.id"],
            name="fk_notification_group_subscriptions_group",
            ondelete="RESTRICT",
        ),
        CheckConstraint("jsonb_typeof(events) = 'object'", name="events_map"),
    )

    group_id: Mapped[uuid.UUID]
    events: Mapped[dict[str, str]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
