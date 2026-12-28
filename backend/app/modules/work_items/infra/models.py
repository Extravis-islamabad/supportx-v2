"""Work item tables (WP-020; ADR-026). All tenant-scoped with RLS; see migration 0012.

One shared `work_items` table holds every ticket-like type (incidents now; service requests,
problems, changes and releases later), so lists, links and search span types without unions.
Types with fields of their own get a 1:1 extension table later. The configuration tables
(statuses, transitions, reasons, scales, matrix, categories, type settings) hold each tenant's
copy of the Appendix A defaults, seeded on first use and editable by admins (WP-020c).

References to users, sites, support groups and categories are same-tenant composite foreign
keys: the database refuses a link to another tenant's row even though FK checks bypass RLS.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, Unmapped, mapped_column, unmapped_column

from app.modules.work_items.domain.approvals import (
    ApprovalPurpose,
    ApprovalSource,
    ApprovalState,
    ApproverOrigin,
    AutoReason,
    DecisionChannel,
    RouteReason,
    SkipReason,
)
from app.modules.work_items.domain.clarifications import Addressee, ClarificationEnd
from app.modules.work_items.domain.classification import Impact, Priority, Scale, Urgency
from app.modules.work_items.domain.conversation import (
    DeliveryReason,
    DeliveryState,
    EntryKind,
    FirstResponseAction,
    FollowReason,
    ReplyMode,
    Visibility,
)
from app.modules.work_items.domain.lifecycle import (
    ReasonList,
    ReasonMode,
    StatusCategory,
    WorkItemAction,
)
from app.modules.work_items.domain.lists import (
    BoardGroupBy,
    BulkAction,
    BulkStatus,
    ListLayout,
    RowColourBy,
    ViewVisibility,
)
from app.modules.work_items.domain.parts import LinkKind, TaskPriority, TaskStatus, WorklogType
from app.modules.work_items.domain.requester_rules import CancellationState, RequesterCancel
from app.modules.work_items.domain.templates import IMPACT_DETAILS_MAX, PickList
from app.modules.work_items.domain.types import STANDARD_LIFECYCLE, Channel, WorkItemTypeCode
from app.modules.work_items.domain.versions import FIRST_VERSION, VersionState
from app.shared.db.models import (
    Actors,
    Base,
    TenantEntity,
    TenantKeyed,
    TenantScoped,
    Timestamps,
    UuidPrimaryKey,
    Versioned,
    utc_now,
)


def _codes(column: str, values: Any) -> str:  # noqa: ANN401 - any StrEnum class
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


TYPE_CHECK = _codes("type", WorkItemTypeCode)


class WorkItemTypeSettings(TenantKeyed, Base):
    """Per tenant and type: display prefix, default priority, automatic status moves."""

    __tablename__ = "work_item_type_settings"
    __table_args__ = (
        CheckConstraint(_codes("row_colour_by", RowColourBy), name="row_colour_by_code"),
        CheckConstraint(_codes("requester_cancel", RequesterCancel), name="requester_cancel_code"),
        CheckConstraint(
            "cardinality(requester_edit_fields) <= 40", name="requester_edit_fields_limit"
        ),
        CheckConstraint(TYPE_CHECK, name="type_code"),
        CheckConstraint("prefix ~ '^[A-Z]{2,6}$'", name="prefix_format"),
        CheckConstraint("checklist_item_max BETWEEN 1 AND 1000", name="checklist_item_max_range"),
        CheckConstraint("copy_limit BETWEEN 1 AND 100", name="copy_limit_range"),
        CheckConstraint("first_contact_minutes BETWEEN 0 AND 1440", name="first_contact_minutes"),
        # WP-047a S3a (0196; REQ-SR-034): the reminder schedule's limits.
        CheckConstraint(
            "approval_reminder_after_days BETWEEN 1 AND 30", name="approval_reminder_after_days"
        ),
        CheckConstraint("approval_reminder_count BETWEEN 0 AND 10", name="approval_reminder_count"),
        CheckConstraint(
            "approval_reminder_minute BETWEEN 0 AND 1439", name="approval_reminder_minute"
        ),
        CheckConstraint(
            "task_dependency_mode IN ('block', 'warn')", name="task_dependency_mode_code"
        ),
        CheckConstraint(
            "on_behalf_scope IN ('same_department', 'same_site', 'all_requesters', 'all_users')",
            name="on_behalf_scope_code",
        ),
        CheckConstraint(_codes("default_priority", Priority), name="default_priority_code"),
        CheckConstraint(
            "default_impact IS NULL OR " + _codes("default_impact", Impact),
            name="default_impact_code",
        ),
        CheckConstraint(
            "default_urgency IS NULL OR " + _codes("default_urgency", Urgency),
            name="default_urgency_code",
        ),
        CheckConstraint(
            "first_response_on <@ ARRAY["
            + ", ".join(f"'{v}'" for v in FirstResponseAction)
            + "]::varchar[]",
            name="first_response_on_codes",
        ),
        CheckConstraint(
            "auto_close_days IS NULL OR auto_close_days BETWEEN 1 AND 30",
            name="auto_close_days_range",
        ),
        CheckConstraint("reopen_window_days BETWEEN 1 AND 30", name="reopen_window_days_range"),
        CheckConstraint(
            "review_required_priorities <@ ARRAY["
            + ", ".join(f"'{v}'" for v in Priority)
            + "]::varchar[]",
            name="review_required_priorities_codes",
        ),
    )

    type: Mapped[str] = mapped_column(String(20), primary_key=True)
    prefix: Mapped[str] = mapped_column(String(6))
    default_priority: Mapped[str] = mapped_column(String(10))
    # What the create form starts with (D-075); NULL: no default, the form starts empty.
    default_impact: Mapped[str | None] = mapped_column(String(30), server_default="team")
    default_urgency: Mapped[str | None] = mapped_column(String(30), server_default="medium")
    auto_status_on_assign: Mapped[bool] = mapped_column(Boolean, server_default="true")
    # D-068: whoever hands a record out of their own reach keeps following it unless they untick.
    keep_following_on_handover: Mapped[bool] = mapped_column(Boolean, server_default="true")
    # REQ-SR-011 (WP-030, migration 0064): whom a requester may raise a record for.
    on_behalf_scope: Mapped[str] = mapped_column(String(20), server_default="same_department")
    # REQ-SR-024 AC3 (WP-030 s2): requesters see only "awaiting approval", no names or comments.
    approvals_hidden_from_requesters: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # D-132: e-mailed approval links work without sign-in unless the tenant asks for it.
    approvals_require_sign_in: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # REQ-SR-033 (WP-047a S2b, 0195): a stage's approver who approved an earlier stage of the
    # same request is not asked again; off by default, and an item's own setting overrides it.
    auto_approve_earlier: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # REQ-SR-034 (WP-047a S3a, 0196): pending request approvers are reminded after this many
    # working days, then daily up to the count, at this minute of the day in their time zone
    # (Appendix A: 2 days, 3 reminders, 10:00); after the last, the stage escalates.
    approval_reminder_after_days: Mapped[int] = mapped_column(SmallInteger, server_default="2")
    approval_reminder_count: Mapped[int] = mapped_column(SmallInteger, server_default="3")
    approval_reminder_minute: Mapped[int] = mapped_column(SmallInteger, server_default="600")
    # D-154c: ticking a request's first fulfilment task starts the work (requests only; on).
    first_task_starts_work: Mapped[bool] = mapped_column(Boolean, server_default="true")
    # REQ-INC-147 (WP-028 D5): requesters see the expected resolution time; off by default.
    portal_show_due_time: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # D-156 (0137), changes only: outside every maintenance window blocks instead of warns.
    outside_maintenance_blocks: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # WP-058b S3 (0142; REQ-REL-048), releases only: a stage with open tasks cannot be left
    # (off: it can, and the stage tab's counter shows what is open).
    open_stage_tasks_block: Mapped[bool] = mapped_column(Boolean, server_default="true")
    # WP-046a S3 (0147, REQ-INC-070): worklog rules; the timer never starts by itself by default.
    worklog_block_closed: Mapped[bool] = mapped_column(Boolean, server_default="false")
    worklog_count_nonworking: Mapped[bool] = mapped_column(Boolean, server_default="true")
    timer_auto_start: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # Which actions stamp the first response (REQ-INC-065); a private note only if listed.
    first_response_on: Mapped[list[str]] = mapped_column(
        ARRAY(String(20)), server_default="{reply,public_note}"
    )
    # Closure rules (REQ-INC-094): fields required before resolving and before closing.
    resolve_requires: Mapped[list[str]] = mapped_column(
        ARRAY(String(60)), server_default="{resolution}"
    )
    close_requires: Mapped[list[str]] = mapped_column(
        ARRAY(String(60)), server_default="{closure_code}"
    )
    # Open work at resolve or close (REQ-INC-095): kind -> "warn" or "block"; missing kinds take
    # the defaults (domain/closure.py). "Complete it on close" is off by default.
    open_work: Mapped[dict[str, str]] = mapped_column(JSONB, server_default="{}")
    complete_open_work: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # Business days a resolved record waits for the requester (REQ-INC-096); NULL: off, the
    # default until a channel can tell requesters (product owner, 2026-10-28).
    auto_close_days: Mapped[int | None] = mapped_column(Integer)
    # Days after resolution or closure in which a requester reply reopens (REQ-INC-098).
    reopen_window_days: Mapped[int] = mapped_column(Integer, server_default="7")
    # REQ-INC-072 AC3 (D-112): a task's owner may work on it without access to the record.
    task_owner_access: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # WP-046a S1 (0141, REQ-INC-075): an open predecessor refuses a task's start or completion
    # ("block", the default) or only warns ("warn").
    task_dependency_mode: Mapped[str] = mapped_column(String(10), server_default="block")
    # Problems (WP-044b s4, D-140 Q4): priorities whose problems need a review before closing;
    # the major problem template's always do. P1 by default, P2 at the admin's choice.
    review_required_priorities: Mapped[list[str]] = mapped_column(
        ARRAY(String(10)), server_default="{p1}"
    )
    # Changes (WP-045b S3, migration 0117): segregation of duties bars every member of an
    # implementing group too (strict; off by Haider's default), and a change goes to every board
    # its mapping matches rather than the first.
    segregation_strict: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # WP-046a S2 (0144, REQ-INC-077): the most items one checklist may hold (admins set it).
    checklist_item_max: Mapped[int] = mapped_column(Integer, server_default="100")
    # WP-046a S5c (0156; REQ-INC-033 AC3): how many copies one request may make.
    copy_limit: Mapped[int] = mapped_column(Integer, server_default="20")
    # Commands written in a mail (`priority = p1`, REQ-INC-025): off by default; which fields a
    # mail may set; and whether the first mail's Cc joins the people kept informed (REQ-INC-066).
    mail_commands: Mapped[bool] = mapped_column(Boolean, server_default="false")
    mail_command_fields: Mapped[list[str]] = mapped_column(ARRAY(String(30)), server_default="{}")
    cc_from_first_mail: Mapped[bool] = mapped_column(Boolean, server_default="true")
    # Set while this type's search text is rebuilt after a field gains its first access rule or
    # loses its last one: search ignores custom text meanwhile (ADR-047 §6; migration 0162).
    custom_text_rebuilding_since: Mapped[datetime | None]
    # WP-046b S1 (0169). The tenant locks closed records fully (REQ-INC-101; no right opens
    # them); the fields whose change needs a reason (REQ-INC-124); how soon a creator's own
    # resolution counts as first contact (REQ-INC-102).
    closed_edit_locked: Mapped[bool] = mapped_column(Boolean, server_default="false")
    edit_reason_fields: Mapped[list[str]] = mapped_column(ARRAY(String(80)), server_default="{}")
    first_contact_minutes: Mapped[int] = mapped_column(Integer, server_default="30")
    # WP-046b S4 (0177, REQ-INC-141): who is told when an incident is declared major (a group and
    # named people), and the template it switches to (none: it keeps its own).
    major_group_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    major_user_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), server_default="{}"
    )
    major_template_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # WP-046b S3a (0178, REQ-INC-115 AC1): what list rows are coloured by, unless a person chose.
    row_colour_by: Mapped[str] = mapped_column(String(10), server_default="none")
    # WP-046b S5 (0184, REQ-INC-148): what a requester may do after submitting. Off and none by
    # default: nothing changes for a tenant until an admin turns them on.
    requester_cancel: Mapped[str] = mapped_column(String(10), server_default="off")
    requester_edit_fields: Mapped[list[str]] = mapped_column(
        ARRAY(String(80)), server_default=text("'{}'::varchar[]")
    )
    cab_every_match: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # WP-045b S4 (0118): what a change to an approved change does (domain/reapproval.py);
    # NULL: the shipped policy.
    reapproval: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Which shipped defaults this tenant has (catalogue.SEED_VERSION); older ones are topped up.
    seed_version: Mapped[int] = mapped_column(Integer, server_default="1")
    version: Mapped[int] = mapped_column(BigInteger, default=1, server_default="1")
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=utc_now)
    updated_by: Mapped[uuid.UUID | None]


class WorkItemStatus(TenantKeyed, Base):
    """One status of a type's life cycle, with its fixed category."""

    __tablename__ = "work_item_statuses"
    __table_args__ = (
        CheckConstraint(TYPE_CHECK, name="type_code"),
        CheckConstraint("set_by IN ('person', 'system')", name="set_by_code"),
        ForeignKeyConstraint(
            ["tenant_id", "type", "stage"],
            ["work_item_stages.tenant_id", "work_item_stages.type", "work_item_stages.code"],
            name="fk_work_item_statuses_stage",
        ),
        Index(
            "uq_work_item_statuses_one_completing",
            "tenant_id",
            "type",
            "stage",
            unique=True,
            postgresql_where=text("completing"),
        ),
        CheckConstraint(_codes("category", StatusCategory), name="category_code"),
        CheckConstraint("code ~ '^[a-z][a-z0-9_]{1,39}$'", name="code_format"),
        CheckConstraint("colour ~ '^#[0-9a-fA-F]{6}$'", name="colour_format"),
    )

    type: Mapped[str] = mapped_column(String(20), primary_key=True)
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    category: Mapped[str] = mapped_column(String(10))
    colour: Mapped[str] = mapped_column(String(7))
    # Admin label overrides {"en": ..., "ar": ..., "ur": ...}; NULL = the shipped labels.
    labels: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    sort_order: Mapped[int] = mapped_column(Integer)
    system: Mapped[bool] = mapped_column(Boolean, server_default="false")
    disabled_at: Mapped[datetime | None]
    # A requester reply moves a record in this (paused) status back to in progress (REQ-INC-051).
    resume_on_requester_reply: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # Staged types (ADR-041): the stage that owns it, whether reaching it completes the stage,
    # and who may set it (`system`: approval outcomes only).
    stage: Mapped[str | None] = mapped_column(String(40))
    completing: Mapped[bool] = mapped_column(Boolean, server_default="false")
    set_by: Mapped[str] = mapped_column(String(10), server_default="person")


class WorkItemLifecycleVersion(TenantKeyed, Timestamps, Actors, Versioned, Base):
    """One version of a type's life cycle (ADR-049): draft, published or retired.

    `number` is the life cycle's version (records point at it through `lifecycle_version`);
    `version` is the row's own optimistic-concurrency counter (rule g). Staged types use the
    "standard" life cycle only.
    """

    __tablename__ = "work_item_lifecycle_versions"
    __table_args__ = (
        CheckConstraint(TYPE_CHECK, name="type_code"),
        CheckConstraint("lifecycle ~ '^[a-z][a-z0-9_]{1,39}$'", name="lifecycle_format"),
        CheckConstraint(_codes("state", VersionState), name="state_code"),
        CheckConstraint("number >= 1", name="number_positive"),
        # One draft at a time per life cycle: an edit of a published version makes it.
        Index(
            "uq_work_item_lifecycle_versions_one_draft",
            "tenant_id",
            "type",
            "lifecycle",
            unique=True,
            postgresql_where=text("state = 'draft'"),
        ),
    )

    type: Mapped[str] = mapped_column(String(20), primary_key=True)
    lifecycle: Mapped[str] = mapped_column(String(40), primary_key=True)
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    state: Mapped[str] = mapped_column(String(10))
    published_at: Mapped[datetime | None]
    published_by: Mapped[uuid.UUID | None]
    # The last validation's problems ([{code, params}]); empty when it would publish.
    problems: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")


class WorkItemTransition(TenantKeyed, Base):
    """`action` from `from_status` leads to `to_status` (NULL: back to the status before cancel)."""

    __tablename__ = "work_item_transitions"
    __table_args__ = (
        CheckConstraint(TYPE_CHECK, name="type_code"),
        CheckConstraint(_codes("action", WorkItemAction), name="action_code"),
        CheckConstraint("lifecycle ~ '^[a-z][a-z0-9_]{1,39}$'", name="lifecycle_format"),
        CheckConstraint(_codes("reason_mode", ReasonMode), name="reason_mode_code"),
        CheckConstraint(
            "reason_list IS NULL OR " + _codes("reason_list", ReasonList), name="reason_list_code"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "type", "from_status"],
            [
                "work_item_statuses.tenant_id",
                "work_item_statuses.type",
                "work_item_statuses.code",
            ],
            name="fk_work_item_transitions_from",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "type", "to_status"],
            [
                "work_item_statuses.tenant_id",
                "work_item_statuses.type",
                "work_item_statuses.code",
            ],
            name="fk_work_item_transitions_to",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "type", "lifecycle", "lifecycle_version"],
            [
                "work_item_lifecycle_versions.tenant_id",
                "work_item_lifecycle_versions.type",
                "work_item_lifecycle_versions.lifecycle",
                "work_item_lifecycle_versions.number",
            ],
            name="fk_work_item_transitions_version",
        ),
    )

    type: Mapped[str] = mapped_column(String(20), primary_key=True)
    # Which of the type's transition sets (WP-044a s4): "standard", or one a template chooses.
    lifecycle: Mapped[str] = mapped_column(
        String(40), primary_key=True, server_default=STANDARD_LIFECYCLE
    )
    # The version of that set it belongs to (ADR-049 §1, §4).
    lifecycle_version: Mapped[int] = mapped_column(
        Integer, primary_key=True, server_default=str(FIRST_VERSION)
    )
    from_status: Mapped[str] = mapped_column(String(40), primary_key=True)
    action: Mapped[str] = mapped_column(String(30), primary_key=True)
    to_status: Mapped[str | None] = mapped_column(String(40))
    reason_mode: Mapped[str] = mapped_column(String(10))
    reason_list: Mapped[str | None] = mapped_column(String(20))
    # ADR-049 §4 (as amended): an extra right and the fields the move needs, per version. Who
    # may run it, when it is offered and what follows stay WP-029's transition settings
    # (automation), version-wide.
    permission: Mapped[str | None] = mapped_column(String(40))
    required_fields: Mapped[list[str] | None] = mapped_column(JSONB(none_as_null=True))


