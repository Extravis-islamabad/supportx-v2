"""Reports may read survey results, never who answered (survey report sources, lane C), 0218.

Reports run as supportx_report (SET LOCAL ROLE, ADR-033), which reads only what a migration
grants it. The survey sources (invites, responses, answers; D-195) count and group results by
survey, level, channel, question and answer, so every grant here is COLUMN-level and none of
them names a person or a record (Haider, 2026-11-30: results never say who answered):

- never `requester_id`, `token_hash` or `work_item_id` (the record leads to its requester);
- never `created_by` / `updated_by` on any survey table: on a response or an answer they can
  be the requester who answered (lane A's note on the plan);
- `survey_free_text` is never granted at all (it holds what people wrote);
- `survey_versions.content` is granted for the level and answer labels: it is the admin's
  published definition only (lane A, 2026-12-02: no person's text, and they say so first if
  that ever changes).

RLS still filters by tenant (the role has no BYPASSRLS). No data step.

Revision ID: 0218
Revises: 0211
Created: 2026-12-02
"""

from collections.abc import Sequence

from migrations.helpers import grant_report_columns, revoke_report

revision: str = "0218"
# main's head when written; re-pointed onto main's head at its queue turn.
down_revision: str | None = "0211"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GRANTS: dict[str, tuple[str, ...]] = {
    # A survey's name and whether it is anonymous (the source states it; nothing personal).
    "survey_definitions": ("tenant_id", "id", "names", "anonymous", "deleted_at"),
    # Labels of levels and answers, from the version an invite was sent with.
    "survey_versions": ("tenant_id", "id", "definition_id", "number", "content", "deleted_at"),
    # Response rate: sent, answered, expired; test sendings are filtered out by the source.
    "survey_invites": (
        "tenant_id",
        "id",
        "definition_id",
        "version_number",
        "sent_at",
        "expires_at",
        "answered_at",
        "is_test",
        "deleted_at",
    ),
    "survey_responses": (
        "tenant_id",
        "id",
        "invite_id",
        "definition_id",
        "level",
        "channel",
        "answered_at",
        "deleted_at",
    ),
    "survey_answers": (
        "tenant_id",
        "id",
        "response_id",
        "question_key",
        "value_code",
        "deleted_at",
    ),
}


def upgrade() -> None:
    """Grants the reporting role SELECT on exactly the columns the survey sources read."""
    for table, columns in GRANTS.items():
        grant_report_columns(table, columns)


def downgrade() -> None:
    """Takes it back (survey reports then refuse again, as before)."""
    for table in GRANTS:
        revoke_report(table)
