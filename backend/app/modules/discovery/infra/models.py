"""Discovery's tables (WP-065 I1; migration 0283)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, Index, Integer, String, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db.models import TenantEntity


class ImportSource(TenantEntity):
    """Where an import's rows come from, where they go, and as whom its runs act (ADR-059).

    Its runs are the shared core's `import_runs` with this row's id as `source_id` (ADR-061).
    The credential is never here: `credential_ref` points into the integrations secret store.
    """

    __tablename__ = "import_sources"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        Index(
            "uq_import_sources_name",
            "tenant_id",
            func.lower(text("name")),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_import_sources_due",
            "tenant_id",
            "next_run_at",
            postgresql_where=text("enabled AND deleted_at IS NULL AND next_run_at IS NOT NULL"),
        ),
    )

    name: Mapped[str] = mapped_column(String(100))
    connector: Mapped[str] = mapped_column(String(30))
    target: Mapped[str] = mapped_column(String(60))
    mode: Mapped[str] = mapped_column(String(20), server_default="add_update")
    match_key: Mapped[str | None] = mapped_column(String(60))
    mapping: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    # Any: opaque to discovery, the target's (ADR-061 §6, lane B's B4).
    scope: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    # Any: the connector's non-secret settings (a URL, a path, a page size), validated by it.
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    schedule_minutes: Mapped[int | None] = mapped_column(Integer)
    enabled: Mapped[bool] = mapped_column(Boolean, server_default="true")
    next_run_at: Mapped[datetime | None]
    service_identity_id: Mapped[uuid.UUID]
    credential_ref: Mapped[uuid.UUID | None]


__all__ = ["ImportSource"]