class WorkItemReason(TenantKeyed, Base):
    """One value of a pick list: the reason lists (pause, cancel ...), levels, closure codes.

    Values are retired (`disabled_at`), never deleted, so old records keep their label
    (REQ-ADM-043). Seeded values carry no labels (the UI labels their code); admin values carry
    their own translations.
    """

    __tablename__ = "work_item_reasons"
    __table_args__ = (
        CheckConstraint(TYPE_CHECK, name="type_code"),
        CheckConstraint(_codes("list", PickList), name="list_code"),
        CheckConstraint("code ~ '^[a-z][a-z0-9_]{1,39}$'", name="code_format"),
        CheckConstraint("colour IS NULL OR colour ~ '^#[0-9a-fA-F]{6}$'", name="colour_format"),
        CheckConstraint(
            "attributes IS NULL OR jsonb_typeof(attributes) = 'object'", name="attributes_object"
        ),
    )

    type: Mapped[str] = mapped_column(String(20), primary_key=True)
    list: Mapped[str] = mapped_column(String(20), primary_key=True)
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    labels: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    sort_order: Mapped[int] = mapped_column(Integer)
    colour: Mapped[str | None] = mapped_column(String(7))
    disabled_at: Mapped[datetime | None]
    # A value's own settings (0093): a release type's default template and default risk.
    attributes: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))


class WorkItemScaleValue(TenantKeyed, Base):
    """One value of the impact, urgency or priority scale, with its rank (1 = lowest)."""

    __tablename__ = "work_item_scale_values"
    __table_args__ = (
        CheckConstraint(TYPE_CHECK, name="type_code"),
        CheckConstraint(_codes("scale", Scale), name="scale_code"),
        CheckConstraint(
            "(scale = 'impact' AND " + _codes("code", Impact) + ") OR "
            "(scale = 'urgency' AND " + _codes("code", Urgency) + ") OR "
            "(scale = 'priority' AND " + _codes("code", Priority) + ")",
            name="code_of_scale",
        ),
        CheckConstraint("colour IS NULL OR colour ~ '^#[0-9a-fA-F]{6}$'", name="colour_format"),
    )

    type: Mapped[str] = mapped_column(String(20), primary_key=True)
    scale: Mapped[str] = mapped_column(String(10), primary_key=True)
    code: Mapped[str] = mapped_column(String(30), primary_key=True)
    rank: Mapped[int] = mapped_column(Integer)
    colour: Mapped[str | None] = mapped_column(String(7))
    labels: Mapped[dict[str, str] | None] = mapped_column(JSONB)


class WorkItemPriorityCell(TenantKeyed, Base):
    """One cell of the priority matrix: impact x urgency → priority."""

    __tablename__ = "work_item_priority_matrix"
    __table_args__ = (
        CheckConstraint(TYPE_CHECK, name="type_code"),
        CheckConstraint(_codes("impact", Impact), name="impact_code"),
        CheckConstraint(_codes("urgency", Urgency), name="urgency_code"),
        CheckConstraint(_codes("priority", Priority), name="priority_code"),
    )

    type: Mapped[str] = mapped_column(String(20), primary_key=True)
    impact: Mapped[str] = mapped_column(String(30), primary_key=True)
    urgency: Mapped[str] = mapped_column(String(30), primary_key=True)
    priority: Mapped[str] = mapped_column(String(10))


class WorkItemCategory(TenantEntity):
    """One node of the three-level category tree (category, subcategory, item)."""

    __tablename__ = "work_item_categories"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_work_item_categories_tenant_id_id"),
        CheckConstraint(TYPE_CHECK, name="type_code"),
        CheckConstraint("level BETWEEN 1 AND 3", name="level_range"),
        CheckConstraint("(level = 1) = (parent_id IS NULL)", name="root_has_no_parent"),
        # Seeded nodes carry a code (labelled by the UI); admin nodes carry their own labels.
        CheckConstraint("code IS NOT NULL OR labels IS NOT NULL", name="named"),
        CheckConstraint("code IS NULL OR code ~ '^[a-z][a-z0-9_]{1,39}$'", name="code_format"),
        ForeignKeyConstraint(
            ["tenant_id", "parent_id"],
            ["work_item_categories.tenant_id", "work_item_categories.id"],
            name="fk_work_item_categories_parent",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "default_group_id"],
            ["support_groups.tenant_id", "support_groups.id"],
            name="fk_work_item_categories_default_group",
        ),
        Index("ix_work_item_categories_tenant_type_parent", "tenant_id", "type", "parent_id"),
        Index(
            "uq_work_item_categories_tenant_type_parent_code",
            "tenant_id",
            "type",
            text("coalesce(parent_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            "code",
            unique=True,
            postgresql_where=text("code IS NOT NULL"),
        ),
    )

    type: Mapped[str] = mapped_column(String(20))
    parent_id: Mapped[uuid.UUID | None]
    level: Mapped[int] = mapped_column(Integer)
    code: Mapped[str | None] = mapped_column(String(40))
    labels: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    sort_order: Mapped[int] = mapped_column(Integer, server_default="0")
    default_group_id: Mapped[uuid.UUID | None]
    disabled_at: Mapped[datetime | None]


class WorkItemTemplate(TenantEntity):
    """An incident (or other type's) template: shown and required fields, starting values.

    REQ-INC-035. `field_rules` maps each configurable field to shown / required / requester can
    see / requester can fill in; `defaults` maps fields to starting values. Disabled templates
    are not offered for new records but still name the records created from them.
    """

    __tablename__ = "work_item_templates"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_work_item_templates_tenant_id_id"),
        CheckConstraint(TYPE_CHECK, name="type_code"),
        CheckConstraint("code IS NOT NULL OR labels IS NOT NULL", name="named"),
        CheckConstraint("code IS NULL OR code ~ '^[a-z][a-z0-9_]{1,39}$'", name="code_format"),
        CheckConstraint("NOT (is_default AND disabled_at IS NOT NULL)", name="default_enabled"),
        ForeignKeyConstraint(
            ["tenant_id", "copied_from_id"],
            ["work_item_templates.tenant_id", "work_item_templates.id"],
            name="fk_work_item_templates_copied_from",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "desk_id"], ["desks.tenant_id", "desks.id"], name="fk_wit_desk"
        ),
        # A staged type's template picks the path (ADR-041; 0093).
        ForeignKeyConstraint(
            ["tenant_id", "type", "stage_path"],
            [
                "work_item_stage_paths.tenant_id",
                "work_item_stage_paths.type",
                "work_item_stage_paths.code",
            ],
            name="fk_work_item_templates_stage_path",
        ),
        CheckConstraint(
            "stage_rules IS NULL OR jsonb_typeof(stage_rules) = 'object'",
            name="stage_rules_object",
        ),
        CheckConstraint("cardinality(limited_group_ids) <= 50", name="limited_group_ids_count"),
        # WP-046a S5b (0155): the designer's layout and the form rules.
        CheckConstraint("layout IS NULL OR jsonb_typeof(layout) = 'object'", name="layout_object"),
        CheckConstraint(
            "jsonb_typeof(form_rules) = 'array' AND jsonb_array_length(form_rules) <= 50",
            name="form_rules_array",
        ),
        Index("ix_work_item_templates_tenant_type", "tenant_id", "type", "disabled_at"),
        Index(
            "uq_work_item_templates_tenant_type_default",
            "tenant_id",
            "type",
            unique=True,
            postgresql_where=text("is_default AND deleted_at IS NULL"),
        ),
    )

    type: Mapped[str] = mapped_column(String(20))
    code: Mapped[str | None] = mapped_column(String(40))
    labels: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    description: Mapped[str | None] = mapped_column(String(500))
    group_name: Mapped[str | None] = mapped_column(String(60))
    is_default: Mapped[bool] = mapped_column(Boolean, server_default="false")
    for_requesters: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # Offered only to these support groups' members when creating (REQ-PRB-021; 0109); empty:
    # everyone. What is seen is never narrowed: a record from it stays visible as before (AC2).
    limited_group_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), server_default=text("'{}'::uuid[]")
    )
    field_rules: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    defaults: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    copied_from_id: Mapped[uuid.UUID | None]
    disabled_at: Mapped[datetime | None]
    # The desk the template belongs to (REQ-ESM-002, D-061).
    desk_id: Mapped[uuid.UUID]
    # The transition set records from this template follow; NULL: the type's standard one.
    lifecycle: Mapped[str | None] = mapped_column(String(40))
    # Staged types (ADR-041; 0093): the path its records take, and per stage, per field, whether
    # it is shown, required to leave the stage, or read-only while in it (REQ-REL-011, -013).
    stage_path: Mapped[str | None] = mapped_column(String(40))
    # A change template's own risk questionnaire (WP-045b, 0116); none: Appendix A's.
    risk_questionnaire: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    stage_rules: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    # WP-046a S1 (0141, REQ-INC-040): the tasks a record made from this template gets, each with
    # an optional condition on the new record's fields.
    tasks: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    # WP-046a S2 (0144, REQ-INC-040): the checklists a record made from this template gets.
    checklists: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    # WP-046a S5b (0155; REQ-INC-036, -037): the create form's sections for technicians and
    # requesters (NULL: one plain list), and the form rules the server enforces on every save.
    layout: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    form_rules: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )


# Description is sanitised HTML: tags and entities become spaces before indexing (migration 0020);
# the custom field text follows (written by the app with the values, migration 0021, ADR-030).
SEARCH_VECTOR = (
    "sx_search_vector(subject, regexp_replace(coalesce(description, ''),"
    " '<[^>]*>|&[a-zA-Z0-9#]+;', ' ', 'g') || ' ' || coalesce(custom_text, ''))"
)


