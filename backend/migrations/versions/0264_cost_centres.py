"""Cost centres with a financial owner (WP-065 B7; D-231; REQ-PUR-017), 0264.

Expand only. Organization keeps the tenant's cost centres, and the records that named one in
free text gain its ID beside the text (both written from now on, so the text stays true):
- `cost_centres`:
  - `code`: unique among a tenant's live ones, case aside;
  - `names` (en, ar, ur; English required);
  - `owner_id`: the financial owner (D-231), a same-tenant person;
  - `is_active`;
  - `origin`: `migrated` for the rows this migration makes from existing text, `admin` for
    any made since.
- `assets.cost_centre_id` and `work_items.charge_cost_centre_id`: by ID only, never a foreign
  key across modules (rule e), each indexed for the reports.
- `rpt_organization_cost_centre`: the view reports read (ADR-056): code, English name and the
  financial owner, for the reporting role only.

The data step runs once per tenant with app.tenant_id set (RLS forced, 0023's pattern):
- one cost centre per distinct text, trimmed and case-folded only ("IT" and " it " are one;
  "I.T." is another: never guessed), its first spelling as the code and English name;
- a text longer than a code (60 characters) is left as it is with no ID, never cut (two long
  texts could then merge), and counted in a NOTICE so admins can map it by hand (lane A);
- then the IDs are filled where they are still empty.
Running it again adds and changes nothing.

The downgrade drops the additions when every cost centre is one this migration made, unchanged
and without an owner. It refuses, naming the tenant, while admins have entered any (an owner,
names, a new one, a change): that is their data (rule 5h; the coordinator, 2026-12-15).

Revision ID: 0264
Revises: 0249 (main's head today; re-pointed at its queue turn)
Created: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app, grant_report

revision: str = "0264"
down_revision: str | None = "0249"  # re-pointed to main's head at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "cost_centres"
VIEW = "rpt_organization_cost_centre"
ASSET_VIEW = "rpt_assets_asset"
# 0234's asset view, as it stands (its body unchanged), plus `cost_centre_id` at the end: the
# asset report's fields are each in the view (tests/test_report_projections_lane_b.py).
_ASSET_COLUMNS = """
               a.tenant_id, a.id, a.tag, a.name, a.product_id, a.product_type_id, a.state_id,
               a.site_id, a.department_id, a.loanable, a.acquired_on, a.warranty_expires_on,
               a.created_at, a.owner_user_id, a.purchase_price,
               CASE WHEN a.purchase_price IS NULL AND a.purchase_tax IS NULL THEN NULL
                    ELSE COALESCE(a.purchase_price, 0) + COALESCE(a.purchase_tax, 0)
               END AS purchase_total,
               v.book_value, a.managed_by_group_id, a.serial_number, a.barcode, a.vendor_id,
               a.parent_asset_id, a.updated_at, a.cost_centre, a.gl_code"""
_ASSET_FROM = """
        FROM assets a
        LEFT JOIN asset_valuations v ON v.tenant_id = a.tenant_id AND v.asset_id = a.id
        WHERE a.tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
          AND a.deleted_at IS NULL"""
# The asset view as 0264 leaves it (tests read the latest definition from here).
ASSET_VIEW_SQL = f"SELECT{_ASSET_COLUMNS}, a.cost_centre_id {_ASSET_FROM}"
# ADR-056: the reports read cost centres through this view only (the reporting role may read
# nothing under it): the code, the English name and the financial owner (D-231).
VIEW_BODY = f"""
    SELECT id,
           code,
           names ->> 'en' AS name,
           CASE WHEN deleted_at IS NULL THEN owner_id END AS owner_id,
           deleted_at IS NOT NULL AS removed
      FROM {TABLE}
     WHERE tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
