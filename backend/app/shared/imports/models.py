"""The import core's tables (ADR-061 §2; migration 0269)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db.models import TenantEntity

_ACTIVE = "status IN ('queued', 'reading', 'running')"


class ImportRun(TenantEntity):
    """One import: an upload, or a discovery source's run (ADR-061).

    The uploaded file is a stored file of the files service (owner `import_run`: encrypted,
    scanned before it is read, deleted after `imports_file_retention_days`), never a column.
    `header` holds the file's own column headings (incoming text, B6): cut to the cell cap and
    blanked with the file. `resume_after` is the last row committed, set in that batch's own
    transaction, so a run that dies resumes after it (a replayable reader only).
    """

    __tablename__ = "import_runs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        Index("ix_import_runs_tenant_created", "tenant_id", "created_at", "id"),
        Index("ix_import_runs_actor", "tenant_id", "actor_id", "created_at"),
        Index(
            "ix_import_runs_active",
            "tenant_id",
            "created_at",
            # nosemgrep: sx.sql-format - _ACTIVE is built from the fixed ACTIVE status codes
            postgresql_where=text(f"{_ACTIVE} AND deleted_at IS NULL"),
        ),
        Index(
            "uq_import_runs_one_active_per_source",
            "tenant_id",
            "source_id",
            unique=True,
            # nosemgrep: sx.sql-format - _ACTIVE is built from the fixed ACTIVE status codes
            postgresql_where=text(f"source_id IS NOT NULL AND {_ACTIVE} AND deleted_at IS NULL"),
        ),
    )

    target: Mapped[str] = mapped_column(String(60))
    trigger: Mapped[str] = mapped_column(String(20), server_default="manual")
    source_kind: Mapped[str] = mapped_column(String(30), server_default="upload")
    source_id: Mapped[uuid.UUID | None]
    actor_type: Mapped[str] = mapped_column(String(10), server_default="user")
    actor_id: Mapped[uuid.UUID]
    # Any: opaque to the core, the target's (a scheduled source's scope, B4).
    scope: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    mode: Mapped[str] = mapped_column(String(20))
    match_key: Mapped[str | None] = mapped_column(String(60))
    mapping: Mapped[list[str] | None] = mapped_column(JSONB(none_as_null=True))
    header: Mapped[list[str] | None] = mapped_column(JSONB(none_as_null=True))
    dry_run: Mapped[bool] = mapped_column(Boolean, server_default="true")
    status: Mapped[str] = mapped_column(String(20), server_default="queued")
    total: Mapped[int | None] = mapped_column(Integer)
    processed: Mapped[int] = mapped_column(Integer, server_default="0")
    created_count: Mapped[int] = mapped_column(Integer, server_default="0")
    updated_count: Mapped[int] = mapped_column(Integer, server_default="0")
    unchanged_count: Mapped[int] = mapped_column(Integer, server_default="0")
    skipped_count: Mapped[int] = mapped_column(Integer, server_default="0")
    failed_count: Mapped[int] = mapped_column(Integer, server_default="0")
    needs_review_count: Mapped[int] = mapped_column(Integer, server_default="0")
    awaiting_review_count: Mapped[int] = mapped_column(Integer, server_default="0")
    resume_after: Mapped[int | None] = mapped_column(Integer)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, server_default="false")
    file_id: Mapped[uuid.UUID | None]
    file_name: Mapped[str | None] = mapped_column(String(255))
    file_deleted_at: Mapped[datetime | None]
    failure: Mapped[str | None] = mapped_column(String(50))
    failure_row: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class ImportRow(TenantEntity):
    """A row a person may need to see again: failed, skipped, or in review (ADR-061 §2).

    `problems` hold codes and fields only, never the cell's text. `review` is the target's
    payload for a decision (incoming text: read under B3's rules, blanked by erasure, B6).
    """

    __tablename__ = "import_rows"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["import_runs.tenant_id", "import_runs.id"],
            name="fk_import_rows_run",
            ondelete="CASCADE",
        ),
        Index("ix_import_rows_run", "tenant_id", "run_id", "row_number"),
        Index("ix_import_rows_record", "tenant_id", "record_id"),
        Index(
            "ix_import_rows_open",
            "tenant_id",
            "created_at",
            postgresql_where=text("state = 'open'"),
        ),
    )

    run_id: Mapped[uuid.UUID]
    row_number: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(20))
    state: Mapped[str | None] = mapped_column(String(20))
    record_id: Mapped[uuid.UUID | None]
    # Any: [{"field": "serial", "code": "unknown_value", "params": {}}] (codes only).
    problems: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    review: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    sources: Mapped[dict[str, str]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    decision: Mapped[str | None] = mapped_column(String(20))
    merged_into: Mapped[uuid.UUID | None]
    decided_by: Mapped[uuid.UUID | None]
    decided_at: Mapped[datetime | None]


__all__ = ["ImportRow", "ImportRun"]
