"""The ai module's tables (WP-037, 038): settings, the call log, embeddings and summaries."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql.base import ischema_names
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import UserDefinedType

from app.shared.db.models import (
    Actors,
    Base,
    TenantEntity,
    TenantKeyed,
    TenantScoped,
    Timestamps,
    UuidPrimaryKey,
    utc_now,
)


class AiSettings(TenantKeyed, Base):
    """One row per tenant (REQ-AI-027, 031), created with the defaults on first use.

    AI is on, every feature on, local calls unmasked (masking is always on for an external
    provider, whatever this says), and call text kept for `log_retention_days` (30 by default
    until the product owner confirms the number).
    """

    __tablename__ = "ai_settings"
    __table_args__ = (
        CheckConstraint("log_retention_days BETWEEN 1 AND 365", name="log_retention_range"),
        CheckConstraint(
            "summary_sources IS NULL OR summary_sources <@ "
            "ARRAY['description','replies','public_notes','private_notes']::varchar[]",
            name="summary_sources_known",
        ),
    )

    enabled: Mapped[bool] = mapped_column(Boolean, server_default="true")
    disabled_features: Mapped[list[str]] = mapped_column(ARRAY(String(40)), server_default="{}")
    mask_local: Mapped[bool] = mapped_column(Boolean, server_default="false")
    log_retention_days: Mapped[int] = mapped_column(Integer, server_default="30")
    # Which parts summaries read (WP-038); None: the default, applied at read time.
    summary_sources: Mapped[list[str] | None] = mapped_column(ARRAY(String(20)))
    # REQ-AI-032 AC3 (WP-059a S4): off, calls keep their facts but never their text.
    store_text: Mapped[bool] = mapped_column(Boolean, server_default="true")
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=utc_now)
    updated_by: Mapped[uuid.UUID | None]


class AiCall(UuidPrimaryKey, TenantScoped, Timestamps, Actors, Base):
    """One AI call (REQ-AI-031): who, what, which model, the masked text, the cost and outcome.

    The text (`masked_input`, `output`) is cleared after the tenant's retention period by the
    purge job; the row with its counts and outcome stays for usage and quality reporting.
    """

    __tablename__ = "ai_calls"
    __table_args__ = (
        CheckConstraint("status IN ('ok', 'failed', 'refused')", name="status_code"),
        CheckConstraint(
            "outcome IS NULL OR outcome IN "
            "('accepted', 'edited', 'discarded', 'rejected', 'ignored')",
            name="outcome_code",
        ),
        CheckConstraint(
            "edit_ratio IS NULL OR edit_ratio BETWEEN 0 AND 100", name="edit_ratio_range"
        ),
        CheckConstraint("rating IS NULL OR rating IN (-1, 1)", name="rating_value"),
        Index("ix_ai_calls_tenant_created", "tenant_id", "created_at"),
        Index("ix_ai_calls_tenant_feature", "tenant_id", "feature", "created_at"),
    )

    feature: Mapped[str] = mapped_column(String(40))
    user_id: Mapped[uuid.UUID | None]
    record_type: Mapped[str | None] = mapped_column(String(40))
    record_id: Mapped[uuid.UUID | None]
    provider: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(120))
    masked: Mapped[bool] = mapped_column(Boolean, server_default="false")
    masked_values: Mapped[int] = mapped_column(Integer, server_default="0")
    masked_input: Mapped[str | None] = mapped_column(Text)
    output: Mapped[str | None] = mapped_column(Text)
    tools: Mapped[list[Any]] = mapped_column(JSONB, server_default="[]")
    sources: Mapped[list[Any]] = mapped_column(JSONB, server_default="[]")
    guardrail_events: Mapped[list[Any]] = mapped_column(JSONB, server_default="[]")
    latency_ms: Mapped[int] = mapped_column(Integer, server_default="0")
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    # Hundredths of a US cent per call, when the provider has a price (local models: none).
    cost_estimate: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10))
    error_code: Mapped[str | None] = mapped_column(String(60))
    outcome: Mapped[str | None] = mapped_column(String(10))
    text_purged_at: Mapped[datetime | None]
    # REQ-AI-034 (WP-059a S4): how much of an accepted draft was changed, and an answer's rating.
    edit_ratio: Mapped[int | None] = mapped_column(SmallInteger)
    rating: Mapped[int | None] = mapped_column(SmallInteger)
    # REQ-AI-019 AC2 (WP-059a S2b): how many values of each kind were masked, never the values.
    masked_counts: Mapped[dict[str, int]] = mapped_column(JSONB, server_default="{}")


class AiCallPerson(TenantKeyed, Base):
    """A person a call is about (REQ-AI-032 AC2): erasing them clears the call's text too."""

    __tablename__ = "ai_call_people"
    __table_args__ = (
        ForeignKeyConstraint(["call_id"], ["ai_calls.id"], ondelete="CASCADE"),
        Index("ix_ai_call_people_tenant_person", "tenant_id", "person_id"),
    )

    call_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    person_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)


