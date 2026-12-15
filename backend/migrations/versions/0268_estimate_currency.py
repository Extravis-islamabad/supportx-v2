"""R5-UX-43: a request's estimate keeps the currency it was taken in.

Revision ID: 0268 (reserved by the coordinator, 12-15)
Revises: 0249 (main's head now; re-pointed at this PR's migration turn)

The estimate (D-184) was a bare amount read in today's base currency, so a request raised while
the tenant was in USD showed "PKR 1,020" once the tenant moved to PKR (SR-23). New estimates
snapshot the base currency with the amount (work_items.estimate_columns). Existing ones get it
only where the settings history proves it (the coordinator's ruling, 12-15), else stay null and
the amount shows with no currency label rather than a wrong one:

1. the first base-currency change recorded after the request was raised: the value it replaced
   was in effect then (used only when it is a three-letter code, so a bad history value can
   never fail the check and stop the migration);
2. no change recorded after it: today's value held then, when the settings were not updated
   since, or the history has a row for every settings version since (a version with no history
   row makes the counts differ, and the request keeps null);
3. no settings row: USD. It is what the app reads for that tenant today (base_currency falls back
   to the column's default), and a row is only ever created with the defaults
   (organization.instance: insert ... on conflict do nothing, USD), every later change writing
   history; so a tenant without a row has never been in another currency (the coordinator, 12-15).
   tenant_settings has no created_at, so this fact stands in for "the row existed then".

Every history read names the tenant and the settings row (fc.tenant_id, fc.record_id) besides
RLS. The data step runs once per tenant with app.tenant_id set (business tables force RLS,
0023). The downgrade drops the check, then the column.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0268"
down_revision: str | None = "0249"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "work_items"
CHECK = "ck_work_items_estimate_currency_code"

# The settings row's history is recorded under the tenant's ID (record_changes, record_type
# "tenant_settings", record_id = tenant_id).
PROVEN = """
UPDATE work_items w SET estimate_currency = p.currency
FROM (
    SELECT r.id,
        CASE
        WHEN s.tenant_id IS NULL THEN 'USD'
        ELSE COALESCE(
            (SELECT CASE WHEN fc.old_value #>> '{}' ~ '^[A-Z]{3}$'
                         THEN fc.old_value #>> '{}' END
               FROM field_changes fc
              WHERE fc.tenant_id = r.tenant_id
                AND fc.record_type = 'tenant_settings'
                AND fc.record_id = s.tenant_id
                AND fc.field = 'base_currency'
                AND fc.occurred_at > r.created_at
              ORDER BY fc.occurred_at, fc.record_version
              LIMIT 1),
            CASE WHEN NOT EXISTS (
                     SELECT 1 FROM field_changes fc
                      WHERE fc.tenant_id = r.tenant_id
                        AND fc.record_type = 'tenant_settings'
                        AND fc.record_id = s.tenant_id
                        AND fc.field = 'base_currency'
                        AND fc.occurred_at > r.created_at)
                  AND (s.updated_at <= r.created_at
                       OR (SELECT count(DISTINCT fc.record_version)
                             FROM field_changes fc
                            WHERE fc.tenant_id = r.tenant_id
                              AND fc.record_type = 'tenant_settings'
                              AND fc.record_id = s.tenant_id
                              AND fc.occurred_at > r.created_at)
                          = s.version - COALESCE(
                              (SELECT max(fc.record_version)
                                 FROM field_changes fc
                                WHERE fc.tenant_id = r.tenant_id
                                  AND fc.record_type = 'tenant_settings'
                                  AND fc.record_id = s.tenant_id
                                  AND fc.occurred_at <= r.created_at), 1))
                  AND s.base_currency ~ '^[A-Z]{3}$'
                 THEN s.base_currency END
        )
        END AS currency
      FROM work_items r
      LEFT JOIN tenant_settings s ON s.tenant_id = r.tenant_id
     WHERE r.tenant_id = current_setting('app.tenant_id')::uuid
       AND r.estimated_cost IS NOT NULL
       AND r.estimate_currency IS NULL
) p
WHERE w.id = p.id AND w.tenant_id = current_setting('app.tenant_id')::uuid
  AND p.currency IS NOT NULL
"""

BACKFILL = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        {PROVEN};
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - fixed SQL, no input


def upgrade() -> None:
    """Add the snapshot column and its check, then fill what the history proves."""
    op.add_column(TABLE, sa.Column("estimate_currency", sa.String(3), nullable=True))
    op.create_check_constraint(
        op.f(CHECK), TABLE, "estimate_currency IS NULL OR estimate_currency ~ '^[A-Z]{3}$'"
    )
    op.execute(BACKFILL)


def downgrade() -> None:
    """Drop the check, then the column (the amounts are untouched)."""
    op.drop_constraint(op.f(CHECK), TABLE, type_="check")
    op.drop_column(TABLE, "estimate_currency")