"""  # noqa: S608 - a fixed table name, no input
CODE_MAX = 60  # assets.cost_centre's width: the text written beside the ID always fits

_FILL = f"""
DO $$
DECLARE t uuid; unmapped bigint;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        INSERT INTO {TABLE} (id, tenant_id, code, names, origin)
        SELECT gen_random_uuid(), t, found.text,
               jsonb_build_object('en', found.text), 'migrated'
        FROM (
            SELECT DISTINCT ON (lower(btrim(text))) btrim(text) AS text
            FROM (
                SELECT cost_centre AS text FROM assets
                WHERE cost_centre IS NOT NULL AND btrim(cost_centre) <> ''
                UNION ALL
                SELECT charge_cost_centre FROM work_items
                WHERE charge_cost_centre IS NOT NULL AND btrim(charge_cost_centre) <> ''
            ) AS named
            WHERE length(btrim(text)) <= {CODE_MAX}
            ORDER BY lower(btrim(text)), btrim(text)
        ) AS found
        ON CONFLICT DO NOTHING;
        UPDATE assets AS a SET cost_centre_id = c.id
        FROM {TABLE} AS c
        WHERE a.cost_centre_id IS NULL AND a.cost_centre IS NOT NULL
          AND c.deleted_at IS NULL
          AND lower(c.code) = lower(btrim(a.cost_centre));
        UPDATE work_items AS w SET charge_cost_centre_id = c.id
        FROM {TABLE} AS c
        WHERE w.charge_cost_centre_id IS NULL AND w.charge_cost_centre IS NOT NULL
          AND c.deleted_at IS NULL
          AND lower(c.code) = lower(btrim(w.charge_cost_centre));
        SELECT count(*) INTO unmapped FROM work_items
        WHERE charge_cost_centre IS NOT NULL AND charge_cost_centre_id IS NULL
          AND btrim(charge_cost_centre) <> '';
        IF unmapped > 0 THEN
            RAISE NOTICE 'tenant %: % requests keep a cost centre text too long to map', t, unmapped;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - fixed table names, no input

_REFUSE_IF_ENTERED = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (
            SELECT 1 FROM {TABLE}
            WHERE origin <> 'migrated' OR owner_id IS NOT NULL OR version > 1
               OR deleted_at IS NOT NULL OR NOT is_active
        ) THEN
            RAISE EXCEPTION
                'downgrade refused: tenant % has cost centres its admins entered (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - a fixed table name, no input


def upgrade() -> None:
    """The cost centres, the IDs beside the texts, and the per-tenant fill."""
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=CODE_MAX), nullable=False),
        sa.Column("names", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("origin", sa.String(length=10), server_default="admin", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "length(btrim(code)) BETWEEN 1 AND 60", name=op.f(f"ck_{TABLE}_code_length")
        ),
        sa.CheckConstraint("origin IN ('migrated', 'admin')", name=op.f(f"ck_{TABLE}_origin_code")),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{TABLE}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "owner_id"], ["users.tenant_id", "users.id"], name="fk_cost_centres_owner"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_cost_centres_tenant_id_id"),
    )
    op.create_index(
        "uq_cost_centres_code",
        TABLE,
        ["tenant_id", sa.text("lower(code)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index("ix_cost_centres_tenant_owner", TABLE, ["tenant_id", "owner_id"])
    enable_tenant_rls(TABLE)
    grant_app(TABLE, ("SELECT", "INSERT", "UPDATE"))  # soft delete only
    enable_actor_audit(TABLE)

    op.add_column("assets", sa.Column("cost_centre_id", sa.Uuid(), nullable=True))
    op.create_index("ix_assets_cost_centre_id", "assets", ["tenant_id", "cost_centre_id"])
    op.add_column("work_items", sa.Column("charge_cost_centre_id", sa.Uuid(), nullable=True))
    op.create_index(
        "ix_work_items_charge_cost_centre_id", "work_items", ["tenant_id", "charge_cost_centre_id"]
    )
    op.execute(_FILL)
    # security_barrier (0233's pattern): the view's own filter runs before any caller's.
    op.execute(f"CREATE VIEW {VIEW} WITH (security_barrier) AS {VIEW_BODY}")
    grant_report(VIEW)
    # A column added at the end: the view keeps its grants (CREATE OR REPLACE).
    op.execute(f"CREATE OR REPLACE VIEW {ASSET_VIEW} WITH (security_barrier) AS {ASSET_VIEW_SQL}")


def downgrade() -> None:
    """Drops the additions; refuses while a tenant's admins entered cost centres (5h)."""
    op.execute(_REFUSE_IF_ENTERED)
    op.execute(f"DROP VIEW IF EXISTS {VIEW}")
    # Back to 0234's asset view (a column can't be dropped in place), its grant again.
    op.execute(f"DROP VIEW {ASSET_VIEW}")
    op.execute(
        f"CREATE VIEW {ASSET_VIEW} WITH (security_barrier) AS SELECT{_ASSET_COLUMNS}{_ASSET_FROM}"
    )
    grant_report(ASSET_VIEW)
    op.drop_index("ix_work_items_charge_cost_centre_id", table_name="work_items")
    op.drop_column("work_items", "charge_cost_centre_id")
    op.drop_index("ix_assets_cost_centre_id", table_name="assets")
    op.drop_column("assets", "cost_centre_id")
    op.drop_table(TABLE)  # its indexes and policies go with it
