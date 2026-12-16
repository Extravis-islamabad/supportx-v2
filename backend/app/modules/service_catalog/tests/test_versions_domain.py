"""REQ-CAT-025 AC2: comparing two item versions lists added, removed and changed questions,
stages and tasks (WP-047b S4a). Pure domain, no I/O."""

from app.modules.service_catalog.domain.versions import DiffKind, PartDiff, compare, stages_of

V2 = {
    "names": {"en": "Laptop"},
    "questions": [
        {"key": "model", "label": {"en": "Model"}, "kind": "choice", "required": True},
        {"key": "bag", "label": {"en": "Bag"}, "kind": "choice", "required": False},
    ],
    "approval": {"stages": [{"approvers": [{"kind": "requested_for_manager"}]}]},
    "plan": [{"key": "order", "title": {"en": "Order it"}}],
}
V3 = {
    "names": {"en": "Laptop"},
    "questions": [
        {"key": "model", "label": {"en": "Model"}, "kind": "choice", "required": False},
        {"key": "colour", "label": {"en": "Colour"}, "kind": "text", "required": False},
    ],
    "approval": {
        "stages": [
            {"approvers": [{"kind": "requested_for_manager"}]},
            {"approvers": [{"kind": "group", "group_id": "g1"}]},
        ]
    },
    "plan": [
        {"key": "order", "title": {"en": "Order it now"}},
        {"key": "deliver", "title": {"en": "Deliver"}},
    ],
}


def test_questions_added_removed_and_changed_by_key() -> None:
    diff = compare(V2, V3)
    assert PartDiff("colour", DiffKind.ADDED, names={"en": "Colour"}) in diff.questions
    assert PartDiff("bag", DiffKind.REMOVED, names={"en": "Bag"}) in diff.questions
    assert PartDiff("model", DiffKind.CHANGED, ("required",), {"en": "Model"}) in diff.questions


def test_a_stage_added_is_named_by_its_number() -> None:
    assert compare(V2, V3).stages == [PartDiff("2", DiffKind.ADDED)]
    assert compare(V3, V2).stages == [PartDiff("2", DiffKind.REMOVED)]


def test_tasks_added_and_changed() -> None:
    diff = compare(V2, V3)
    assert PartDiff("deliver", DiffKind.ADDED, names={"en": "Deliver"}) in diff.tasks
    assert PartDiff("order", DiffKind.CHANGED, ("title",), {"en": "Order it now"}) in diff.tasks


def test_the_same_version_has_no_difference() -> None:
    diff = compare(V3, V3)
    assert (diff.questions, diff.stages, diff.tasks, diff.fields) == ([], [], [], [])


def test_other_fields_are_named_when_they_change() -> None:
    assert compare(V2, {**V2, "names": {"en": "Laptop (14 inch)"}}).fields == ["names"]


def test_the_single_stage_form_is_one_stage() -> None:
    single = {"approvers": [{"kind": "requested_for_manager"}]}
    assert stages_of(single) == [single]
    assert stages_of(None) == []


def test_a_version_kept_before_a_field_existed_reads_the_value_it_had_then() -> None:
    """Lane A's #976 note: an old snapshot has no review_step (0274); it reads on, as every
    item was, never today's live value. A kept value wins."""
    from app.modules.service_catalog.domain.versions import with_later_defaults  # noqa: PLC0415

    assert with_later_defaults({"names": {"en": "Badge"}})["review_step"] is True
    assert with_later_defaults({"review_step": False})["review_step"] is False