class WorkItem(TenantEntity):
    """One ticket-like record of any type."""

    __tablename__ = "work_items"
    __table_args__ = (
        # WP-065 B7 (0264): charge-back reports by cost centre.
        Index("ix_work_items_charge_cost_centre_id", "tenant_id", "charge_cost_centre_id"),
        UniqueConstraint("tenant_id", "id", name="uq_work_items_tenant_id_id"),
        UniqueConstraint("tenant_id", "display_id", name="uq_work_items_tenant_id_display_id"),
        CheckConstraint("cardinality(notify_emails) <= 20", name="notify_emails_max"),
        # The "about to breach" and "breached" views (migration 0054).
        Index(
            "ix_work_items_tenant_first_response_sla_state",
            "tenant_id",
            "first_response_sla_state",
            postgresql_where=text("first_response_sla_state IN ('warning', 'breached')"),
        ),
        Index(
            "ix_work_items_tenant_resolution_sla_state",
            "tenant_id",
            "resolution_sla_state",
            postgresql_where=text("resolution_sla_state IN ('warning', 'breached')"),
        ),
        # REQ-SLA-006 (0241, built concurrently).
        Index(
            "ix_work_items_tenant_update_sla_state",
            "tenant_id",
            "update_sla_state",
            postgresql_where=text("update_sla_state IN ('warning', 'breached')"),
        ),
        UniqueConstraint(
            "tenant_id", "type", "display_number", name="uq_work_items_tenant_type_number"
        ),
        CheckConstraint(TYPE_CHECK, name="type_code"),
        # Major incidents (0177): the list and the marker filter.
        Index(
            "ix_work_items_tenant_major",
            "tenant_id",
            "type",
            postgresql_where=text("major AND deleted_at IS NULL"),
        ),
        CheckConstraint(_codes("channel", Channel), name="channel_code"),
        CheckConstraint(
            "outage_ended_at IS NULL OR outage_started_at IS NULL"
            " OR outage_ended_at >= outage_started_at",
            name="outage_order",
        ),
        CheckConstraint(
            "known_error_retired_at IS NULL OR "
            "(known_error_at IS NOT NULL AND known_error_retired_at >= known_error_at)",
            name="known_error_retired_after",
        ),
        CheckConstraint(_codes("status_category", StatusCategory), name="status_category_code"),
        CheckConstraint("impact IS NULL OR " + _codes("impact", Impact), name="impact_code"),
        CheckConstraint("urgency IS NULL OR " + _codes("urgency", Urgency), name="urgency_code"),
        CheckConstraint(_codes("priority", Priority), name="priority_code"),
        CheckConstraint(
            "priority_source IN ('matrix', 'manual', 'default', 'rule', 'catalog_item')",
            name="priority_source_code",
        ),
        # Service requests (WP-030, migration 0063): the item, its answers, the approval status.
        CheckConstraint(
            "approval_status IS NULL OR approval_status IN "
            "('not_needed', 'pending', 'approved', 'rejected', 'withdrawn', 'awaiting_answers')",
            name="approval_status_code",
        ),
        CheckConstraint("jsonb_typeof(answers) = 'object'", name="answers_object"),
        # WP-047a S1 (0193; REQ-SR-014): how many of the item; NULL is one.
        CheckConstraint(
            "quantity IS NULL OR (quantity >= 1 AND quantity <= 10000)", name="quantity_range"
        ),
        # WP-047b S1 (0205): the estimate and the frozen charge-back.
        CheckConstraint(
            "(estimated_cost IS NULL OR estimated_cost >= 0)"
            " AND (charged_amount IS NULL OR charged_amount >= 0)",
            name="money_not_negative",
        ),
        CheckConstraint(
            "estimate_period IS NULL OR estimate_period IN ('once', 'month', 'year')",
            name="estimate_period_code",
        ),
        # D-189 (0212): the approved estimate, never negative, with the estimate's periods.
        CheckConstraint(
            "(approved_estimate IS NULL OR approved_estimate >= 0)"
            " AND (approved_estimate_period IS NULL"
            " OR approved_estimate_period IN ('once', 'month', 'year'))",
            name="approved_estimate_valid",
        ),
        Index(
            "ix_work_items_charged",
            "tenant_id",
            "charged_at",
            postgresql_where=text("charged_at IS NOT NULL"),
        ),
        ForeignKeyConstraint(
            ["tenant_id", "catalog_item_id"],
            ["catalog_items.tenant_id", "catalog_items.id"],
            name="fk_work_items_catalog_item_id_catalog_items",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_wi_tenant_catalog_item",
            "tenant_id",
            "catalog_item_id",
            "id",
            postgresql_where=text("catalog_item_id IS NOT NULL"),
        ),
        CheckConstraint("length(btrim(subject)) BETWEEN 1 AND 250", name="subject_length"),
        CheckConstraint(
            "description IS NULL OR char_length(description) <= 100000", name="description_length"
        ),
        CheckConstraint("cardinality(tags) <= 20", name="tags_count"),
        CheckConstraint(
            "reopen_count >= 0 AND reassignment_count >= 0 AND paused_seconds >= 0",
            name="counters_positive",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "requester_id"], ["users.tenant_id", "users.id"], name="fk_wi_requester"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "on_behalf_of_id"],
            ["users.tenant_id", "users.id"],
            name="fk_wi_on_behalf_of",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "technician_id"],
            ["users.tenant_id", "users.id"],
            name="fk_wi_technician",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "site_id"], ["sites.tenant_id", "sites.id"], name="fk_wi_site"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "department_id"],
            ["departments.tenant_id", "departments.id"],
            name="fk_wi_department",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "desk_id"], ["desks.tenant_id", "desks.id"], name="fk_wi_desk"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "group_id"],
            ["support_groups.tenant_id", "support_groups.id"],
            name="fk_wi_group",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "category_id"],
            ["work_item_categories.tenant_id", "work_item_categories.id"],
            name="fk_wi_category",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "template_id"],
            ["work_item_templates.tenant_id", "work_item_templates.id"],
            name="fk_wi_template",
        ),
        CheckConstraint(
            f"impact_details IS NULL OR char_length(impact_details) <= {IMPACT_DETAILS_MAX}",
            name="impact_details_length",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "type", "status"],
            [
                "work_item_statuses.tenant_id",
                "work_item_statuses.type",
                "work_item_statuses.code",
            ],
            name="fk_wi_status",
        ),
        # Lists: tenant and type first, then the usual narrowing column, then the sort, then id.
        Index(
            "ix_wi_tenant_type_cat_updated",
            "tenant_id",
            "type",
            "status_category",
            "updated_at",
            "id",
        ),
        Index("ix_wi_tenant_type_updated", "tenant_id", "type", "updated_at", "id"),
        Index("ix_wi_tenant_type_created", "tenant_id", "type", "created_at", "id"),
        # Reports (lane C, WP-035): resolution trends and MTTR; by category.
        Index(
            "ix_wi_tenant_type_resolved",
            "tenant_id",
            "type",
            "resolved_at",
            postgresql_where=text("resolved_at IS NOT NULL"),
        ),
        Index("ix_wi_tenant_type_category", "tenant_id", "type", "category_id", "status_category"),
        Index(
            "ix_wi_tenant_type_group",
            "tenant_id",
            "type",
            "group_id",
            "status_category",
            "updated_at",
            "id",
        ),
        Index(
            "ix_wi_tenant_type_technician",
            "tenant_id",
            "type",
            "technician_id",
            "status_category",
            "updated_at",
            "id",
        ),
        Index(
            "ix_wi_tenant_type_requester", "tenant_id", "type", "requester_id", "created_at", "id"
        ),
        # The erasure's "records this person requested" (ADR-052; 0166, built concurrently).
        Index("ix_wi_tenant_requester_id", "tenant_id", "requester_id", "id"),
        Index(
            "ix_wi_tenant_on_behalf_id",
            "tenant_id",
            "on_behalf_of_id",
            "id",
            postgresql_where=text("on_behalf_of_id IS NOT NULL"),
        ),
        Index("ix_wi_tenant_type_site", "tenant_id", "type", "site_id", "status_category", "id"),
        Index("ix_wi_tenant_type_priority", "tenant_id", "type", "priority", "id"),
        Index("ix_wi_tenant_type_display_number", "tenant_id", "type", "display_number"),
        Index(
            "ix_wi_tenant_unassigned_site",
            "tenant_id",
            "type",
            "site_id",
            "updated_at",
            "id",
            postgresql_where=text("group_id IS NULL AND technician_id IS NULL"),
        ),
        Index("ix_wi_tags", "tags", postgresql_using="gin"),
        # Search (WP-027, ADR-029): full text, and trigrams of the subject for typos.
        Index("ix_wi_search_vector", "search_vector", postgresql_using="gin"),
        Index(
            "ix_wi_search_subject",
            "search_subject",
            postgresql_using="gin",
            postgresql_ops={"search_subject": "gin_trgm_ops"},
        ),
        Index(
            "ix_wi_custom",
            "custom",
            postgresql_using="gin",
            postgresql_ops={"custom": "jsonb_path_ops"},
        ),
        # Auto-close (REQ-INC-096): resolved records whose requester was told.
        Index(
            "ix_wi_resolution_notified",
            "tenant_id",
            "resolution_notified_at",
            postgresql_where=text(
                "status_category = 'resolved' AND resolution_notified_at IS NOT NULL"
            ),
        ),
    )

    type: Mapped[str] = mapped_column(String(20))
    display_id: Mapped[str] = mapped_column(String(30))
    display_number: Mapped[int] = mapped_column(BigInteger)
    subject: Mapped[str] = mapped_column(String(250))
    description: Mapped[str | None] = mapped_column(Text)  # sanitised HTML
    requester_id: Mapped[uuid.UUID]
    on_behalf_of_id: Mapped[uuid.UUID | None]
    channel: Mapped[str] = mapped_column(String(20))
    # Addresses that get the record's public replies, never its notes (REQ-INC-066; up to 20).
    notify_emails: Mapped[list[str]] = mapped_column(ARRAY(String(320)), server_default="{}")
    site_id: Mapped[uuid.UUID | None]
    # From the requester by default, changeable (REQ-INC-016, WP-021).
    department_id: Mapped[uuid.UUID | None]
    # Every record belongs to a desk from MVP (REQ-ESM-002, D-061): the IT desk until ESM.
    desk_id: Mapped[uuid.UUID]
    group_id: Mapped[uuid.UUID | None]
    technician_id: Mapped[uuid.UUID | None]
    category_id: Mapped[uuid.UUID | None]
    impact: Mapped[str | None] = mapped_column(String(30))
    # Plain text: who and what is affected, in the reporter's words (REQ-INC-001).
    impact_details: Mapped[str | None] = mapped_column(Text)
    urgency: Mapped[str | None] = mapped_column(String(30))
    priority: Mapped[str] = mapped_column(String(10))
    # Support level, a code of the `level` pick list (REQ-INC-007); retired codes stay readable.
    level: Mapped[str | None] = mapped_column(String(40))
    # Problems (WP-044a s2, REQ-PRB-005, -006): codes from the type's pick lists, the outage.
    problem_type: Mapped[str | None] = mapped_column(String(40))
    root_cause_category: Mapped[str | None] = mapped_column(String(40))
    outage_started_at: Mapped[datetime | None]
    outage_ended_at: Mapped[datetime | None]
    # Problems' analysis (WP-044b, REQ-PRB-030): sanitised rich text. The root cause is shown
    # only to holders of problems.view_root_cause (D-140 Q7) and never indexed for search.
    root_cause: Mapped[str | None] = mapped_column(Text)
    # REQ-INC-102 (0169): resolved at first contact, as suggested at resolution and confirmed or
    # changed by the technician; null until resolved.
    first_contact_resolution: Mapped[bool | None] = mapped_column(Boolean)
    # WP-046b S4 (0177, REQ-INC-141): declared major, when, by whom and why. The reason is free
    # text: kept here and in the audit entry's personal part, never in field history values.
    major: Mapped[bool] = mapped_column(Boolean, server_default="false")
    major_declared_at: Mapped[datetime | None]
    major_declared_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    major_reason: Mapped[str | None] = mapped_column(String(500))
    symptoms: Mapped[str | None] = mapped_column(Text)
    # Known errors (WP-044b s3, REQ-PRB-034..042): the workaround incident technicians see,
    # when it was marked a known error, and when that was retired by a permanent fix.
    workaround: Mapped[str | None] = mapped_column(Text)
    # The problem review (WP-044b s4, REQ-PRB-053): what happened, lessons, follow-up actions.
    review_summary: Mapped[str | None] = mapped_column(Text)
    review_lessons: Mapped[str | None] = mapped_column(Text)
    review_actions: Mapped[str | None] = mapped_column(Text)
    # A known error accepted without a fix (s4, REQ-PRB-050): when, and when to look again.
    accepted_at: Mapped[datetime | None]
    accept_review_at: Mapped[datetime | None]
    known_error_at: Mapped[datetime | None]
    known_error_retired_at: Mapped[datetime | None]
    template_id: Mapped[uuid.UUID | None]
    # Service requests (WP-030): the catalog item, the form's answers (Any: JSON values), and
    # the approval status; NULL / empty on incidents.
    catalog_item_id: Mapped[uuid.UUID | None]
    # WP-047b S4a (0250; REQ-CAT-025): the item's version it was raised on (its form, approval and
    # plan); NULL on incidents and on requests from before 0250 (they read the live item).
    catalog_item_version: Mapped[int | None] = mapped_column(Integer)
    answers: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    approval_status: Mapped[str | None] = mapped_column(String(20))
    # WP-047a S3b (0197; REQ-SR-041): the approval round its rows count in; a restart opens the
    # next, earlier rounds staying in history only.
    approval_round: Mapped[int] = mapped_column(Integer, server_default="1")
    # WP-047a S1 (0193): quantity (REQ-SR-014), needed-by and expected delivery (REQ-SR-015).
    quantity: Mapped[int | None] = mapped_column(Integer)
    needed_by: Mapped[datetime | None]
    # WP-047b S1 (0205): the estimate snapshotted at submission (D-184), and what a fulfilled
    # request charged, frozen then (REQ-CAT-021 AC1). Base currency (D-164).
    estimated_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    estimate_period: Mapped[str | None] = mapped_column(String(10))
    # D-189 (0212): the estimate as approved: fixed when the approval completes (at submission
    # when no approval is needed) and again on a re-approval (D-192); what fulfilment charges.
    approved_estimate: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    approved_estimate_period: Mapped[str | None] = mapped_column(String(10))
    charge_department_id: Mapped[uuid.UUID | None]
    charge_cost_centre: Mapped[str | None] = mapped_column(String(100))
    # WP-065 B7 (0264, D-231): the organization's cost centre by ID; the text keeps its code.
    charge_cost_centre_id: Mapped[uuid.UUID | None]
    charged_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    charged_at: Mapped[datetime | None]
    expected_delivery_at: Mapped[datetime | None]
    # The item's "count approval time" kept at submission (REQ-SR-007 AC2, WP-030 s2): the SLA
    # clock keeps running while it waits for approval.
    sla_counts_approval: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # The item's own SLA policy (REQ-SR-006), kept at submission: it wins over the conditions.
    item_sla_policy_id: Mapped[uuid.UUID | None]
    # Custom field values by key (WP-026, metadata module); typed JSON, GIN-indexed.
    custom: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    # WP-047a S2a (0194): a request's approval stages as submitted (`domain/stage_snapshot`).
    approval_stages: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Their free text (text, long text, email, phone, web address), kept on every save for
    # search: a generated column cannot tell free text from choice codes (D-087).
    custom_text: Mapped[str | None] = mapped_column(Text)
    priority_source: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(40))
    status_category: Mapped[str] = mapped_column(String(10))
    status_reason_code: Mapped[str | None] = mapped_column(String(40))
    status_reason_text: Mapped[str | None] = mapped_column(Text)
    status_before_cancel: Mapped[str | None] = mapped_column(String(40))
    # WP-044a: where a record put on hold resumes (Appendix A, problems).
    status_before_pause: Mapped[str | None] = mapped_column(String(40))
    # The transition set it follows, from its template at creation (WP-044a s4, REQ-PRB-025).
    lifecycle: Mapped[str] = mapped_column(String(40), server_default=STANDARD_LIFECYCLE)
    # The fix (REQ-INC-090), sanitised rich text; cleared on reopen (history keeps it).
    resolution: Mapped[str | None] = mapped_column(Text)
    # A code of the closure_code pick list (REQ-INC-093); cleared on reopen (history keeps it).
    closure_code: Mapped[str | None] = mapped_column(String(40))
    # When the requester was told of the resolution: auto-close counts from here, never without.
    resolution_notified_at: Mapped[datetime | None]
    # A requester reply after the reopen window starts a new record following this one (098).
    follows_id: Mapped[uuid.UUID | None]
    status_changed_at: Mapped[datetime] = mapped_column(server_default=func.now())
    tags: Mapped[list[str]] = mapped_column(ARRAY(String(40)), server_default="{}")
    # Staged types (ADR-041): the current stage, the path it follows and the life cycle version
    # it runs on (REQ-CHG-030). NULL for types without stages.
    stage: Mapped[str | None] = mapped_column(String(40))
    stage_path: Mapped[str | None] = mapped_column(String(40))
    lifecycle_version: Mapped[int | None] = mapped_column(Integer)
    first_assigned_at: Mapped[datetime | None]
    first_responded_at: Mapped[datetime | None]
    resolved_at: Mapped[datetime | None]
    # The latest restore from the trash (Haider, 2026-11-10): SLA reports filter on it.
    restored_at: Mapped[datetime | None]
    closed_at: Mapped[datetime | None]
    last_reopened_at: Mapped[datetime | None]
    reopen_count: Mapped[int] = mapped_column(Integer, server_default="0")
    reassignment_count: Mapped[int] = mapped_column(Integer, server_default="0")
    paused_since: Mapped[datetime | None]
    paused_seconds: Mapped[int] = mapped_column(BigInteger, server_default="0")
    # Filled by the SLA module (WP-025); NULL means "no SLA applies" (REQ-INC-011).
    sla_policy_id: Mapped[uuid.UUID | None]
    first_response_due_at: Mapped[datetime | None]
    resolution_due_at: Mapped[datetime | None]
    # Each target's state (running, warning, paused, met, breached, stopped) and whether it was
    # ever breached, for lists, filters and the SLA views (WP-025 session 3, REQ-SLA-019, 020).
    first_response_sla_state: Mapped[str | None] = mapped_column(String(20))
    resolution_sla_state: Mapped[str | None] = mapped_column(String(20))
    first_response_breached: Mapped[bool] = mapped_column(Boolean, server_default="false")
    resolution_breached: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # REQ-SLA-006 (0241): the update cadence target's current window, and whether any window was
    # ever missed; `last_public_update_at` is a staff member's last public reply or public note.
    last_public_update_at: Mapped[datetime | None]
    update_due_at: Mapped[datetime | None]
    update_sla_state: Mapped[str | None] = mapped_column(String(20))
    update_breached: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # REQ-SLA-018 (0230): business time paused on the SLA (`paused_seconds` is calendar time).
    sla_paused_seconds: Mapped[int] = mapped_column(BigInteger, server_default="0")
    # REQ-SLA-021 (0229): the breach reason given, mirrored for reports (sla owns the list).
    sla_breach_reason_id: Mapped[uuid.UUID | None]
    # Search (migrations 0020, 0021): generated by the database from subject, description and the
    # custom field text. Columns of the table, not of the mapped object: the ORM never loads or
    # returns them; search queries use `WorkItem.__table__.c` (work_items/service/search.py).
    search_vector: Unmapped[Any] = unmapped_column(
        TSVECTOR, Computed(SEARCH_VECTOR, persisted=True)
    )
    search_subject: Unmapped[str] = unmapped_column(
        Text, Computed("sx_search_normalize(subject)", persisted=True)
    )


def _work_item_fk(name: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["tenant_id", "work_item_id"], ["work_items.tenant_id", "work_items.id"], name=name
    )


class WorkItemConversation(TenantEntity):
    """One reply or note on a work item (REQ-INC-057/058/061). The body is sanitised HTML."""

    __tablename__ = "work_item_conversations"
    __table_args__ = (
        _work_item_fk("fk_wic_work_item"),
        CheckConstraint(_codes("kind", EntryKind), name="kind_code"),
        CheckConstraint(_codes("visibility", Visibility), name="visibility_code"),
        # Replies go to the requester and others: always public.
        CheckConstraint("kind = 'note' OR visibility = 'public'", name="reply_is_public"),
        CheckConstraint(
            "reply_mode IS NULL OR " + _codes("reply_mode", ReplyMode), name="reply_mode_code"
        ),
        CheckConstraint("(kind = 'reply') = (reply_mode IS NOT NULL)", name="reply_has_mode"),
        CheckConstraint(
            "delivery_state IS NULL OR " + _codes("delivery_state", DeliveryState),
            name="delivery_state_code",
        ),
        CheckConstraint(
            "delivery_reason IS NULL OR " + _codes("delivery_reason", DeliveryReason),
            name="delivery_reason_code",
        ),
        CheckConstraint("(kind = 'reply') = (delivery_state IS NOT NULL)", name="reply_delivery"),
        CheckConstraint("char_length(body) BETWEEN 1 AND 100000", name="body_length"),
        Index("ix_wic_tenant_item_created", "tenant_id", "work_item_id", "created_at", "id"),
    )

    work_item_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(10))
    visibility: Mapped[str] = mapped_column(String(10))
    reply_mode: Mapped[str | None] = mapped_column(String(10))
    body: Mapped[str] = mapped_column(Text)
    # Replies: {"to": [email, ...], "cc": [email, ...]} as the composer sent them.
    recipients: Mapped[dict[str, list[str]] | None] = mapped_column(JSONB)
    delivery_state: Mapped[str | None] = mapped_column(String(20))
    delivery_reason: Mapped[str | None] = mapped_column(String(40))
    # When the e-mail's state last moved: a late, older update never overwrites a newer one.
    delivery_updated_at: Mapped[datetime | None]
    first_response: Mapped[bool] = mapped_column(Boolean, server_default="false")
    mentioned_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), server_default="{}"
    )
    # An automatic reply that came in (out-of-office): kept so the timeline can mark it (WP-024).
    automatic: Mapped[bool] = mapped_column(Boolean, server_default="false")


