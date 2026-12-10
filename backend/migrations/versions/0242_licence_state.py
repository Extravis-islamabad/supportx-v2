"""The on-prem licence state (WP-013 S2b-3; ADR-057, D-213), 0242.

One row per database, beside the installation record (0238), on the same pattern: a platform
table, not a business table (rule 5a's stated exception, as ADR-054's platform audit chain), no
tenant_id, RLS enabled with no policy and no grant, so only its three migrator-owned definers
reach it, and the app role has EXECUTE on them alone. None takes tenant input.

- **The licence document** (`document`, at most 64 KB): the licence uploaded or imported, which
  wins over the mounted file (the file stays the bootstrap and break-glass copy). The definer
  computes `document_sha256` itself from the bytes (lane C: never a caller's value).
  `uploaded_by` and `uploaded_tenant` are two UUIDs, nothing else.
- **`stamp`**: the ACCEPTED licence's order stamp (`<issued>|<licence_id>|<sha256>`), built by the
  service only from the core-verified payload. Anti-rollback is the service's: it compares the
  stamp here and the seal Secret's before a document is honoured (lane C), never this table.
- **The last decision** (`last_state`, `last_reasons`, `decided_at`): what the licence check last
  concluded, codes only. A restarted worker starts from it, so a still-true reason is never
  announced twice (lane C's note 1 on #882). Not in the seal Secret: when that is gone
  (`keystore_missing`) there would be nothing to read.

Definers:
- `licence_state_get()`: the row, or nothing before the first import or check.
- `licence_state_put_document(document, stamp, uploaded_by, uploaded_tenant)`: stores an accepted
  licence; refuses an empty or oversized document and a malformed stamp.
- `licence_state_put_decision(state, reasons)`: stores the check's decision; refuses an unknown
  state or a reason that is not a short code.

No data step. Downgrade is refused while the row exists (rule 5h): dropping it would lose the
licence an install was given.

Revision ID: 0242
Revises: 0238 (main's head when drafted; re-pointed at its queue turn)
Created: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from migrations.helpers import create_definer_function, drop_definer_function, make_definer_only

revision: str = "0242"
down_revision: str | None = "0238"  # main's head at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "licence_state"
MAX_DOCUMENT_BYTES = 65536  # lane C's cap on an uploaded licence
STAMP = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}\|[^|]{1,100}\|[0-9a-f]{64}$"
STATES = ("active", "grace", "read_only")
REASON = r"^[a-z_]{1,40}$"
MAX_REASONS = 16

GET_BODY = f"""
SELECT document, document_sha256, uploaded_at, uploaded_by, uploaded_tenant, stamp,
       last_state, last_reasons, decided_at
  FROM {TABLE}
"""  # noqa: S608 - fixed names

PUT_DOCUMENT_BODY = f"""
BEGIN
    IF p_document IS NULL OR octet_length(p_document) = 0
       OR octet_length(p_document) > {MAX_DOCUMENT_BYTES} THEN
        RAISE EXCEPTION 'licence_state_put_document: empty or too large' USING ERRCODE = '22023';
    END IF;
    IF p_stamp IS NULL OR p_stamp !~ '{STAMP}' THEN
        RAISE EXCEPTION 'licence_state_put_document: bad stamp' USING ERRCODE = '22023';
    END IF;
    INSERT INTO {TABLE} (singleton, document, document_sha256, uploaded_at, uploaded_by,
                         uploaded_tenant, stamp)
    VALUES (true, p_document, encode(sha256(p_document), 'hex'), now(), p_uploaded_by,
            p_uploaded_tenant, p_stamp)
    ON CONFLICT (singleton) DO UPDATE
       SET document = EXCLUDED.document,
           document_sha256 = EXCLUDED.document_sha256,
           uploaded_at = EXCLUDED.uploaded_at,
           uploaded_by = EXCLUDED.uploaded_by,
           uploaded_tenant = EXCLUDED.uploaded_tenant,
           stamp = EXCLUDED.stamp,
           updated_at = now();
END
"""  # noqa: S608 - fixed names

PUT_DECISION_BODY = f"""
DECLARE
    r text;
