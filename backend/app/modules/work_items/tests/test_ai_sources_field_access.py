"""AI never reads a field that field access can withhold (REQ-AI-025; ADR-047). Pure, no I/O.

The incident text the AI gets (summaries, writing help, similar incidents) comes from
`service/ai_sources.py`. Today it reads only core fields (subject, description) and the
conversation the person may see; core fields are never offered to field-access rules, so no
withheld value can reach a prompt. This guard keeps it so: a restrictable built-in field (such as
`impact_details`) or a custom field read there fails the build, until it is read through the
person's `field_rules.unseen` like the record page does.
"""

import ast
from pathlib import Path

from app.modules.work_items.domain import field_access

SOURCES = Path(__file__).parents[1] / "service" / "ai_sources.py"
RESTRICTABLE = frozenset(name for fields in field_access.BUILTIN.values() for name in fields) | {
    "custom",
    "custom_text",  # the text projection of custom values (search)
    "answers",
    "risk_answers",  # a change's risk answers (restrictable values too, lane A)
}


def _record_attributes(code: str) -> set[str]:
    """Every `<record or WorkItem>.<attr>` the file reads."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(code)):
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id in {"record", "WorkItem", "item", "work_item"}
        ):
            found.add(node.attr)
    return found


def test_the_ai_sources_read_no_restrictable_field() -> None:
    read = _record_attributes(SOURCES.read_text(encoding="utf-8"))
    assert {"subject", "description"} <= read  # the guard still sees what it should
    assert not read & RESTRICTABLE, sorted(read & RESTRICTABLE)


def test_the_guard_catches_a_restrictable_field() -> None:
    sample = "def f(record):\n    return record.subject + record.impact_details + record.custom\n"
    assert _record_attributes(sample) & RESTRICTABLE == {"impact_details", "custom"}