class WorkItemAsset(TenantEntity):
    """An asset linked to a work item (REQ-AST-025). Unlinking soft-deletes the row.

    Only the asset's ID: work items never read asset tables (CLAUDE.md rule e) and name an
    asset through `assets.asset_refs`, so there is no foreign key to it.
    """

    __tablename__ = "work_item_assets"
    __table_args__ = (
        _work_item_fk("fk_work_item_assets_work_item"),
        Index(
            "uq_wia_tenant_item_asset",
            "tenant_id",
            "work_item_id",
            "asset_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_wia_tenant_asset",
            "tenant_id",
            "asset_id",
            "work_item_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    work_item_id: Mapped[uuid.UUID]
    asset_id: Mapped[uuid.UUID]
    source: Mapped[str] = mapped_column(String(20), server_default="ui")


class WorkItemVendor(TenantEntity):
    """A vendor linked to a work item (BID-035). Unlinking soft-deletes the row.

    Only the vendor's ID: work items never read procurement tables (CLAUDE.md rule e). A vendor
    is checked with `procurement.vendor_problem` and named with `procurement.vendor_names`.
    """

    __tablename__ = "work_item_vendors"
    __table_args__ = (
        _work_item_fk("fk_work_item_vendors_work_item"),
        Index(
            "uq_wiv_tenant_item_vendor",
            "tenant_id",
            "work_item_id",
            "vendor_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_wiv_tenant_vendor",
            "tenant_id",
            "vendor_id",
            "work_item_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    work_item_id: Mapped[uuid.UUID]
    vendor_id: Mapped[uuid.UUID]
    source: Mapped[str] = mapped_column(String(20), server_default="ui")


class WorkItemContract(TenantEntity):
    """A contract linked to a work item (BID-035). Unlinking soft-deletes the row.

    Only the contract's ID (rule e); checked and named with `procurement.contract_refs`, so a
    contract the reader may not see is never named, and a removed one reads as removed.
    """

    __tablename__ = "work_item_contracts"
    __table_args__ = (
        _work_item_fk("fk_work_item_contracts_work_item"),
        Index(
            "uq_wic_tenant_item_contract",
            "tenant_id",
            "work_item_id",
            "contract_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_wic_tenant_contract",
            "tenant_id",
            "contract_id",
            "work_item_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    work_item_id: Mapped[uuid.UUID]
    contract_id: Mapped[uuid.UUID]
    source: Mapped[str] = mapped_column(String(20), server_default="ui")


class WorkItemCi(TenantEntity):
    """A configuration item linked to a work item (WP-053 S5; REQ-CMDB-019). Unlinking soft-deletes.

    Only the CI's ID: work items never read CMDB tables (CLAUDE.md rule e). A CI is named through
    `cmdb.ci_refs` when read, so a CI the reader may not see is never named, in the record or in
    its history. `at_creation`: linked as the record was raised (a CI's "Raise" menu, AC1).
    """

    __tablename__ = "work_item_cis"
    __table_args__ = (
        _work_item_fk("fk_work_item_cis_work_item"),
        Index(
            "uq_wic_tenant_item_ci",
            "tenant_id",
            "work_item_id",
            "ci_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_wic_tenant_ci",
            "tenant_id",
            "ci_id",
            "work_item_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    work_item_id: Mapped[uuid.UUID]
    ci_id: Mapped[uuid.UUID]
    source: Mapped[str] = mapped_column(String(20), server_default="ui")
    at_creation: Mapped[bool] = mapped_column(Boolean, server_default="false")


class WorkItemExternalKey(TenantEntity):
    """An outside problem's one incident for life (WP-053 S7a, D-050; 0210).

    `(source_kind, source_id, external_id)` names the problem (a MonetX connection's problem ID);
    `work_item_id` is the incident it made and `last_version` the newest version applied. Never
    deleted or repointed: a merged incident is followed along `merged_into` when read, so the
    loser's key can never make a new incident (the coordinator's condition 3).
    """

    __tablename__ = "work_item_external_keys"
    __table_args__ = (
        _work_item_fk("fk_work_item_external_keys_work_item"),
        Index(
            "uq_wiek_tenant_source_external",
            "tenant_id",
            "source_kind",
            "source_id",
            "external_id",
            unique=True,
        ),
        Index("ix_wiek_tenant_item", "tenant_id", "work_item_id"),
        CheckConstraint(
            "source_kind IN ('monetx', 'alert_webhook')", name="ck_wiek_source_kind_code"
        ),
    )

    source_kind: Mapped[str] = mapped_column(String(20))
    source_id: Mapped[uuid.UUID]
    external_id: Mapped[str] = mapped_column(String(200))
    work_item_id: Mapped[uuid.UUID]
    last_version: Mapped[int] = mapped_column(BigInteger)


class WorkItemAnnouncement(TenantEntity):
    """An announcement made from a work item (WP-046b S4, REQ-INC-129).

    Kept by work_items: the announcements module owns the announcement and never reads this. The
    link grants nobody anything: each side keeps its own access rules (lane B).
    """

    __tablename__ = "work_item_announcements"
    __table_args__ = (
        _work_item_fk("fk_work_item_announcements_work_item"),
        Index(
            "uq_work_item_announcements_pair",
            "tenant_id",
            "work_item_id",
            "announcement_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_work_item_announcements_announcement", "tenant_id", "announcement_id"),
    )

    work_item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    announcement_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))


class WorkItemFollower(TenantEntity):
    """Someone following a work item (REQ-INC-056/151). Unfollowing soft-deletes the row.

    `grants_access` (D-068): the follower may open the record, see it live and add private notes
    even outside their own scope; only a hand-over (and later, sharing) grants it. Following for
    any other reason never widens what someone may see (REQ-INC-063).
    """

    __tablename__ = "work_item_followers"
    __table_args__ = (
        _work_item_fk("fk_wif_work_item"),
        ForeignKeyConstraint(
            ["tenant_id", "user_id"], ["users.tenant_id", "users.id"], name="fk_wif_user"
        ),
        CheckConstraint(_codes("reason", FollowReason), name="reason_code"),
        Index(
            "uq_wif_tenant_item_user",
            "tenant_id",
            "work_item_id",
            "user_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_wif_tenant_user_access",
            "tenant_id",
            "user_id",
            "work_item_id",
            postgresql_where=text("deleted_at IS NULL AND grants_access"),
        ),
    )

    work_item_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID]
    reason: Mapped[str] = mapped_column(String(20))
    grants_access: Mapped[bool] = mapped_column(Boolean, server_default="false")


class WorkItemReplyTemplate(TenantEntity):
    """A reply template (REQ-INC-058, -041) or a resolution template (REQ-INC-042).

    Its text per language (`bodies`); personal (its owner's only) or shared (the settings right
    to write; `group_ids` limits who is offered it); a resolution template's categories come
    first for those categories. `body` is the pre-0154 single text, kept until a contract step.
    """

    __tablename__ = "work_item_reply_templates"
    __table_args__ = (
        CheckConstraint(TYPE_CHECK, name="type_code"),
        CheckConstraint("length(btrim(name)) BETWEEN 1 AND 120", name="name_length"),
        CheckConstraint(
            "body IS NULL OR char_length(body) BETWEEN 1 AND 100000", name="body_length"
        ),
        CheckConstraint("kind IN ('reply', 'resolution')", name="kind_code"),
        CheckConstraint("visibility IN ('personal', 'shared')", name="visibility_code"),
        CheckConstraint(
            "visibility <> 'personal' OR owner_id IS NOT NULL", name="personal_has_owner"
        ),
        CheckConstraint("jsonb_typeof(bodies) = 'object'", name="bodies_object"),
        CheckConstraint(
            "subject IS NULL OR length(btrim(subject)) BETWEEN 1 AND 200", name="subject_length"
        ),
        Index(
            "uq_wirt_tenant_type_kind_owner_name",
            "tenant_id",
            "type",
            "kind",
            text("coalesce(owner_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            text("lower(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    type: Mapped[str] = mapped_column(String(20))
    kind: Mapped[str] = mapped_column(String(10), server_default="reply")
    name: Mapped[str] = mapped_column(String(120))
    subject: Mapped[str | None] = mapped_column(String(200))
    body: Mapped[str | None] = mapped_column(Text)
    bodies: Mapped[dict[str, str]] = mapped_column(JSONB, server_default="{}")
    visibility: Mapped[str] = mapped_column(String(10), server_default="shared")
    owner_id: Mapped[uuid.UUID | None]
    group_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), server_default="{}"
    )
    category_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), server_default="{}"
    )


class WorkItemCancellationRequest(TenantEntity):
    """A requester's ask to cancel their record (WP-046b S5, 0184; REQ-INC-148 AC1).

    At most one pending per record. Decided by the assignee, else the group's members who may
    edit, else the type's service desk managers; the record stays open until then.
    """

    __tablename__ = "work_item_cancellation_requests"
    __table_args__ = (
        CheckConstraint(_codes("state", CancellationState), name="state_code"),
        CheckConstraint("length(btrim(reason)) BETWEEN 1 AND 2000", name="reason_length"),
        CheckConstraint(
            "(state IN ('approved', 'declined'))"
            " = (decided_by IS NOT NULL AND decided_at IS NOT NULL)",
            name="decided_shape",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "work_item_id"],
            ["work_items.tenant_id", "work_items.id"],
            name="fk_wicr_work_item",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "requested_by"], ["users.tenant_id", "users.id"], name="fk_wicr_requester"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "decided_by"], ["users.tenant_id", "users.id"], name="fk_wicr_decider"
        ),
        Index(
            "ix_work_item_cancellation_requests_tenant_item",
            "tenant_id",
            "work_item_id",
            "created_at",
        ),
        Index(
            "uq_work_item_cancellation_requests_tenant_item_pending",
            "tenant_id",
            "work_item_id",
            unique=True,
            postgresql_where=text("state = 'pending' AND deleted_at IS NULL"),
        ),
    )

    work_item_id: Mapped[uuid.UUID]
    requested_by: Mapped[uuid.UUID]
    reason: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(12), server_default="pending")
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(Text)


class WorkItemView(TenantEntity):
    """A saved view (REQ-INC-106): a filter in the shared DSL, columns and sort, by its owner.

    `filter` and `sort` are the list API's own parameters, stored as sent (AC3). A view is
    private, shared with chosen support groups, or shared with everyone who may see the list;
    only its owner changes or removes it (D-111).
    """

    __tablename__ = "work_item_views"
    __table_args__ = (
        CheckConstraint(TYPE_CHECK, name="type_code"),
        CheckConstraint(_codes("visibility", ViewVisibility), name="visibility_code"),
        CheckConstraint("length(btrim(name)) BETWEEN 1 AND 120", name="name_length"),
        CheckConstraint("jsonb_array_length(columns) <= 40", name="columns_limit"),
        ForeignKeyConstraint(
            ["tenant_id", "owner_id"], ["users.tenant_id", "users.id"], name="fk_wiv_owner"
        ),
        Index(
            "uq_wiv_tenant_type_owner_name",
            "tenant_id",
            "type",
            "owner_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        CheckConstraint(
            "(visibility = 'groups') = (cardinality(group_ids) > 0) "
            "AND cardinality(group_ids) <= 50",
            name="groups_when_shared_with_groups",
        ),
        Index(
            "ix_wiv_tenant_type_shared",
            "tenant_id",
            "type",
            postgresql_where=text("deleted_at IS NULL AND visibility <> 'private'"),
        ),
    )

    type: Mapped[str] = mapped_column(String(20))
    owner_id: Mapped[uuid.UUID]
    name: Mapped[str] = mapped_column(String(120))
    visibility: Mapped[str] = mapped_column(String(10))
    # visibility "groups": the support groups whose members see the view.
    group_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), server_default="{}"
    )
    # The list API's `filter` (FilterExpression JSON) or null for "everything I may see".
    filter: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # [{"key": "subject", "width": 240}, ...]; empty = the default columns.
    columns: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    sort: Mapped[str | None] = mapped_column(String(200))
    # D-176: when the view audit last made it private, and the filter field that caused it (the
    # administrators' report and the owner's notice); kept if it is shared again.
    unshared_at: Mapped[datetime | None]
    unshared_field: Mapped[str | None] = mapped_column(String(80))


