"""Work items' report projections and the relations their sources offer (ADR-056). Pure."""

from app.modules.work_items.service import report_projections as work_items
from app.shared.reporting import Cardinality, offered, projection_for

# Never in a projection (ADR-056 §1): contact details, free text, money, people behind a unit.
NEVER = {
    "email", "phone", "address", "description", "title", "head_id", "lead_id", "owner_id",
    "extra_cost", "sender_name", "fields", "done_by", "created_by", "updated_by", "deleted_at",
}  # fmt: skip


def test_every_relation_an_incident_offers_and_how_it_joins() -> None:
    relations = {r.name: r for r in work_items.RELATIONS}
    assert set(relations) == {
        "requester", "technician", "group", "site", "department", "tasks", "cis", "assets",
    }  # fmt: skip
    one = {n: r.projection for n, r in relations.items() if r.cardinality is Cardinality.ONE}
    assert one == {
        "requester": "identity_access.person",
        "technician": "identity_access.person",
        "group": "organization.group",
        "site": "organization.site",
        "department": "organization.department",
    }
    # ONE joins on the source's own field (refused when ADR-047 withholds it).
    assert {n: relations[n].foreign_key for n in one} == {
        "requester": "requester_id",
        "technician": "technician_id",
        "group": "group_id",
        "site": "site_id",
        "department": "department_id",
    }
    for name in ("tasks", "cis", "assets"):
        assert relations[name].cardinality is Cardinality.MANY
        assert relations[name].foreign_key == "work_item_id"
    # A link counts only when the viewer may see what it points at (the owner's row rule).
    assert relations["cis"].points_at == ("cmdb.ci", "ci_id")
    assert relations["assets"].points_at == ("assets.asset", "asset_id")
    assert relations["tasks"].points_at is None


def test_no_projection_carries_a_contact_free_text_money_or_person_column() -> None:
    for projection in work_items.PROJECTIONS:
        columns = {c.name for c in projection.view.columns}
        assert not columns & NEVER, (projection.name, columns & NEVER)


def test_they_are_registered_and_the_parent_key_is_never_offered() -> None:
    work_items.register()  # idempotent: the same objects (the module registers at startup)
    for projection in work_items.PROJECTIONS:
        assert projection_for(projection.name) is projection
    task = projection_for("work_items.task")
    assert "work_item_id" not in offered(task, frozenset(task.fields))
