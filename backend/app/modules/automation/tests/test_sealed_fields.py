"""Automation never names a sealed field, and never shows a hidden value (option A). Pure."""

from app.modules.automation.domain.field_refs import SEALED_CODE, sealed_problems
from app.modules.automation.domain.rules import FieldKind, RuleField
from app.modules.automation.service.sealed_fields import masked

FIELDS = {
    "priority": RuleField(FieldKind.CODE, frozenset({"p1"}), settable=True),
    "custom.badge": RuleField(FieldKind.TEXT, settable=True, sealed=True),
    "custom.floor": RuleField(FieldKind.TEXT, settable=True),
}


def test_a_sealed_field_is_refused_wherever_a_definition_names_it() -> None:
    conditions = {
        "and": [
            {"field": "priority", "op": "eq", "value": "p1"},
            {"field": "custom.badge", "op": "eq", "value": "AB123"},
        ]
    }
    actions = [{"kind": "set", "field": "custom.badge", "value": "X"}]
    assert sealed_problems(FIELDS, {"conditions": conditions, "actions": actions}) == [
        ("conditions", SEALED_CODE, {"field": "custom.badge"}),
        ("actions", SEALED_CODE, {"field": "custom.badge"}),
    ]
    plain = {"field": "custom.floor", "op": "eq", "value": "3"}
    assert sealed_problems(FIELDS, {"conditions": plain, "actions": None}) == []


def test_masking_keeps_the_field_and_operator_but_never_the_value() -> None:
    tree = {
        "or": [
            {"field": "custom.badge", "op": "in", "values": ["A", "B"]},
            {"field": "custom.floor", "op": "eq", "value": "3"},
        ]
    }
    assert masked(tree, {"custom.badge"}) == {
        "or": [
            {"field": "custom.badge", "op": "in", "values": None},
            {"field": "custom.floor", "op": "eq", "value": "3"},
        ]
    }
    actions = [{"kind": "set", "field": "custom.badge", "value": "X", "mode": "overwrite"}]
    assert masked(actions, {"custom.badge"}) == [
        {"kind": "set", "field": "custom.badge", "value": None, "mode": "overwrite"}
    ]
    assert masked(tree, set()) is tree  # nothing hidden: unchanged
    assert masked(None, {"custom.badge"}) is None


def test_a_workflow_step_names_its_fields_however_deep() -> None:
    """Lane C: `values`, `field` and `from_field` in branches and nested actions too."""
    from app.modules.automation.domain.field_refs import workflow_fields  # noqa: PLC0415

    node = {
        "kind": "condition",
        "branches": [
            {"when": {"field": "custom.badge", "op": "eq", "value": "A"}},
            {
                "then": [
                    {"kind": "update_fields", "values": {"custom.floor": "3", "priority": "p1"}},
                    {"kind": "copy", "from_field": "custom.salary", "field": "custom.note"},
                ]
            },
        ],
    }
    assert workflow_fields(node) >= {
        "custom.badge",
        "custom.floor",
        "priority",
        "custom.salary",
        "custom.note",
    }