class WorkItemRead(TenantKeyed, Base):
    """The version of a record someone last opened, for unread markers (REQ-INC-115 AC2).

    Personal: never shown to anyone else, removed with the person (erasure). One row per
    person and record, moved forward only (an older tab never marks a newer change as seen).
    """

    __tablename__ = "work_item_reads"
    __table_args__ = (
        _work_item_fk("fk_wir_work_item"),
        ForeignKeyConstraint(
            ["tenant_id", "user_id"], ["users.tenant_id", "users.id"], name="fk_wir_user"
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    work_item_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    seen_version: Mapped[int] = mapped_column(BigInteger)
    seen_at: Mapped[datetime] = mapped_column(server_default=func.now())


class WorkItemViewFavourite(TenantKeyed, Base):
    """A saved view someone starred, so it shows first in their picker (REQ-INC-107 AC1).

    Personal and never shown to anyone else; un-starring removes the row (a preference, not a
    business record, like a task dependency). The view must still be one they may use: the
    picker reads favourites only through `_seen_by`, so a view unshared from them drops out.
    """

    __tablename__ = "work_item_view_favourites"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "user_id"], ["users.tenant_id", "users.id"], name="fk_wivf_user"
        ),
        Index("ix_work_item_view_favourites_tenant_view", "tenant_id", "view_id"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    view_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("work_item_views.id", ondelete="CASCADE"), primary_key=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class WorkItemListSetting(TenantEntity):
    """One user's columns, sort and page size for one view (REQ-INC-104 AC1/AC3, 110).

    `view_key` is a built-in view code or `custom:<view id>`; settings never cross views.
    """

    __tablename__ = "work_item_list_settings"
    __table_args__ = (
        CheckConstraint(TYPE_CHECK, name="type_code"),
        CheckConstraint("page_size IN (25, 50, 100)", name="page_size_choice"),
        CheckConstraint(
            f"row_colour_by IS NULL OR {_codes('row_colour_by', RowColourBy)}",
            name="row_colour_by_code",
        ),
        CheckConstraint(f"layout IS NULL OR {_codes('layout', ListLayout)}", name="layout_code"),
        CheckConstraint(
            f"group_by IS NULL OR {_codes('group_by', BoardGroupBy)}", name="group_by_code"
        ),
        CheckConstraint("jsonb_array_length(columns) <= 40", name="columns_limit"),
        ForeignKeyConstraint(
            ["tenant_id", "user_id"], ["users.tenant_id", "users.id"], name="fk_wils_user"
        ),
        Index(
            "uq_wils_tenant_user_type_view",
            "tenant_id",
            "user_id",
            "type",
            "view_key",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    type: Mapped[str] = mapped_column(String(20))
    user_id: Mapped[uuid.UUID]
    view_key: Mapped[str] = mapped_column(String(60))
    columns: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    sort: Mapped[str | None] = mapped_column(String(200))
    page_size: Mapped[int] = mapped_column(Integer, server_default="50")
    # REQ-INC-115 AC1: their own row colouring for this view; NULL: the tenant's default.
    row_colour_by: Mapped[str | None] = mapped_column(String(10))
    # REQ-INC-111 (0182): their own layout for this view (NULL: the table) and the board's columns
    # (NULL: status).
    layout: Mapped[str | None] = mapped_column(String(10))
    group_by: Mapped[str | None] = mapped_column(String(12))


class WorkItemBulkJob(TenantEntity):
    """A bulk change of up to 1,000 records (REQ-INC-119/120), run by the consumers worker.

    The records are frozen when the job starts (`record_ids`); each runs as the requester
    (`created_by`) with its own permissions, transitions and closure rules. `results` holds one
    entry per finished record: {"id", "display_id", "outcome", "code", "params"}.
    """

    __tablename__ = "work_item_bulk_jobs"
    __table_args__ = (
        CheckConstraint(TYPE_CHECK, name="type_code"),
        CheckConstraint(_codes("action", BulkAction), name="action_code"),
        CheckConstraint(_codes("status", BulkStatus), name="status_code"),
        CheckConstraint("cardinality(record_ids) BETWEEN 1 AND 1000", name="record_limit"),
        CheckConstraint("processed BETWEEN 0 AND total", name="processed_range"),
        Index("ix_wibj_tenant_creator_created", "tenant_id", "created_by", "created_at"),
        Index(
            "ix_wibj_tenant_pending",
            "tenant_id",
            "created_at",
            postgresql_where=text("status IN ('queued', 'running') AND deleted_at IS NULL"),
        ),
    )

    type: Mapped[str] = mapped_column(String(20))
    action: Mapped[str] = mapped_column(String(20))
    # Edit: only the changed fields; assign: technician and group; resolve/close: their fields.
    changes: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    source: Mapped[str] = mapped_column(String(20))  # history source of the request (ui, api)
    record_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)))
    status: Mapped[str] = mapped_column(String(20))
    total: Mapped[int] = mapped_column(Integer)
    processed: Mapped[int] = mapped_column(Integer, server_default="0")
    done_count: Mapped[int] = mapped_column(Integer, server_default="0")
    skipped_count: Mapped[int] = mapped_column(Integer, server_default="0")
    results: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default="[]")
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class WorkItemChecklist(TenantEntity):
    """A checklist on a work item (REQ-INC-077); a library copy is the record's own (AC3)."""

    __tablename__ = "work_item_checklists"
    __table_args__ = (
        _work_item_fk("fk_wicl_work_item"),
        CheckConstraint("length(btrim(title)) BETWEEN 1 AND 200", name="title_length"),
        Index(
            "ix_wicl_tenant_item_position",
            "tenant_id",
            "work_item_id",
            "position",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    work_item_id: Mapped[uuid.UUID]
    title: Mapped[str] = mapped_column(String(200))
    position: Mapped[int] = mapped_column(Integer)
    library_id: Mapped[uuid.UUID | None]


class WorkItemChecklistItem(TenantEntity):
    """One checklist item: ticked by whom and when (REQ-INC-077 AC1)."""

    __tablename__ = "work_item_checklist_items"
    __table_args__ = (
        _work_item_fk("fk_wicli_work_item"),
        CheckConstraint("length(btrim(text)) BETWEEN 1 AND 500", name="text_length"),
        # Ticked by someone, or by the system on close (no person); never a person without a time.
        CheckConstraint("done_by IS NULL OR done_at IS NOT NULL", name="done_pair"),
        Index(
            "ix_wicli_tenant_checklist_position",
            "tenant_id",
            "checklist_id",
            "position",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    checklist_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("work_item_checklists.id"))
    work_item_id: Mapped[uuid.UUID]
    text: Mapped[str] = mapped_column(String(500))
    position: Mapped[int] = mapped_column(Integer)
    done_at: Mapped[datetime | None]
    done_by: Mapped[uuid.UUID | None]


class ChecklistLibrary(TenantEntity):
    """An admin's checklist for one work item type (REQ-INC-078): translatable, its items."""

    __tablename__ = "checklist_library"
    __table_args__ = (
        CheckConstraint("jsonb_typeof(items) = 'array'", name="items_array"),
        Index(
            "ix_checklist_library_tenant_type",
            "tenant_id",
            "type",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    type: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))
    labels: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    items: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    disabled_at: Mapped[datetime | None]


class WorkItemReminder(TenantEntity):
    """A person's own reminder on a record (REQ-INC-082): never shown to anyone else (AC2)."""

    __tablename__ = "work_item_reminders"
    __table_args__ = (
        _work_item_fk("fk_wir_work_item"),
        ForeignKeyConstraint(
            ["tenant_id", "user_id"], ["users.tenant_id", "users.id"], name="fk_wir_user"
        ),
        CheckConstraint("length(btrim(note)) BETWEEN 1 AND 500", name="note_length"),
        CheckConstraint("alert_minutes BETWEEN 0 AND 10080", name="alert_range"),
        Index(
            "ix_wir_tenant_user_open",
            "tenant_id",
            "user_id",
            "remind_at",
            postgresql_where=text("deleted_at IS NULL AND done_at IS NULL"),
        ),
        Index(
            "ix_wir_tenant_item",
            "tenant_id",
            "work_item_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    work_item_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID]
    note: Mapped[str] = mapped_column(String(500))
    remind_at: Mapped[datetime]
    alert_minutes: Mapped[int] = mapped_column(Integer, server_default="0")
    alerted_at: Mapped[datetime | None]
    done_at: Mapped[datetime | None]


class WorkItemTask(TenantEntity):
    """A task on a work item (REQ-INC-072): its own status, owner, group, priority and due time.

    `position` orders a record's tasks; moving one renumbers the record's tasks in one save.
    """

    __tablename__ = "work_item_tasks"
    __table_args__ = (
        _work_item_fk("fk_wit_work_item"),
        ForeignKeyConstraint(
            ["tenant_id", "owner_id"], ["users.tenant_id", "users.id"], name="fk_wit_owner"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "done_by"], ["users.tenant_id", "users.id"], name="fk_wit_done_by"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "group_id"],
            ["support_groups.tenant_id", "support_groups.id"],
            name="fk_wit_group",
        ),
        CheckConstraint(_codes("status", TaskStatus), name="status_code"),
        CheckConstraint(_codes("priority", TaskPriority), name="priority_code"),
        CheckConstraint("length(btrim(title)) BETWEEN 1 AND 200", name="title_length"),
        # WP-047a S5 (0204): an ordinary task or an asset hand-over; values an object.
        CheckConstraint("kind IN ('task', 'asset_handover')", name="kind_code"),
        CheckConstraint("jsonb_typeof(field_values) = 'object'", name="field_values_object"),
        CheckConstraint("fields IS NULL OR jsonb_typeof(fields) = 'array'", name="fields_array"),
        CheckConstraint(
            "description IS NULL OR char_length(description) <= 4000", name="description_length"
        ),
        Index("ix_wit_tenant_item_position", "tenant_id", "work_item_id", "position", "id"),
        Index(
            "ix_wit_tenant_owner_open",
            "tenant_id",
            "owner_id",
            postgresql_where=text("deleted_at IS NULL AND status IN ('open', 'in_progress')"),
        ),
        CheckConstraint(
            "(workflow_instance_id IS NULL) = (workflow_command IS NULL)", name="workflow_pair"
        ),
        Index(
            "ix_wit_tenant_workflow",
            "tenant_id",
            "workflow_instance_id",
            "workflow_command",
            postgresql_where=text("workflow_instance_id IS NOT NULL"),
        ),
        # WP-046a S1 (0141, REQ-INC-073): an end is never before its start; sane ranges.
        CheckConstraint(
            "scheduled_end IS NULL OR scheduled_start IS NULL OR scheduled_end >= scheduled_start",
            name="scheduled_order",
        ),
        CheckConstraint(
            "actual_end IS NULL OR actual_start IS NULL OR actual_end >= actual_start",
            name="actual_order",
        ),
        CheckConstraint(
            "estimated_minutes IS NULL OR estimated_minutes BETWEEN 0 AND 525600",
            name="estimate_range",
        ),
        CheckConstraint(
            "percent_complete IS NULL OR percent_complete BETWEEN 0 AND 100", name="percent_range"
        ),
        CheckConstraint("extra_cost IS NULL OR extra_cost >= 0", name="cost_range"),
        CheckConstraint(
            "remind_before_minutes IS NULL OR remind_before_minutes BETWEEN 0 AND 10080",
            name="reminder_range",
        ),
    )

    work_item_id: Mapped[uuid.UUID]
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    owner_id: Mapped[uuid.UUID | None]
    group_id: Mapped[uuid.UUID | None]
    status: Mapped[str] = mapped_column(String(20), server_default="open")
    # WP-045d (0133): the stage of a staged record the task belongs to (REQ-CHG-088).
    stage: Mapped[str | None] = mapped_column(String(40))
    priority: Mapped[str] = mapped_column(String(10), server_default="normal")
    due_at: Mapped[datetime | None]
    position: Mapped[int] = mapped_column(Integer)
    # WP-030 s3 (REQ-SR-046, -051, -058): a task the item's fulfilment plan made; the last
    # required one done fulfils the request; an internal one shows requesters only "step n of m".
    from_plan: Mapped[bool] = mapped_column(Boolean, server_default="false")
    required: Mapped[bool] = mapped_column(Boolean, server_default="true")
    internal: Mapped[bool] = mapped_column(Boolean, server_default="false")
    done_at: Mapped[datetime | None]
    # D-154d: who ticked it done ("Done by <name>"); cleared when it is opened again.
    done_by: Mapped[uuid.UUID | None]
    # 0106 (WP-048b S2, REQ-WF-015): the workflow's task node that opened it (by ID only); when
    # its tasks are done the node continues.
    workflow_instance_id: Mapped[uuid.UUID | None]
    workflow_command: Mapped[str | None] = mapped_column(String(20))
    # WP-046a S1 (0141, REQ-INC-073): the task's details. `extra_cost` is money on a record:
    # shown to those who may edit the record, never to requesters (the coordinator; S3 decides
    # task and worklog cost visibility once for both).
    task_type: Mapped[str | None] = mapped_column(String(40))
    scheduled_start: Mapped[datetime | None]
    scheduled_end: Mapped[datetime | None]
    actual_start: Mapped[datetime | None]
    actual_end: Mapped[datetime | None]
    estimated_minutes: Mapped[int | None] = mapped_column(Integer)
    percent_complete: Mapped[int | None] = mapped_column(SmallInteger)
    extra_cost: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    # A reminder this many minutes before the scheduled start (REQ-INC-073 AC2), sent once.
    remind_before_minutes: Mapped[int | None] = mapped_column(Integer)
    reminded_at: Mapped[datetime | None]
    # WP-047a S5 (0204; REQ-SR-047..050, -056): the plan step it came from (by key), its own
    # fields and their values, an asset hand-over or not, task-only access by this task alone,
    # and a conditional task no longer wanted but kept for a person (worklogs or values).
    plan_key: Mapped[str | None] = mapped_column(String(40))
    # None is SQL NULL, never JSON null (the fields-array check, 0204).
    fields: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB(none_as_null=True))
    field_values: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    kind: Mapped[str] = mapped_column(String(20), server_default="task")
    task_only: Mapped[bool] = mapped_column(Boolean, server_default="false")
    needs_review: Mapped[bool] = mapped_column(Boolean, server_default="false")


class WorkItemTaskTemplate(TenantEntity):
    """An admin's task template for one work item type (REQ-INC-074): one task or a set.

    `tasks` is the ordered list of task specs it adds (title, description, type, priority,
    owner or group, estimate); a disabled template is not offered.
    """

    __tablename__ = "work_item_task_templates"
    __table_args__ = (
        CheckConstraint(
            "jsonb_typeof(tasks) = 'array' AND jsonb_array_length(tasks) BETWEEN 1 AND 20",
            name="tasks_count",
        ),
        Index(
            "ix_work_item_task_templates_tenant_type",
            "tenant_id",
            "type",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    type: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(String(2000))
    tasks: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    disabled_at: Mapped[datetime | None]


class WorkItemTaskDependency(TenantKeyed, Base):
    """A task waits for another task of the same record to finish (REQ-INC-075)."""

    __tablename__ = "work_item_task_dependencies"
    __table_args__ = (
        _work_item_fk("fk_witd_work_item"),
        CheckConstraint("task_id <> depends_on_id", name="not_self"),
        Index("ix_work_item_task_dependencies_tenant_depends_on", "tenant_id", "depends_on_id"),
        Index("ix_work_item_task_dependencies_tenant_item", "tenant_id", "work_item_id"),
    )

    task_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("work_item_tasks.id"), primary_key=True)
    depends_on_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("work_item_tasks.id"), primary_key=True
    )
    work_item_id: Mapped[uuid.UUID]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    created_by: Mapped[uuid.UUID | None]


class WorkItemWorklog(TenantEntity):
    """Time spent on a work item (REQ-INC-067): whose, what kind, when and how long.

    Start, end and minutes always agree (domain/parts.py). WP-046a S3 (0147, REQ-INC-068): billable
    time, and the technician cost from the cost per hour taken when the time was logged (a
    snapshot); a draft is time a running timer saved when its record was resolved or closed.
    """

    __tablename__ = "work_item_worklogs"
    __table_args__ = (
        _work_item_fk("fk_wiw_work_item"),
        ForeignKeyConstraint(
            ["tenant_id", "owner_id"], ["users.tenant_id", "users.id"], name="fk_wiw_owner"
        ),
        CheckConstraint(_codes("worklog_type", WorklogType), name="worklog_type_code"),
        CheckConstraint("ended_at >= started_at", name="end_after_start"),
        CheckConstraint("minutes BETWEEN 1 AND 10080", name="minutes_range"),
        CheckConstraint(
            "description IS NULL OR char_length(description) <= 4000", name="description_length"
        ),
        Index("ix_wiw_tenant_item_start", "tenant_id", "work_item_id", "started_at", "id"),
        Index("ix_wiw_tenant_owner_start", "tenant_id", "owner_id", "started_at"),
        CheckConstraint("cost_rate IS NULL OR cost_rate >= 0", name="cost_rate_not_negative"),
        CheckConstraint("(cost_rate IS NULL) = (technician_cost IS NULL)", name="cost_with_rate"),
    )

    work_item_id: Mapped[uuid.UUID]
    owner_id: Mapped[uuid.UUID]
    worklog_type: Mapped[str] = mapped_column(String(20))
    started_at: Mapped[datetime]
    ended_at: Mapped[datetime]
    minutes: Mapped[int] = mapped_column(Integer)
    description: Mapped[str | None] = mapped_column(Text)
    # WP-058b S3 (0142): the staged record's stage when the time was logged (null otherwise).
    stage: Mapped[str | None] = mapped_column(String(40))
    billable: Mapped[bool] = mapped_column(Boolean, server_default="false")
    cost_rate: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    technician_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    draft: Mapped[bool] = mapped_column(Boolean, server_default="false")


class WorkItemWorklogCost(TenantEntity):
    """A worklog's other cost (WP-046a S3, REQ-INC-068), in the tenant's base currency.

    Paid in another currency: the original amount, its currency and the rate the person entered
    (no automatic exchange rates; D-164).
    """

    __tablename__ = "work_item_worklog_costs"
    __table_args__ = (
        _work_item_fk("fk_wiwc_work_item"),
        ForeignKeyConstraint(["worklog_id"], ["work_item_worklogs.id"]),
        CheckConstraint("amount >= 0", name="amount_not_negative"),
        CheckConstraint(
            "original_currency IS NULL OR original_currency ~ '^[A-Z]{3}$'",
            name="currency_format",
        ),
        CheckConstraint(
            "(original_amount IS NULL) = (original_currency IS NULL)"
            " AND (original_amount IS NULL) = (exchange_rate IS NULL)",
            name="original_together",
        ),
        CheckConstraint("exchange_rate IS NULL OR exchange_rate > 0", name="rate_positive"),
        Index(
            "ix_wiwc_tenant_worklog",
            "tenant_id",
            "worklog_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_wiwc_tenant_item",
            "tenant_id",
            "work_item_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    worklog_id: Mapped[uuid.UUID]
    work_item_id: Mapped[uuid.UUID]
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    original_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    original_currency: Mapped[str | None] = mapped_column(String(3))
    exchange_rate: Mapped[Decimal | None] = mapped_column(Numeric(18, 8))
    note: Mapped[str | None] = mapped_column(String(500))


class WorkItemTimer(TenantEntity):
    """A person's running timer on a record (WP-046a S3, REQ-INC-069): one per person per record."""

    __tablename__ = "work_item_timers"
    __table_args__ = (
        _work_item_fk("fk_wit_work_item"),
        ForeignKeyConstraint(
            ["tenant_id", "user_id"], ["users.tenant_id", "users.id"], name="fk_wit_user"
        ),
        Index(
            "ux_wit_tenant_item_user",
            "tenant_id",
            "work_item_id",
            "user_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_wit_tenant_user",
            "tenant_id",
            "user_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    work_item_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID]
    started_at: Mapped[datetime]
    comment: Mapped[str | None] = mapped_column(String(500))
    auto_started: Mapped[bool] = mapped_column(Boolean, server_default="false")


class WorkItemLink(TenantEntity):
    """Two work items linked (REQ-INC-084), shown and recorded on both.

    One row per pair and kind: `source_id` follows `target_id` for `follows`; for `related` the
    pair is stored in ID order, so A-B and B-A are the same link.
    """

    __tablename__ = "work_item_links"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "source_id"],
            ["work_items.tenant_id", "work_items.id"],
            name="fk_wil_source",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "target_id"],
            ["work_items.tenant_id", "work_items.id"],
            name="fk_wil_target",
        ),
        CheckConstraint(_codes("kind", LinkKind), name="kind_code"),
        CheckConstraint("source_id <> target_id", name="not_itself"),
        CheckConstraint("kind <> 'related' OR source_id < target_id", name="related_in_order"),
        CheckConstraint("comment IS NULL OR char_length(comment) <= 500", name="comment_length"),
        Index(
            "uq_wil_tenant_pair_kind",
            "tenant_id",
            "source_id",
            "target_id",
            "kind",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        # WP-044a: an incident is caused by at most one problem (Q2).
        Index(
            "uq_wil_tenant_one_cause",
            "tenant_id",
            "source_id",
            unique=True,
            postgresql_where=text("kind = 'caused_by' AND deleted_at IS NULL"),
        ),
        Index(
            "ix_wil_tenant_target",
            "tenant_id",
            "target_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        # WP-046b S2 (0172): an incident has at most one parent (REQ-INC-086).
        Index(
            "uq_wil_tenant_one_parent",
            "tenant_id",
            "source_id",
            unique=True,
            postgresql_where=text("kind = 'child_of' AND deleted_at IS NULL"),
        ),
    )

    source_id: Mapped[uuid.UUID]
    target_id: Mapped[uuid.UUID]
    kind: Mapped[str] = mapped_column(String(20))
    comment: Mapped[str | None] = mapped_column(String(500))


class WorkItemAlias(TenantEntity):
    """An old display ID that now resolves to another record (WP-046b S2, REQ-INC-089; 0172).

    A converted incident's or request's number keeps working: links and e-mails that name it
    reach the record it became, but only for a reader who may read that record (else 404,
    never a hint it exists: lane B, coordinator).
    """

    __tablename__ = "work_item_aliases"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "work_item_id"],
            ["work_items.tenant_id", "work_items.id"],
            name="fk_work_item_aliases_work_item",
        ),
        Index(
            "uq_work_item_aliases_display",
            "tenant_id",
            "display_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_work_item_aliases_record", "tenant_id", "work_item_id"),
    )

    display_id: Mapped[str] = mapped_column(String(40))
    work_item_id: Mapped[uuid.UUID]


def _subject_default(context: Any) -> uuid.UUID | None:  # noqa: ANN401 - SQLAlchemy's context
    """A new work item's approval is about the work item (ADR-060): its ID, unless given."""
    found: uuid.UUID | None = context.get_current_parameters().get("work_item_id")
    return found


class WorkItemApproval(TenantEntity):
    """One approver's entry on a record's approval stage (WP-030 s2, REQ-SR-021..028, -063).

    `approver_id` NULL: the tenant's approval administrators hold it (REQ-SR-023); `route_reason`
    says why it went to the backup or to them. One stage at MVP (`stage` 1); the first decision
    decides it and closes the others as not needed.
    """

    __tablename__ = "work_item_approvals"
    __table_args__ = (
        CheckConstraint("rule IS NULL OR rule IN ('any', 'all', 'majority')", name="rule_code"),
        Index(
            "ix_work_item_approvals_tenant_record_stage",
            "tenant_id",
            "work_item_id",
            "record_stage",
            "stage",
            postgresql_where=text("record_stage IS NOT NULL"),
        ),
        _work_item_fk("fk_wia_work_item"),
        ForeignKeyConstraint(
            ["tenant_id", "approver_id"], ["users.tenant_id", "users.id"], name="fk_wia_approver"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "decided_by"], ["users.tenant_id", "users.id"], name="fk_wia_decided_by"
        ),
        CheckConstraint(_codes("state", ApprovalState), name="state_code"),
        CheckConstraint(_codes("origin", ApproverOrigin), name="origin_code"),
        CheckConstraint(
            "route_reason IS NULL OR " + _codes("route_reason", RouteReason), name="reason_code"
        ),
        CheckConstraint(
            "channel IS NULL OR " + _codes("channel", DecisionChannel), name="channel_code"
        ),
        CheckConstraint(
            "(origin = 'administrators') = (approver_id IS NULL)", name="administrators_no_person"
        ),
        CheckConstraint("comment IS NULL OR char_length(comment) <= 4000", name="comment_length"),
        CheckConstraint("stage >= 1", name="stage_positive"),
        CheckConstraint(
            "skip_reason IS NULL OR " + _codes("skip_reason", SkipReason), name="skip_reason_code"
        ),
        # WP-047a S2b (0195, REQ-SR-033): an automatic approval says why, and only it does.
        CheckConstraint(
            "auto_reason IS NULL OR " + _codes("auto_reason", AutoReason), name="auto_reason_code"
        ),
        CheckConstraint(
            "(auto_reason IS NOT NULL) = (channel IS NOT DISTINCT FROM 'automatic')",
            name="auto_reason_set",
        ),
        CheckConstraint("auto_ref IS NULL OR auto_ref >= 1", name="auto_ref_positive"),
        CheckConstraint(
            "board_reason IS NULL OR board_reason IN ('mapped', 'default')",
            name="board_reason_code",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "board_id"],
            ["change_boards.tenant_id", "change_boards.id"],
            name="fk_work_item_approvals_board",
            ondelete="RESTRICT",
        ),
        CheckConstraint(_codes("purpose", ApprovalPurpose), name="purpose_code"),
        CheckConstraint(
            "(purpose = 'workflow') = (workflow_instance_id IS NOT NULL)", name="workflow_instance"
        ),
        CheckConstraint(
            "(workflow_instance_id IS NULL) = (workflow_command IS NULL)", name="workflow_command"
        ),
        Index(
            "ix_wia_tenant_workflow_instance",
            "tenant_id",
            "workflow_instance_id",
            postgresql_where=text("workflow_instance_id IS NOT NULL"),
        ),
        Index("ix_wia_tenant_item", "tenant_id", "work_item_id", "stage", "id"),
        # WP-047a S3a (0196): rows escalated from a primary, and clarifications, point here.
        UniqueConstraint("tenant_id", "id", name="uq_work_item_approvals_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "escalated_from_id"],
            ["work_item_approvals.tenant_id", "work_item_approvals.id"],
            name="fk_wia_escalated_from",
            ondelete="RESTRICT",
        ),
        CheckConstraint("paused_seconds >= 0", name="paused_seconds_positive"),
        # WP-047a S3b (0197): the delegated approver's principal, and the approval round.
        ForeignKeyConstraint(
            ["tenant_id", "on_behalf_of_id"],
            ["users.tenant_id", "users.id"],
            name="fk_wia_on_behalf_of",
        ),
        CheckConstraint("round >= 1", name="round_positive"),
        Index("ix_wia_tenant_item_round", "tenant_id", "work_item_id", "round"),
        # D-192 (0212): a decision kept into a new round after a material change that did not
        # affect its stage; it points at the original row, within the tenant (condition 1).
        ForeignKeyConstraint(
            ["tenant_id", "kept_from_id"],
            ["work_item_approvals.tenant_id", "work_item_approvals.id"],
            name="fk_wia_kept_from",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "escalated_from_id IS NULL OR origin IN ('escalated', 'administrators')",
            name="escalated_origin",
        ),
        Index(
            "ix_wia_tenant_approver_pending",
            "tenant_id",
            "approver_id",
            postgresql_where=text("deleted_at IS NULL AND state = 'pending'"),
        ),
        # 0243: what opened the row; a role row names its role, an owner row its asset or CI.
        CheckConstraint(
            "source_kind IS NULL OR " + _codes("source_kind", ApprovalSource),
            name="source_kind_code",
        ),
        CheckConstraint(
            "(source_kind IS NOT DISTINCT FROM 'role') = (source_role IS NOT NULL)",
            name="source_role_kind",
        ),
        CheckConstraint(
            "(source_kind IS NOT DISTINCT FROM 'owner') = (source_ref IS NOT NULL)",
            name="source_ref_kind",
        ),
        Index("ix_wia_tenant_approver_state", "tenant_id", "approver_id", "state"),
        # ADR-060 (0259): approvals for other records. A work item's row points at it; another
        # kind's (a purchase order, an asset disposal) by subject ID only (rule e).
        CheckConstraint(
            "(subject_kind = 'work_item') = (work_item_id IS NOT NULL)", name="subject_work_item"
        ),
        CheckConstraint("subject_kind ~ '^[a-z][a-z_]{1,39}$'", name="subject_kind_format"),
        CheckConstraint(
            "subject_kind = 'work_item' OR subject_id IS NOT NULL", name="subject_id_set"
        ),
        CheckConstraint(
            "subject_title IS NULL OR char_length(subject_title) <= 300",
            name="subject_title_length",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "requester_id"], ["users.tenant_id", "users.id"], name="fk_wia_requester"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "for_id"], ["users.tenant_id", "users.id"], name="fk_wia_for"
        ),
        Index("ix_wia_tenant_subject", "tenant_id", "subject_kind", "subject_id"),
    )

    # NULL only on another kind's row (ADR-060): every work-item path filters by it.
    work_item_id: Mapped[uuid.UUID | None]
    # ADR-060 (0259): what the approval is about. A work item's subject is the work item itself
    # (its ID, set from work_item_id when not given); another kind's carries its own side and
    # what the inbox shows, as at request time, and the stages still to open.
    subject_kind: Mapped[str] = mapped_column(String(40), server_default="work_item")
    subject_id: Mapped[uuid.UUID | None] = mapped_column(default=_subject_default)
    requester_id: Mapped[uuid.UUID | None]
    for_id: Mapped[uuid.UUID | None]
    subject_title: Mapped[str | None] = mapped_column(String(300))
    subject_display_id: Mapped[str | None] = mapped_column(String(40))
    subject_plan: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    # A staged record's approvals (0098): the record stage they belong to, and how the level
    # (`stage`) is decided. NULL for service requests: today's behaviour.
    record_stage: Mapped[str | None] = mapped_column(String(40))
    rule: Mapped[str | None] = mapped_column(String(10))
    stage: Mapped[int] = mapped_column(Integer, server_default="1")
    approver_id: Mapped[uuid.UUID | None]
    origin: Mapped[str] = mapped_column(String(20))
    route_reason: Mapped[str | None] = mapped_column(String(30))
    # WP-047a S2a (0194): a request stage's parallel group, and why a stage was skipped.
    branch: Mapped[str | None] = mapped_column(String(40))
    skip_reason: Mapped[str | None] = mapped_column(String(40))
    # WP-047a S2b (0195): why it was approved automatically, and the stage or rule it names.
    auto_reason: Mapped[str | None] = mapped_column(String(40))
    auto_ref: Mapped[int | None] = mapped_column(Integer)
    # WP-045b S3 (0117): the change advisory board this row came from, and why that board.
    board_id: Mapped[uuid.UUID | None]
    board_reason: Mapped[str | None] = mapped_column(String(10))
    # WP-045b S4 (0118): an optional board member's vote, shown but never counted (Haider).
    advisory: Mapped[bool] = mapped_column(Boolean, server_default="false")
    state: Mapped[str] = mapped_column(String(20), server_default="pending")
    decided_at: Mapped[datetime | None]
    decided_by: Mapped[uuid.UUID | None]
    channel: Mapped[str | None] = mapped_column(String(20))
    # WP-047a S4 (0203; REQ-SR-044): when a workflow or trigger level with a timeout expires.
    expires_at: Mapped[datetime | None]
    # WP-047a S4 (0203; REQ-SR-044): the automation trigger that asked (an ad hoc ask), so the
    # same rule never asks again while its ask is pending. No key: the rule is automation's.
    trigger_id: Mapped[uuid.UUID | None]
    comment: Mapped[str | None] = mapped_column(Text)
    comment_private: Mapped[bool] = mapped_column(Boolean, server_default="false")
    self_approval: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # The stage's switches, kept from the item at submission (an item edit never moves them).
    comments_required: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # What it decides (WP-044b s4): the record's approval, or accepting a known error unfixed.
    purpose: Mapped[str] = mapped_column(String(30), server_default="record")
    # The workflow instance whose approval node opened it (0106; purpose "workflow"). By ID only:
    # automation's table is never a foreign key here (rule e).
    workflow_instance_id: Mapped[uuid.UUID | None]
    # The approval node's command (its decision continues that node, 0106).
    workflow_command: Mapped[str | None] = mapped_column(String(20))
    # WP-047a S3a (REQ-SR-034, -036 AC2): the primary row this one was escalated from (the
    # primary stays open; the two count as one vote), and the time spent waiting on a
    # clarification (REQ-SR-037), which pushes the reminder plan back.
    escalated_from_id: Mapped[uuid.UUID | None]
    # D-192 (0212): kept from this row of an earlier round (a system action, never a new decision).
    kept_from_id: Mapped[uuid.UUID | None]
    paused_seconds: Mapped[int] = mapped_column(Integer, server_default="0")
    # WP-047a S3b (REQ-SR-035): the approver it was routed away from by a delegation (they may
    # still decide it); (REQ-SR-041) the round it belongs to: a restart opens the next one and
    # only the latest counts, earlier decisions staying in history.
    on_behalf_of_id: Mapped[uuid.UUID | None]
    round: Mapped[int] = mapped_column(Integer, server_default="1")
    # 0243: what opened it (NULL before 0243: never closed by a role change), the role's code
    # (codes never change or come back) and the asset or CI by ID only (rule e).
    source_kind: Mapped[str | None] = mapped_column(String(10))
    source_role: Mapped[str | None] = mapped_column(String(40))
    source_ref: Mapped[uuid.UUID | None]


