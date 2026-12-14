"""WP-047b S3 (REQ-CAT-029): a catalogue item's business service.

Revision ID: 0249
Revises: 0242 (re-pointed to main's head at its turn)

The technical catalogue view shows the business service each item belongs to. The item stores
the CI's ID only: cmdb owns CIs, so there is no cross-module foreign key (§6.1); the service
checks the CI through cmdb's public interface on save. Expand only, nullable, no data step;
the downgrade drops the column.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0249"
# Re-pointed to main's head at this PR's migration turn (after lane B's 0246-0248).
down_revision: str | None = "0242"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the nullable business service ID."""
    op.add_column("catalog_items", sa.Column("business_service_id", sa.Uuid(), nullable=True))


def downgrade() -> None:
    """Drop it."""
    op.drop_column("catalog_items", "business_service_id")
