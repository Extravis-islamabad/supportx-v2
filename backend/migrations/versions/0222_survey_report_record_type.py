"""Survey reports may group response rates by record type (D-199 follow-up, lane C), 0222.

SV2 (0216) added `survey_invites.record_type`: the record's type when the survey was sent
(incident or service request), never the record itself. 0218's grants are column-level, so the
reporting role cannot read it until it is granted. A column grant replaces the table's grant
(REVOKE ALL, then GRANT SELECT on the listed columns), so this lists 0218's columns again plus
`record_type`; the downgrade puts back 0218's list. Still never `requester_id`, `token_hash`,
`work_item_id`, `created_by` or `updated_by` (tests/db/test_survey_report_grants.py).

No data step.

Revision ID: 0222
Revises: 0216
Created: 2026-12-03
"""

from collections.abc import Sequence

from migrations.helpers import grant_report_columns

revision: str = "0222"
# main's head when written (after #705); re-pointed at its queue turn (0221 after #692).
down_revision: str | None = "0216"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "survey_invites"
BEFORE: tuple[str, ...] = (
    "tenant_id",
    "id",
    "definition_id",
    "version_number",
    "sent_at",
    "expires_at",
    "answered_at",
    "is_test",
    "deleted_at",
)
GRANTS: dict[str, tuple[str, ...]] = {TABLE: (*BEFORE, "record_type")}


def upgrade() -> None:
    """Grants the reporting role `survey_invites.record_type` beside 0218's columns."""
    grant_report_columns(TABLE, GRANTS[TABLE])


def downgrade() -> None:
    """Back to 0218's columns."""
    grant_report_columns(TABLE, BEFORE)