class ApprovalDelegation(TenantEntity):
    """An approver's delegate for a date range (WP-047a S3b, 0197; REQ-SR-035).

    While it is active, new request approvals for the delegator go to the delegate; the delegator
    can still act. Ended early by `ended_at`; never deleted by the application (history).
    """

    __tablename__ = "approval_delegations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "delegator_id"],
            ["users.tenant_id", "users.id"],
            name="fk_approval_delegations_delegator",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "delegate_id"],
            ["users.tenant_id", "users.id"],
            name="fk_approval_delegations_delegate",
        ),
        CheckConstraint("delegator_id <> delegate_id", name="not_oneself"),
        CheckConstraint("ends_at > starts_at", name="ends_after_start"),
        CheckConstraint("ends_at - starts_at <= interval '90 days'", name="length_capped"),
        CheckConstraint("reason IS NULL OR char_length(reason) <= 500", name="reason_length"),
        Index("ix_approval_delegations_tenant_delegator", "tenant_id", "delegator_id", "starts_at"),
        Index("ix_approval_delegations_tenant_delegate", "tenant_id", "delegate_id"),
    )

    delegator_id: Mapped[uuid.UUID]
    delegate_id: Mapped[uuid.UUID]
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime]
    ended_at: Mapped[datetime | None]
    reason: Mapped[str | None] = mapped_column(Text)


class ApprovalClarification(TenantEntity):
    """A question an approver asked instead of deciding (WP-047a S3a, 0196; REQ-SR-037).

    At most one open per approval row. The question and the answer are conversation entries on
    the request (the question public for the requester, an internal note for the technician), so
    who may read them is the conversation's rule; this row only ties them to the approval.
    """

    __tablename__ = "approval_clarifications"
    __table_args__ = (
        _work_item_fk("fk_approval_clarifications_work_item"),
        ForeignKeyConstraint(
            ["tenant_id", "approval_id"],
            ["work_item_approvals.tenant_id", "work_item_approvals.id"],
            name="fk_approval_clarifications_approval",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "asked_by"],
            ["users.tenant_id", "users.id"],
            name="fk_approval_clarifications_asked_by",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "addressee_id"],
            ["users.tenant_id", "users.id"],
            name="fk_approval_clarifications_addressee",
        ),
        CheckConstraint(_codes("addressee", Addressee), name="addressee_code"),
        CheckConstraint(
            "ended_how IS NULL OR " + _codes("ended_how", ClarificationEnd), name="ended_code"
        ),
        CheckConstraint("(ended_at IS NULL) = (ended_how IS NULL)", name="ended_together"),
        CheckConstraint(
            "(ended_how = 'answered') = (answer_entry_id IS NOT NULL)", name="answered_entry"
        ),
        Index(
            "uq_approval_clarifications_open",
            "tenant_id",
            "approval_id",
            unique=True,
            postgresql_where=text("ended_at IS NULL AND deleted_at IS NULL"),
        ),
        Index("ix_approval_clarifications_tenant_item", "tenant_id", "work_item_id"),
    )

    work_item_id: Mapped[uuid.UUID]
    approval_id: Mapped[uuid.UUID]
    asked_by: Mapped[uuid.UUID]
    addressee: Mapped[str] = mapped_column(String(20))
    addressee_id: Mapped[uuid.UUID]
    # The conversation entries (by ID: the question, and the reply that answered it).
    question_entry_id: Mapped[uuid.UUID]
    answer_entry_id: Mapped[uuid.UUID | None]
    asked_at: Mapped[datetime]
    ended_at: Mapped[datetime | None]
    ended_how: Mapped[str | None] = mapped_column(String(20))


class WorkItemApprovalSettings(Timestamps, Actors, Versioned, Base):
    """The tenant's approval settings (0106; one row, RLS): the chair of D-146.

    The chair, when set, breaks an exact majority split in any level that uses the shared level
    outcome (workflow approvals now; lane A's CAB and problem approvals when they pass it).
    """

    __tablename__ = "work_item_approval_settings"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "chair_user_id"],
            ["users.tenant_id", "users.id"],
            name="fk_work_item_approval_settings_chair",
            ondelete="RESTRICT",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), primary_key=True
    )
    chair_user_id: Mapped[uuid.UUID | None]


# The portal's own search sources, in their default order (WP-032 D2, D-143).
PORTAL_SEARCH_SOURCES = ("items", "articles", "announcements", "requests")


class WorkItemPortalSettings(Timestamps, Actors, Versioned, Base):
    """The tenant's portal settings that have no other home (WP-032 D8, D-143; one row, RLS).

    Settings that already live elsewhere stay there (type settings, the catalog's, knowledge's);
    the portal settings page reads and saves each through its own endpoint.
    """

    __tablename__ = "work_item_portal_settings"
    __table_args__ = (
        CheckConstraint(
            "search_sources <@ ARRAY['items', 'articles', 'announcements', 'requests']::varchar[]",
            name="search_sources_known",
        ),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), primary_key=True
    )
    # Which sources the one search box looks through, in this order (REQ-PRT-003 AC1).
    search_sources: Mapped[list[str]] = mapped_column(
        ARRAY(String(20)),
        server_default="{items,articles,announcements,requests}",
    )
    # Requesters may edit their own profile in the portal (REQ-PRT-031 "profile editing").
    profile_editing: Mapped[bool] = mapped_column(Boolean, server_default="true")
    # Requesters get reminders about what waits for them (REQ-PRT-031 "requester reminders").
    requester_reminders: Mapped[bool] = mapped_column(Boolean, server_default="true")


# --- stages (WP-058a, ADR-041) ------------------------------------------------------------------


class WorkItemStage(TenantKeyed, Base):
    """One stage of a staged type, in order (REQ-REL-014, REQ-WI-026)."""

    __tablename__ = "work_item_stages"
    __table_args__ = (
        CheckConstraint(TYPE_CHECK, name="type_code"),
        CheckConstraint("code ~ '^[a-z][a-z0-9_]{1,39}$'", name="code_format"),
        CheckConstraint("access IS NULL OR jsonb_typeof(access) = 'object'", name="access_object"),
        CheckConstraint(
            "approvals IS NULL OR jsonb_typeof(approvals) = 'object'", name="approvals_object"
        ),
    )

    type: Mapped[str] = mapped_column(String(20), primary_key=True)
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    sort_order: Mapped[int] = mapped_column(Integer)
    labels: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    system: Mapped[bool] = mapped_column(Boolean, server_default="false")
    disabled_at: Mapped[datetime | None]
    # Who may edit the stage and move a record out of it (0094; REQ-REL-019): for `edit` and
    # `move_out`, {"group_ids": [...], "permissions": [...], "roles": [...]}; NULL: anyone who
    # may edit the record.
    access: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    # The stage's approvals (0098; REQ-REL-031): {"raised_by": status, "approved": status,
    # "rejected": status, "self_approval": bool, "levels": [{"rule": "any", "approvers":
    # [{"user_id"} | {"group_id"} | {"role"}]}]}; NULL: the stage needs none.
    approvals: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))


class WorkItemStagePath(TenantKeyed, Base):
    """A path: the stages a record takes (per sub-type or template), with its version."""

    __tablename__ = "work_item_stage_paths"
    __table_args__ = (
        CheckConstraint(TYPE_CHECK, name="type_code"),
        CheckConstraint("code ~ '^[a-z][a-z0-9_]{1,39}$'", name="code_format"),
    )

    type: Mapped[str] = mapped_column(String(20), primary_key=True)
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    lifecycle_version: Mapped[int | None] = mapped_column(Integer)
    labels: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    system: Mapped[bool] = mapped_column(Boolean, server_default="false")
    disabled_at: Mapped[datetime | None]


class WorkItemPathStage(TenantKeyed, Base):
    """A stage on a path, in order, optionally optional (REQ-CHG-027)."""

    __tablename__ = "work_item_path_stages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "type", "path"],
            [
                "work_item_stage_paths.tenant_id",
                "work_item_stage_paths.type",
                "work_item_stage_paths.code",
            ],
            name="fk_work_item_path_stages_path",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "type", "stage"],
            ["work_item_stages.tenant_id", "work_item_stages.type", "work_item_stages.code"],
            name="fk_work_item_path_stages_stage",
        ),
    )

    type: Mapped[str] = mapped_column(String(20), primary_key=True)
    path: Mapped[str] = mapped_column(String(40), primary_key=True)
    stage: Mapped[str] = mapped_column(String(40), primary_key=True)
    sort_order: Mapped[int] = mapped_column(Integer)
    optional: Mapped[bool] = mapped_column(Boolean, server_default="false")


