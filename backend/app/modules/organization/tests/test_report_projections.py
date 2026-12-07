"""Sites, departments and groups as report projections (ADR-056). Pure."""

from app.modules.organization.service import report_projections
from app.shared.reporting import offered, projection_for

# Never in a projection (ADR-056 §1): contact details, free text, the people behind a unit.
NEVER = {
    "email", "phone", "address", "description", "head_id", "lead_id", "sender_name",
    "created_by", "updated_by", "deleted_at",
}  # fmt: skip


def test_no_projection_carries_a_contact_free_text_or_person_column() -> None:
    for projection in report_projections.PROJECTIONS:
        columns = {c.name for c in projection.view.columns}
        assert not columns & NEVER, (projection.name, columns & NEVER)


def test_they_are_registered_with_what_a_report_may_show() -> None:
    report_projections.register()  # idempotent: the same objects (registered at import)
    shown = {p.name: set(offered(p, frozenset(p.fields))) for p in report_projections.PROJECTIONS}
    assert shown == {
        "organization.site": {"id", "name", "removed", "time_zone"},
        "organization.department": {"id", "name", "removed", "site_id"},
        "organization.group": {"id", "name", "removed"},
    }
    for projection in report_projections.PROJECTIONS:
        assert projection_for(projection.name) is projection