BEGIN
    IF p_state IS NULL OR p_state NOT IN ({", ".join(f"'{s}'" for s in STATES)}) THEN
        RAISE EXCEPTION 'licence_state_put_decision: bad state' USING ERRCODE = '22023';
    END IF;
    IF p_reasons IS NULL OR cardinality(p_reasons) > {MAX_REASONS} THEN
        RAISE EXCEPTION 'licence_state_put_decision: bad reasons' USING ERRCODE = '22023';
    END IF;
    FOREACH r IN ARRAY p_reasons LOOP
        IF r IS NULL OR r !~ '{REASON}' THEN
            RAISE EXCEPTION 'licence_state_put_decision: a reason is not a code'
                USING ERRCODE = '22023';
        END IF;
    END LOOP;
    INSERT INTO {TABLE} (singleton, last_state, last_reasons, decided_at)
    VALUES (true, p_state, p_reasons, now())
    ON CONFLICT (singleton) DO UPDATE
       SET last_state = EXCLUDED.last_state,
           last_reasons = EXCLUDED.last_reasons,
           decided_at = EXCLUDED.decided_at,
           updated_at = now();
END
"""  # noqa: S608 - fixed names

GET_SIGNATURE = "licence_state_get()"
PUT_DOCUMENT_ARGS = "p_document bytea, p_stamp text, p_uploaded_by uuid, p_uploaded_tenant uuid"
PUT_DOCUMENT_SIGNATURE = "licence_state_put_document(bytea, text, uuid, uuid)"
PUT_DECISION_ARGS = "p_state text, p_reasons text[]"
PUT_DECISION_SIGNATURE = "licence_state_put_decision(text, text[])"

GUARD = f"""
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM {TABLE}) THEN
        RAISE EXCEPTION 'downgrade refused: a licence state is recorded (rule 5h)';
    END IF;
END $$;
"""  # noqa: S608 - fixed names


def upgrade() -> None:
    """The table (definer-only, one row) and its three definers."""
    op.create_table(
        TABLE,
        sa.Column("singleton", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("document", sa.LargeBinary(), nullable=True),
        sa.Column("document_sha256", sa.String(length=64), nullable=True),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("uploaded_by", sa.Uuid(), nullable=True),
        sa.Column("uploaded_tenant", sa.Uuid(), nullable=True),
        sa.Column("stamp", sa.Text(), nullable=True),
        sa.Column("last_state", sa.String(length=20), nullable=True),
        sa.Column(
            "last_reasons", sa.ARRAY(sa.Text()), server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("singleton", name=op.f(f"pk_{TABLE}")),
        sa.CheckConstraint("singleton", name=op.f(f"ck_{TABLE}_singleton")),
        sa.CheckConstraint(
            f"document IS NULL OR octet_length(document) BETWEEN 1 AND {MAX_DOCUMENT_BYTES}",
            name=op.f(f"ck_{TABLE}_document"),
        ),
        sa.CheckConstraint(
            "document_sha256 IS NULL OR document_sha256 ~ '^[0-9a-f]{64}$'",
            name=op.f(f"ck_{TABLE}_document_sha256"),
        ),
        sa.CheckConstraint(f"stamp IS NULL OR stamp ~ '{STAMP}'", name=op.f(f"ck_{TABLE}_stamp")),
        sa.CheckConstraint(
            f"last_state IS NULL OR last_state IN ({', '.join(repr(s) for s in STATES)})",
            name=op.f(f"ck_{TABLE}_last_state"),
        ),
        sa.CheckConstraint(
            f"cardinality(last_reasons) <= {MAX_REASONS}", name=op.f(f"ck_{TABLE}_last_reasons")
        ),
    )  # fmt: skip
    make_definer_only(TABLE)
    create_definer_function(
        "licence_state_get",
        "",
        "TABLE (document bytea, document_sha256 text, uploaded_at timestamptz, uploaded_by uuid,"
        " uploaded_tenant uuid, stamp text, last_state text, last_reasons text[],"
        " decided_at timestamptz)",
        GET_BODY,
    )
    create_definer_function(
        "licence_state_put_document", PUT_DOCUMENT_ARGS, "void", PUT_DOCUMENT_BODY,
        language="plpgsql", volatility="VOLATILE",
    )  # fmt: skip
    create_definer_function(
        "licence_state_put_decision", PUT_DECISION_ARGS, "void", PUT_DECISION_BODY,
        language="plpgsql", volatility="VOLATILE",
    )  # fmt: skip


def downgrade() -> None:
    """Refused while the row exists; else the definers and the table go."""
    op.execute(GUARD)
    drop_definer_function(PUT_DECISION_SIGNATURE)
    drop_definer_function(PUT_DOCUMENT_SIGNATURE)
    drop_definer_function(GET_SIGNATURE)
    op.drop_table(TABLE)