class WorkItemStatusTransition(UuidPrimaryKey, TenantScoped, Base):
    """A listed move from status to status (ADR-041 §4); `path` NULL: on every path."""

    __tablename__ = "work_item_status_transitions"
    __table_args__ = (
        CheckConstraint(TYPE_CHECK, name="type_code"),
        CheckConstraint(_codes("reason_mode", ReasonMode), name="reason_mode_code"),
        ForeignKeyConstraint(
            ["tenant_id", "type", "from_status"],
            ["work_item_statuses.tenant_id", "work_item_statuses.type", "work_item_statuses.code"],
            name="fk_work_item_status_transitions_from",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "type", "to_status"],
            ["work_item_statuses.tenant_id", "work_item_statuses.type", "work_item_statuses.code"],
            name="fk_work_item_status_transitions_to",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "type", "path"],
            [
                "work_item_stage_paths.tenant_id",
                "work_item_stage_paths.type",
                "work_item_stage_paths.code",
            ],
            name="fk_work_item_status_transitions_path",
        ),
        Index(
            "uq_work_item_status_transitions_move",
            "tenant_id",
            "type",
            text("coalesce(path, '')"),
            text("coalesce(lifecycle_version, 0)"),
            "from_status",
            "to_status",
            unique=True,
        ),
    )

    type: Mapped[str] = mapped_column(String(20))
    path: Mapped[str | None] = mapped_column(String(40))
    lifecycle_version: Mapped[int | None] = mapped_column(Integer)
    from_status: Mapped[str] = mapped_column(String(40))
    to_status: Mapped[str] = mapped_column(String(40))
    reason_mode: Mapped[str] = mapped_column(String(10), server_default="none")
    reason_list: Mapped[str | None] = mapped_column(String(20))
    permission: Mapped[str | None] = mapped_column(String(40))
    required_fields: Mapped[list[str] | None] = mapped_column(JSONB(none_as_null=True))


class WorkItemStageEntry(UuidPrimaryKey, TenantScoped, Timestamps, Actors, Base):
    """A record entering a stage (ADR-041 §6): never rewritten except for when it left."""

    __tablename__ = "work_item_stage_entries"
    __table_args__ = (
        Index("ix_work_item_stage_entries_tenant_item", "tenant_id", "work_item_id", "entered_at"),
    )

    work_item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("work_items.id", ondelete="CASCADE"))
    stage: Mapped[str] = mapped_column(String(40))
    path: Mapped[str] = mapped_column(String(40))
    entered_at: Mapped[datetime]
    left_at: Mapped[datetime | None]
    reason_code: Mapped[str | None] = mapped_column(String(40))
    reason_text: Mapped[str | None] = mapped_column(String(500))


class WorkItemReleaseDetails(TenantKeyed, Timestamps, Actors, Base):
    """A release's own fields, one row per release (WP-058a; REQ-REL-002..005; 0092).

    No version of its own: every edit goes through the release's work item, whose `version` it
    bumps, so one If-Match covers the whole record.
    """

    __tablename__ = "work_item_release_details"
    __table_args__ = (
        CheckConstraint("risk IS NULL OR risk IN ('low', 'medium', 'high')", name="risk_code"),
        CheckConstraint(
            "scheduled_end IS NULL OR scheduled_start IS NULL OR scheduled_end >= scheduled_start",
            name="scheduled_order",
        ),
        CheckConstraint(
            "actual_end IS NULL OR actual_start IS NULL OR actual_end >= actual_start",
            name="actual_order",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "release_manager_id"],
            ["users.tenant_id", "users.id"],
            name="fk_work_item_release_details_release_manager_id",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "release_engineer_id"],
            ["users.tenant_id", "users.id"],
            name="fk_work_item_release_details_release_engineer_id",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_work_item_release_details_tenant_version",
            "tenant_id",
            "release_version",
            postgresql_where=text("release_version IS NOT NULL"),
        ),
    )

    work_item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("work_items.id", ondelete="CASCADE"), primary_key=True
    )
    release_type: Mapped[str | None] = mapped_column(String(40))
    risk: Mapped[str | None] = mapped_column(String(10))
    release_version: Mapped[str | None] = mapped_column(String(60))
    build_ref: Mapped[str | None] = mapped_column(String(200))
    release_reason: Mapped[str | None] = mapped_column(String(40))
    release_notes: Mapped[str | None] = mapped_column(Text)
    scheduled_start: Mapped[datetime | None]
    scheduled_end: Mapped[datetime | None]
    actual_start: Mapped[datetime | None]
    actual_end: Mapped[datetime | None]
    release_manager_id: Mapped[uuid.UUID | None]
    release_engineer_id: Mapped[uuid.UUID | None]
    # WP-058b S2 (0139; REQ-REL-040): blocking freezes passed for this release, as a change's
    # (0132): who, when, why, and which freezes by ID; any other freeze still refuses. The reason
    # is personal data, as the change's.
    freeze_override_reason: Mapped[str | None] = mapped_column(String(500))
    freeze_override_by: Mapped[uuid.UUID | None]
    freeze_override_at: Mapped[datetime | None]
    freeze_override_window_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), server_default="{}"
    )


class WorkItemChangeDetails(TenantKeyed, Timestamps, Actors, Base):
    """A change's own fields, one row per change (WP-045a; REQ-CHG-005, -011; 0101).

    As a release's details: no version of its own, every edit bumps the change's work item.
    """

    __tablename__ = "work_item_change_details"
    __table_args__ = (
        Index(
            "ix_work_item_change_details_tenant_type",
            "tenant_id",
            "change_type",
            postgresql_where=text("change_type IS NOT NULL"),
        ),
    )

    work_item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("work_items.id", ondelete="CASCADE"), primary_key=True
    )
    change_type: Mapped[str | None] = mapped_column(String(40))
    change_reason: Mapped[str | None] = mapped_column(String(40))
    retrospective: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # WP-045b S1 (0116): the calculated risk and the questionnaire it came from, and a
    # person's override with its reason (both levels kept, REQ-CHG-057, -060).
    risk: Mapped[str | None] = mapped_column(String(20))
    risk_score: Mapped[int | None]
    risk_answers: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    risk_version: Mapped[int | None]
    risk_chosen: Mapped[str | None] = mapped_column(String(20))
    # WP-045b S4 (0118): where a change sent back for approval was, for the emergency
    # override to return it there, and the review that override makes mandatory (D-144).
    resume_stage: Mapped[str | None] = mapped_column(String(40))
    resume_status: Mapped[str | None] = mapped_column(String(40))
    pir_required: Mapped[bool] = mapped_column(Boolean, server_default="false")
    risk_reason: Mapped[str | None] = mapped_column(String(500))
    # WP-045c (0132): a blocking freeze passed for this change, with who, when and why. The
    # reason is personal data, as risk_reason (WP-064 S2).
    freeze_override_reason: Mapped[str | None] = mapped_column(String(500))
    freeze_override_by: Mapped[uuid.UUID | None]
    freeze_override_at: Mapped[datetime | None]
    # The freezes it passes, by ID: any other blocking freeze still refuses (lane B's review).
    freeze_override_window_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), server_default="{}"
    )
    # WP-045d (0133): the review's date (REQ-CHG-091) and when each reminder went, once.
    review_due_at: Mapped[datetime | None]
    review_reminded_at: Mapped[datetime | None]
    schedule_reminded_at: Mapped[datetime | None]
    # D-156 (0137): the emergency CAB let this emergency change go ahead in a blocking freeze.
    freeze_cab_passed_at: Mapped[datetime | None]
    freeze_cab_passed_by: Mapped[uuid.UUID | None]
    # Exactly the freezes the CAB passed: any other still holds the change (lane B's review).
    freeze_cab_window_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), server_default="{}"
    )


# --- roles, plan sections, stage schedules, downtimes (WP-058a s4; ADR-041; 0095) ----------------


class WorkItemRoleDef(TenantKeyed, Base):
    """A named role of a type (REQ-REL-023, REQ-CHG-035): seeded (`system`) or made by admins."""

    __tablename__ = "work_item_role_defs"
    __table_args__ = (
        CheckConstraint(TYPE_CHECK, name="type_code"),
        CheckConstraint("code ~ '^[a-z][a-z0-9_]{1,39}$'", name="code_format"),
        CheckConstraint(
            "eligibility IS NULL OR jsonb_typeof(eligibility) = 'object'", name="eligibility_object"
        ),
        # WP-058b S5a (0149): at most one role per type is what Take makes you.
        Index(
            "uq_work_item_role_defs_take",
            "tenant_id",
            "type",
            unique=True,
            postgresql_where=text("taken_by_take"),
        ),
    )

    type: Mapped[str] = mapped_column(String(20), primary_key=True)
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    sort_order: Mapped[int] = mapped_column(Integer)
    labels: Mapped[dict[str, str] | None] = mapped_column(JSONB(none_as_null=True))
    description: Mapped[dict[str, str] | None] = mapped_column(JSONB(none_as_null=True))
    single: Mapped[bool] = mapped_column(Boolean, server_default="true")
    # Who may hold it (REQ-REL-024): {"permissions": [...], "group_ids": [...], "user_ids": [...]}.
    eligibility: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    system: Mapped[bool] = mapped_column(Boolean, server_default="false")
    disabled_at: Mapped[datetime | None]
    # What Take makes you (REQ-REL-057 AC2): none marked means the type's default (a release's
    # engineer); a tenant may mark its manager instead (Appendix A).
    taken_by_take: Mapped[bool] = mapped_column(Boolean, server_default="false")


class WorkItemRoleHolder(UuidPrimaryKey, TenantScoped, Timestamps, Actors, Base):
    """A person or a group holding a role on a record (REQ-CHG-034: exactly one of the two)."""

    __tablename__ = "work_item_role_holders"
    __table_args__ = (
        CheckConstraint("(user_id IS NULL) <> (group_id IS NULL)", name="one_holder"),
        ForeignKeyConstraint(
            ["tenant_id", "type", "role"],
            [
                "work_item_role_defs.tenant_id",
                "work_item_role_defs.type",
                "work_item_role_defs.code",
            ],
            name="fk_work_item_role_holders_role",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            name="fk_work_item_role_holders_user",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "group_id"],
            ["support_groups.tenant_id", "support_groups.id"],
            name="fk_work_item_role_holders_group",
            ondelete="CASCADE",
        ),
        Index(
            "uq_work_item_role_holders_user",
            "tenant_id",
            "work_item_id",
            "role",
            "user_id",
            unique=True,
            postgresql_where=text("user_id IS NOT NULL"),
        ),
        Index(
            "uq_work_item_role_holders_group",
            "tenant_id",
            "work_item_id",
            "role",
            "group_id",
            unique=True,
            postgresql_where=text("group_id IS NOT NULL"),
        ),
        Index("ix_work_item_role_holders_tenant_user", "tenant_id", "user_id"),
        Index("ix_work_item_role_holders_tenant_group", "tenant_id", "group_id"),
    )

    work_item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("work_items.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(20))
    role: Mapped[str] = mapped_column(String(40))
    user_id: Mapped[uuid.UUID | None]
    group_id: Mapped[uuid.UUID | None]


class WorkItemPlanSection(TenantKeyed, Timestamps, Actors, Base):
    """One rich-text plan section of a record (REQ-REL-025), with its own version."""

    __tablename__ = "work_item_plan_sections"
    __table_args__ = (CheckConstraint("section ~ '^[a-z][a-z0-9_]{1,39}$'", name="section_format"),)

    work_item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("work_items.id", ondelete="CASCADE"), primary_key=True
    )
    section: Mapped[str] = mapped_column(String(40), primary_key=True)
    content: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, server_default="1")


class WorkItemStageSchedule(TenantKeyed, Timestamps, Actors, Base):
    """A record's dates and outcome for one stage (REQ-REL-026, -028)."""

    __tablename__ = "work_item_stage_schedules"
    __table_args__ = (
        CheckConstraint(
            "outcome IS NULL OR outcome IN"
            " ('passed', 'failed', 'partly_done', 'successful', 'successful_with_issues')",
            name="outcome_code",
        ),
        CheckConstraint(
            "scheduled_end IS NULL OR scheduled_start IS NULL OR scheduled_end >= scheduled_start",
            name="scheduled_order",
        ),
        CheckConstraint(
            "actual_end IS NULL OR actual_start IS NULL OR actual_end >= actual_start",
            name="actual_order",
        ),
        Index(
            "ix_work_item_stage_schedules_tenant_end",
            "tenant_id",
            "scheduled_end",
            postgresql_where=text("scheduled_end IS NOT NULL"),
        ),
    )

    work_item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("work_items.id", ondelete="CASCADE"), primary_key=True
    )
    stage: Mapped[str] = mapped_column(String(40), primary_key=True)
    scheduled_start: Mapped[datetime | None]
    scheduled_end: Mapped[datetime | None]
    actual_start: Mapped[datetime | None]
    actual_end: Mapped[datetime | None]
    outcome: Mapped[str | None] = mapped_column(String(30))
    outcome_notes: Mapped[str | None] = mapped_column(Text)
    issues: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, server_default="1")


class WorkItemDowntime(UuidPrimaryKey, TenantScoped, Timestamps, Actors, Base):
    """A planned or actual downtime window (REQ-REL-027, REQ-CHG-063)."""

    __tablename__ = "work_item_downtimes"
    __table_args__ = (
        CheckConstraint("phase IN ('planned', 'actual')", name="phase_code"),
        CheckConstraint("ends_at >= starts_at", name="order"),
        Index("ix_work_item_downtimes_tenant_item", "tenant_id", "work_item_id", "starts_at"),
        Index("ix_work_item_downtimes_service_ids", "service_ids", postgresql_using="gin"),
        Index("ix_work_item_downtimes_ci_ids", "ci_ids", postgresql_using="gin"),
    )

    work_item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("work_items.id", ondelete="CASCADE"))
    phase: Mapped[str] = mapped_column(String(10), server_default="planned")
    kind: Mapped[str | None] = mapped_column(String(40))
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime]
    description: Mapped[str | None] = mapped_column(Text)
    # The services and configuration items affected; no key to them until the CMDB lands.
    service_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), server_default="{}"
    )
    ci_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)), server_default="{}")
    source_work_item_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("work_items.id", ondelete="SET NULL")
    )
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    deleted_at: Mapped[datetime | None]


# --- freeze and maintenance windows (WP-045c; REQ-CHG-075..077; ADR-042; 0132) -------------------


class WorkItemConflictAck(TenantEntity):
    """A conflict on a change or release acknowledged with a reason (WP-058b S2; REQ-REL-041).

    `conflict_key` names one conflict as it is now: its kind, what it is with and both sides'
    versions of their planned times. When either side moves the key changes, so the ack lapses
    and a new conflict never inherits it (the coordinator's S2 terms). The reason is personal
    data, as an override's.
    """

    __tablename__ = "work_item_conflict_acks"
    __table_args__ = (
        Index(
            "uq_work_item_conflict_acks_tenant_item_key",
            "tenant_id",
            "work_item_id",
            "conflict_key",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    work_item_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("work_items.id", ondelete="CASCADE"))
    conflict_key: Mapped[str] = mapped_column(String(300))
    reason: Mapped[str] = mapped_column(String(500))
    acked_by: Mapped[uuid.UUID]
    acked_at: Mapped[datetime]


class ChangeWindow(TenantEntity):
    """A freeze or maintenance window, tenant-wide or for some sites, groups, services or CIs.

    `mode` says what a conflict does (block or warn); a weekly window repeats from its first
    occurrence until `repeat_until` (or always). Services and CIs are IDs until the CMDB lands.
    """

    __tablename__ = "change_windows"
    __table_args__ = (
        CheckConstraint("kind IN ('freeze', 'maintenance')", name="kind_code"),
        CheckConstraint("mode IN ('block', 'warn')", name="mode_code"),
        CheckConstraint("ends_at > starts_at", name="order"),
        # D-156 (0137): weekly or monthly ("first Sunday"); week 5 is the month's last.
        CheckConstraint("repeat IN ('none', 'weekly', 'monthly')", name="repeat_code"),
        CheckConstraint(
            "(repeat = 'monthly') = (repeat_week IS NOT NULL AND repeat_weekday IS NOT NULL)"
            " AND (repeat_week IS NULL OR repeat_week BETWEEN 1 AND 5)"
            " AND (repeat_weekday IS NULL OR repeat_weekday BETWEEN 0 AND 6)",
            name="repeat_monthly_shape",
        ),
        Index(
            "ix_change_windows_tenant_kind_start",
            "tenant_id",
            "kind",
            "starts_at",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    kind: Mapped[str] = mapped_column(String(20))
    mode: Mapped[str] = mapped_column(String(10))
    name: Mapped[str] = mapped_column(String(200))
    labels: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    description: Mapped[str | None] = mapped_column(String(2000))
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime]
    repeat_weekly: Mapped[bool] = mapped_column(
        Boolean, server_default="false"
    )  # until 0137's contract
    repeat: Mapped[str] = mapped_column(String(10), server_default="none")
    repeat_week: Mapped[int | None] = mapped_column(SmallInteger)
    repeat_weekday: Mapped[int | None] = mapped_column(SmallInteger)
    repeat_until: Mapped[datetime | None]
    site_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), server_default="{}"
    )
    group_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), server_default="{}"
    )
    service_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), server_default="{}"
    )
    ci_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)), server_default="{}")


# --- change advisory boards (WP-045b S2; REQ-CHG-040, -041; 0117) --------------------------------


class ChangeBoard(TenantEntity):
    """A change advisory board: members, an optional chair, its quorum rule and its mapping.

    `mapping` says which changes it reviews (types, risk levels, sites, templates; all
    optional); `position` orders the boards; the default board reviews what nothing else maps.
    """

    __tablename__ = "change_boards"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_change_boards_tenant_id_id"),
        CheckConstraint(
            "rule IN ('any', 'all', 'majority', 'majority_with_chair')", name="rule_code"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "chair_id"],
            ["users.tenant_id", "users.id"],
            name="fk_change_boards_chair",
            ondelete="RESTRICT",
        ),
        Index(
            "uq_change_boards_tenant_code",
            "tenant_id",
            "code",
            unique=True,
            postgresql_where=text("code IS NOT NULL AND deleted_at IS NULL"),
        ),
    )

    code: Mapped[str | None] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(200))
    labels: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    description: Mapped[str | None] = mapped_column(String(2000))
    chair_id: Mapped[uuid.UUID | None]
    rule: Mapped[str] = mapped_column(String(30), server_default="majority")
    mapping: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    position: Mapped[int] = mapped_column(Integer, server_default="0")
    is_default: Mapped[bool] = mapped_column(Boolean, server_default="false")