class AiMaskPattern(TenantEntity):
    """A tenant's own masking pattern (REQ-AI-019): a safe regular expression.

    Masked as `SENSITIVE` in every AI call; checked before it is saved and again before use.
    """

    __tablename__ = "ai_mask_patterns"
    __table_args__ = (
        CheckConstraint("length(name) BETWEEN 1 AND 80", name="name_length"),
        CheckConstraint("length(pattern) BETWEEN 1 AND 200", name="pattern_length"),
        Index(
            "uq_ai_mask_patterns_name",
            "tenant_id",
            func.lower(text("name")),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    name: Mapped[str] = mapped_column(String(80))
    pattern: Mapped[str] = mapped_column(String(200))
    enabled: Mapped[bool] = mapped_column(Boolean, server_default="true")


# The embedding width of both approved models (bge-m3, multilingual-e5-large; D-131). The HNSW
# index needs one fixed width; another width needs a migration first (see 0075).
EMBEDDING_DIMENSION = 1024


class Vector(UserDefinedType[list[float]]):
    """pgvector's `vector(n)`, written and read as text (`[0.1,0.2]`): no extra package."""

    cache_ok = True

    def __init__(self, dimension: int) -> None:
        self.dimension = dimension

    def get_col_spec(self, **_: Any) -> str:  # noqa: ANN401 - SQLAlchemy's signature
        """The column type in DDL."""
        return f"vector({self.dimension})"


# Reflection (Alembic's model check) knows the column type too, instead of warning about it.
ischema_names["vector"] = Vector


class AiEmbedding(UuidPrimaryKey, TenantScoped, Timestamps, Actors, Base):
    """One vector per piece of a record, with the model that made it (REQ-AI-057, 058).

    Searches compare only vectors of the configured model; rows of another model wait for the
    re-embed job (D-131). No text is kept, only its hash, so unchanged text is not embedded again.
    """

    __tablename__ = "ai_embeddings"
    __table_args__ = (
        CheckConstraint(f"dimension = {EMBEDDING_DIMENSION}", name="dimension_width"),
        CheckConstraint("chunk >= 0", name="chunk_positive"),
        UniqueConstraint("tenant_id", "source_type", "source_id", "chunk", "model"),
        Index("ix_ai_embeddings_tenant_model_source", "tenant_id", "model", "source_type"),
        Index(
            "ix_ai_embeddings_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    source_type: Mapped[str] = mapped_column(String(40))
    source_id: Mapped[uuid.UUID]
    chunk: Mapped[int] = mapped_column(SmallInteger, server_default="0")
    model: Mapped[str] = mapped_column(String(120))
    dimension: Mapped[int] = mapped_column(SmallInteger)
    content_hash: Mapped[str] = mapped_column(String(64))
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSION))


class AiSummary(UuidPrimaryKey, TenantScoped, Timestamps, Actors, Base):
    """The latest summary of a record's conversation at one level (REQ-INC-137).

    `with_private` includes private notes (staff who may see them); `public` leaves them out.
    `stale` turns true when a newer entry is added; Refresh makes a new one.
    """

    __tablename__ = "ai_summaries"
    __table_args__ = (
        CheckConstraint("level IN ('with_private', 'public')", name="level_code"),
        UniqueConstraint("tenant_id", "record_type", "record_id", "level"),
    )

    record_type: Mapped[str] = mapped_column(String(40))
    record_id: Mapped[uuid.UUID]
    level: Mapped[str] = mapped_column(String(20))
    text: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(String(120))
    last_entry_id: Mapped[uuid.UUID | None]
    stale: Mapped[bool] = mapped_column(Boolean, server_default="false")
    call_id: Mapped[uuid.UUID | None]
    version: Mapped[int] = mapped_column(Integer, server_default="1")