class ChangeBoardMember(UuidPrimaryKey, TenantScoped, Timestamps, Actors, Base):
    """A board's member: a person or a group (exactly one), optionally optional."""

    __tablename__ = "change_board_members"
    __table_args__ = (
        CheckConstraint("(user_id IS NULL) <> (group_id IS NULL)", name="one_member"),
        ForeignKeyConstraint(
            ["tenant_id", "board_id"],
            ["change_boards.tenant_id", "change_boards.id"],
            name="fk_change_board_members_board",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            name="fk_change_board_members_user",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "group_id"],
            ["support_groups.tenant_id", "support_groups.id"],
            name="fk_change_board_members_group",
            ondelete="CASCADE",
        ),
        Index(
            "uq_change_board_members_user_id",
            "tenant_id",
            "board_id",
            "user_id",
            unique=True,
            postgresql_where=text("user_id IS NOT NULL"),
        ),
        Index(
            "uq_change_board_members_group_id",
            "tenant_id",
            "board_id",
            "group_id",
            unique=True,
            postgresql_where=text("group_id IS NOT NULL"),
        ),
    )

    board_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID | None]
    group_id: Mapped[uuid.UUID | None]
    optional: Mapped[bool] = mapped_column(Boolean, server_default="false")


class ChangeApprovalSnapshot(UuidPrimaryKey, TenantScoped, Timestamps, Actors, Base):
    """A change's watched values when one of its stages was approved (WP-045b S4; 0118)."""

    __tablename__ = "change_approval_snapshots"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "work_item_id"],
            ["work_items.tenant_id", "work_items.id"],
            name="fk_change_approval_snapshots_work_item",
            ondelete="CASCADE",
        ),
        Index(
            "ix_change_approval_snapshots_tenant_item_stage",
            "tenant_id",
            "work_item_id",
            "record_stage",
            "created_at",
        ),
    )

    work_item_id: Mapped[uuid.UUID]
    record_stage: Mapped[str] = mapped_column(String(40))
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)


# --- Repeat incident rules (WP-044c D16, REQ-PRB-068; migration 0110) -------------------------

REPEAT_MATCHES = ("category", "category_site")
REPEAT_OUTCOMES = ("problem_created", "dismissed")
# Members kept per hit (the coordinator's cap): the count keeps growing, the list stops here.
REPEAT_MEMBERS_MAX = 100


class ProblemRepeatRule(TenantEntity):
    """An admin's rule: N or more incidents matching the same key within H hours (no AI)."""

    __tablename__ = "problem_repeat_rules"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_problem_repeat_rules_tenant_id_id"),
        CheckConstraint("length(btrim(name)) BETWEEN 1 AND 200", name="name_length"),
        CheckConstraint(
            "match IN (" + ", ".join(f"'{m}'" for m in REPEAT_MATCHES) + ")", name="match_code"
        ),
        CheckConstraint("threshold BETWEEN 2 AND 1000", name="threshold_range"),
        CheckConstraint("window_hours BETWEEN 1 AND 2160", name="window_range"),
        Index(
            "uq_problem_repeat_rules_tenant_name",
            "tenant_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "uq_problem_repeat_rules_tenant_default",
            "tenant_id",
            unique=True,
            postgresql_where=text("is_default AND deleted_at IS NULL"),
        ),
    )

    name: Mapped[str] = mapped_column(String(200))
    match: Mapped[str] = mapped_column(String(20))
    threshold: Mapped[int] = mapped_column(Integer)
    window_hours: Mapped[int] = mapped_column(Integer)
    # Who hears of a match; None: the group the matching incidents are in.
    notify_group_id: Mapped[uuid.UUID | None]
    enabled: Mapped[bool] = mapped_column(Boolean, server_default="true")
    is_default: Mapped[bool] = mapped_column(Boolean, server_default="false")


class ProblemRepeatHit(TenantEntity):
    """One set of matching incidents a rule found; open until a problem is made or it is dismissed.

    At most one open hit per rule and key (a unique partial index): overlapping evaluations
    never open two, and a growing set joins the open one (AC2: fires once per set).
    """

    __tablename__ = "problem_repeat_hits"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id", name="uq_problem_repeat_hits_tenant_id_id"),
        ForeignKeyConstraint(
            ["tenant_id", "rule_id"],
            ["problem_repeat_rules.tenant_id", "problem_repeat_rules.id"],
            name="fk_problem_repeat_hits_rule",
        ),
        CheckConstraint(
            "outcome IS NULL OR outcome IN (" + ", ".join(f"'{o}'" for o in REPEAT_OUTCOMES) + ")",
            name="outcome_code",
        ),
        CheckConstraint("(handled_at IS NULL) = (outcome IS NULL)", name="handled_with_outcome"),
        CheckConstraint("incident_count >= 1", name="incident_count_positive"),
        Index(
            "uq_problem_repeat_hits_open",
            "tenant_id",
            "rule_id",
            "match_key",
            unique=True,
            postgresql_where=text("handled_at IS NULL AND deleted_at IS NULL"),
        ),
        Index("ix_problem_repeat_hits_tenant_handled", "tenant_id", "handled_at"),
    )

    rule_id: Mapped[uuid.UUID]
    match_key: Mapped[str] = mapped_column(String(200))
    category_id: Mapped[uuid.UUID | None]
    site_id: Mapped[uuid.UUID | None]
    group_id: Mapped[uuid.UUID | None]
    incident_count: Mapped[int] = mapped_column(Integer)
    first_at: Mapped[datetime]
    last_at: Mapped[datetime]
    handled_at: Mapped[datetime | None]
    handled_by: Mapped[uuid.UUID | None]
    outcome: Mapped[str | None] = mapped_column(String(20))
    problem_id: Mapped[uuid.UUID | None]


class ProblemRepeatHitIncident(TenantKeyed, Base):
    """An incident in a hit's set (at most REPEAT_MEMBERS_MAX per hit)."""

    __tablename__ = "problem_repeat_hit_incidents"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "hit_id"],
            ["problem_repeat_hits.tenant_id", "problem_repeat_hits.id"],
            name="fk_prhi_hit",
            ondelete="CASCADE",
        ),
        _work_item_fk("fk_prhi_incident"),
    )

    hit_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    work_item_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    added_at: Mapped[datetime] = mapped_column(server_default=func.now())


class WorkItemDraft(UuidPrimaryKey, TenantKeyed, Base):
    """One person's unsent create form, sealed (REQ-INC-019; migration 0160).

    `body` is the form's values as JSON, sealed with the tenant's field key under
    `field.work_items.draft` and bound to this row's ID, so it opens nowhere else. Only its
    owner ever reads it; it goes when the record is saved, the draft discarded, its owner
    deactivated or erased, or after 30 days.
    """

    __tablename__ = "work_item_drafts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "owner_id"], ["users.tenant_id", "users.id"], name="fk_wid_owner"
        ),
        Index(
            "uq_wid_tenant_owner_type_form",
            "tenant_id",
            "owner_id",
            "type",
            "form_key",
            unique=True,
        ),
        Index("ix_wid_tenant_updated", "tenant_id", "updated_at"),
        CheckConstraint("octet_length(body) <= 131072", name="body_size"),
    )

    owner_id: Mapped[uuid.UUID]
    type: Mapped[str] = mapped_column(String(20))
    form_key: Mapped[str] = mapped_column(String(40))
    body: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(BigInteger, server_default="1")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=utc_now)


class WorkItemNotifyLink(UuidPrimaryKey, TenantKeyed, Base):
    """A stop-these-mails link in one mail to an address kept informed (REQ-INC-066; 0159).

    The address is on no account, so the link stands alone: a random token, only its SHA-256
    kept, for one record and one address, until it expires. Using it takes the address off.
    """

    __tablename__ = "work_item_notify_links"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "work_item_id"],
            ["work_items.tenant_id", "work_items.id"],
            name="fk_winl_work_item",
        ),
        Index("uq_winl_tenant_digest", "tenant_id", "token_digest", unique=True),
        Index("ix_winl_tenant_expires", "tenant_id", "expires_at"),
        CheckConstraint("octet_length(token_digest) = 32", name="digest"),
    )

    work_item_id: Mapped[uuid.UUID]
    address: Mapped[str] = mapped_column(String(320))
    token_digest: Mapped[bytes] = mapped_column(LargeBinary)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class WorkItemFieldIndex(TenantKeyed, Base):
    """A keyed digest of one sensitive custom value, for exact-match filters (WP-057 S3b-2; 0171).

    Never the value: the data key the digest was made under and HMAC-SHA256 under an HKDF key of
    it (app.shared.crypto.blind_digest). Derived data the app writes and rebuilds. Equal values
    give equal digests (the ADR-050 addendum's stated limit).
    """

    __tablename__ = "work_item_field_index"
    __table_args__ = (
        CheckConstraint("digest ~ '^[0-9a-f]{64}$'", name="digest_form"),
        ForeignKeyConstraint(
            ["tenant_id", "work_item_id"],
            ["work_items.tenant_id", "work_items.id"],
            name="fk_work_item_field_index_record",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "tenant_id", "work_item_id", "field_key", name="uq_work_item_field_index_place"
        ),
        Index("ix_work_item_field_index_lookup", "tenant_id", "field_key", "digest"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    work_item_id: Mapped[uuid.UUID]
    field_key: Mapped[str] = mapped_column(String(64))
    key_id: Mapped[uuid.UUID]
    digest: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=utc_now)


# --- surveys (survey engine SV1, 0211; ADM-069 to ADM-076, INC-103, PRT-012) --------------------
# Agreed with lane C on 2026-11-25 (plans/survey-engine-api-note-lane-a.md): a definition with a
# draft edited in place and immutable published versions (as ADR-049); invites, responses,
# normalised answers, and free text kept apart (never granted to reports; cleared by erasure).


class SurveyDefinition(TenantEntity):
    """A survey an admin designs (lane C's designer): its draft, its published version, its state.

    `draft` is the editable content (questions, scale, rules, messages, low level) or None when
    there is no open draft; `published_version` the version new invites use. `anonymous`: results
    never show who answered (Haider, 2026-11-30). One enabled definition per record type, checked
    by the service on publish and enable (409 `survey_definition_conflict`).
    """

    __tablename__ = "survey_definitions"
    __table_args__ = (
        # Children point here with the tenant in the key.
        UniqueConstraint("tenant_id", "id", name="uq_survey_definitions_tenant_id_id"),
        Index("ix_survey_definitions_tenant_enabled", "tenant_id", "enabled"),
        CheckConstraint(
            "status IN ('draft', 'published', 'retired')", name="ck_survey_definitions_status_code"
        ),
    )

    names: Mapped[dict[str, str]] = mapped_column(JSONB)
    record_types: Mapped[list[str]] = mapped_column(ARRAY(String(40)))
    status: Mapped[str] = mapped_column(String(20), server_default="draft")
    enabled: Mapped[bool] = mapped_column(Boolean, server_default="false")
    anonymous: Mapped[bool] = mapped_column(Boolean, server_default="false")
    draft: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    published_version: Mapped[int | None] = mapped_column(Integer)
    retired_at: Mapped[datetime | None]


class SurveyVersion(TenantEntity):
    """A published version, never changed again: what its invites were sent with (ADM-070 AC3)."""

    __tablename__ = "survey_versions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "definition_id", "number", name="uq_survey_versions_definition_number"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "definition_id"],
            ["survey_definitions.tenant_id", "survey_definitions.id"],
            name="fk_survey_versions_definition",
        ),
    )

    definition_id: Mapped[uuid.UUID]
    number: Mapped[int] = mapped_column(Integer)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB)
    published_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SurveyCounter(TenantEntity):
    """The "every Nth" counters (ADM-073), locked FOR UPDATE in the closure's transaction.

    One row per definition and, for the per-requester rule, one per requester (lane C's point 3).
    """

    __tablename__ = "survey_counters"
    __table_args__ = (
        Index(
            "uq_survey_counters_definition_requester",
            "tenant_id",
            "definition_id",
            text("coalesce(requester_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            unique=True,
        ),
        ForeignKeyConstraint(
            ["tenant_id", "definition_id"],
            ["survey_definitions.tenant_id", "survey_definitions.id"],
            name="fk_survey_counters_definition",
        ),
    )

    definition_id: Mapped[uuid.UUID]
    requester_id: Mapped[uuid.UUID | None]
    count: Mapped[int] = mapped_column(BigInteger, server_default="0")


class SurveyInvite(TenantEntity):
    """One sending of a survey for a record to its requester (SV2 fills these).

    The requester's ID is kept even for an anonymous survey, never shown: erasure (ADR-052) finds
    a person's responses by it. The mail token is stored only as its hash (D-191).
    """

    __tablename__ = "survey_invites"
    __table_args__ = (
        # Children point here with the tenant in the key.
        UniqueConstraint("tenant_id", "id", name="uq_survey_invites_tenant_id_id"),
        _work_item_fk("fk_survey_invites_work_item"),
        ForeignKeyConstraint(
            ["tenant_id", "definition_id"],
            ["survey_definitions.tenant_id", "survey_definitions.id"],
            name="fk_survey_invites_definition",
        ),
        Index(
            "ix_survey_invites_tenant_requester_open", "tenant_id", "requester_id", "answered_at"
        ),
        Index("ix_survey_invites_tenant_item", "tenant_id", "work_item_id"),
        Index("uq_survey_invites_token", "token_hash", unique=True),
        # SV2 (0216): one real invite per record per closure round.
        Index(
            "uq_survey_invites_tenant_item_round",
            "tenant_id",
            "work_item_id",
            "round",
            unique=True,
            postgresql_where=text("NOT is_test"),
        ),
        CheckConstraint("round >= 0", name="round_not_negative"),
        # REQ-ADM-074 (0216): a test send has no record; nothing else may leave it empty.
        CheckConstraint("is_test OR work_item_id IS NOT NULL", name="record_unless_test"),
    )

    definition_id: Mapped[uuid.UUID]
    version_number: Mapped[int] = mapped_column(Integer)
    work_item_id: Mapped[uuid.UUID | None]  # None only for a test send (REQ-ADM-074)
    requester_id: Mapped[uuid.UUID]
    token_hash: Mapped[str | None] = mapped_column(String(64))
    sent_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime]
    answered_at: Mapped[datetime | None]
    is_test: Mapped[bool] = mapped_column(Boolean, server_default="false")
    # SV2 (0216): the record's closure round (its reopen count when it closed).
    round: Mapped[int] = mapped_column(Integer, server_default="0")
    # SV2 (0216): the record's type when sent, for the report sources' type dimension (lane C,
    # 0218) without the record's ID; None only on rows from before SV2.
    record_type: Mapped[str | None] = mapped_column(String(40))


class WorkItemSurveySettings(Timestamps, Actors, Versioned, Base):
    """The tenant's survey settings (0216; one row, RLS; D-199).

    `anonymous_min_group`: the fewest responses an anonymous survey's report group may show;
    lane C's report sources show a smaller group as "fewer than N". Read as 5 until saved.
    """

    __tablename__ = "work_item_survey_settings"
    __table_args__ = (
        CheckConstraint("anonymous_min_group BETWEEN 3 AND 50", name="anonymous_min_group_range"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), primary_key=True
    )
    anonymous_min_group: Mapped[int] = mapped_column(Integer, server_default="5")


class SurveyResponse(TenantEntity):
    """The answer to an invite: its level (a scale code) and how it came in."""

    __tablename__ = "survey_responses"
    __table_args__ = (
        # Children point here with the tenant in the key.
        UniqueConstraint("tenant_id", "id", name="uq_survey_responses_tenant_id_id"),
        UniqueConstraint("tenant_id", "invite_id", name="uq_survey_responses_invite"),
        ForeignKeyConstraint(
            ["tenant_id", "invite_id"],
            ["survey_invites.tenant_id", "survey_invites.id"],
            name="fk_survey_responses_invite",
        ),
        Index("ix_survey_responses_tenant_definition", "tenant_id", "definition_id", "answered_at"),
    )

    invite_id: Mapped[uuid.UUID]
    definition_id: Mapped[uuid.UUID]
    work_item_id: Mapped[uuid.UUID | None]  # None only for a test send's answer (REQ-ADM-074)
    level: Mapped[str | None] = mapped_column(String(40))
    channel: Mapped[str] = mapped_column(String(20))
    answered_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SurveyAnswer(TenantEntity):
    """One question's coded answer (an option, a level, yes or no), normalised for reports."""

    __tablename__ = "survey_answers"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "response_id", "question_key", "value_code", name="uq_survey_answers_value"
        ),
        ForeignKeyConstraint(
            ["tenant_id", "response_id"],
            ["survey_responses.tenant_id", "survey_responses.id"],
            name="fk_survey_answers_response",
        ),
    )

    response_id: Mapped[uuid.UUID]
    question_key: Mapped[str] = mapped_column(String(40))
    value_code: Mapped[str] = mapped_column(String(40))


class SurveyFreeText(TenantEntity):
    """A text answer, kept apart: never granted to reports, cleared by erasure (lane C's Q3)."""

    __tablename__ = "survey_free_text"
    __table_args__ = (
        UniqueConstraint("tenant_id", "response_id", "question_key", name="uq_survey_free_text"),
        ForeignKeyConstraint(
            ["tenant_id", "response_id"],
            ["survey_responses.tenant_id", "survey_responses.id"],
            name="fk_survey_free_text_response",
        ),
    )

    response_id: Mapped[uuid.UUID]
    question_key: Mapped[str] = mapped_column(String(40))
    body: Mapped[str | None] = mapped_column(Text)  # None once erased
