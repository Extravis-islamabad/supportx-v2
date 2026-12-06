"""Fields an automation refers to, against what its author may see (ADR-047 §8; slice b2).

A business rule, trigger or workflow that names a field copies or decides on its value. Its
author must be able to see that field in clear: a field their roles hide or mask cannot be
referenced (422 `field_not_permitted`, checked on the server when the definition is saved),
so nobody wires a hidden value into a place they can see. Pure, no I/O.
"""

from collections.abc import Iterable, Mapping
from typing import Any

# Every key a definition names one field under (conditions, set, set-variable, timer date) ...
REFERENCE_KEYS = frozenset({"field", "from_field", "until_field"})
# ... and the keys that list several (a webhook's fields go out with their values).
LIST_KEYS = frozenset({"fields"})
WITHHELD = frozenset({"hidden", "masked"})


def named_fields(*trees: Any) -> set[str]:  # noqa: ANN401 - JSON definitions
    """Every field name under a reference key, or in a list under a list key, anywhere."""
    found: set[str] = set()

    def walk(node: Any) -> None:  # noqa: ANN401 - JSON
        if isinstance(node, Mapping):
            for key, value in node.items():
                if key in REFERENCE_KEYS and isinstance(value, str):
                    found.add(value)
                elif key in LIST_KEYS and isinstance(value, list | tuple):
                    found.update(v for v in value if isinstance(v, str))
                else:
                    walk(value)
        elif isinstance(node, list | tuple):
            for item in node:
                walk(item)

    for tree in trees:
        walk(tree)
    return found


def withheld(access: Mapping[str, Mapping[str, str]], record_type: str) -> frozenset[str]:
    """The fields of a record type its author does not see in clear (hidden or masked)."""
    return frozenset(f for f, mode in access.get(record_type, {}).items() if mode in WITHHELD)


def refused(
    access: Mapping[str, Mapping[str, str]], record_type: str, trees: Iterable[Any]
) -> list[str]:
    """The fields the definitions name that the author may not see in clear, sorted."""
    return sorted(named_fields(*trees) & withheld(access, record_type))


SEALED_CODE = "automation_field_sealed"


def sealed_problems(
    fields: Mapping[str, Any], parts: Mapping[str, Any]
) -> list[tuple[str, str, dict[str, Any]]]:
    """Each sealed field a definition names, under the part naming it (conditions, actions...).

    A sealed or sensitive custom field's value would be stored in clear in the definition, so
    automation never names one (lane B, 2026-12-06; the coordinator's option A).
    """
    sealed = {name for name, field in fields.items() if getattr(field, "sealed", False)}
    return [
        (path, SEALED_CODE, {"field": name})
        for path, tree in parts.items()
        for name in sorted(named_fields(tree) & sealed)
    ]


def sealed_untouched(
    problems: list[tuple[str, str, Any]], changed: Iterable[str], parts: Iterable[str]
) -> list[tuple[str, str, Any]]:
    """An update's problems without the sealed-field ones of parts it does not change.

    A definition saved before option A may still name a sealed field: switching it off or
    renaming it stays possible (the report asks for the field to be removed), while any change
    to its conditions or actions must leave the sealed field out.
    """
    untouched = set(parts) - set(changed)
    return [p for p in problems if not (p[1] == SEALED_CODE and p[0] in untouched)]


def workflow_fields(node: Any) -> set[str]:  # noqa: ANN401 - a workflow definition's node
    """Every field a workflow step names, however deep (lane C, 2026-12-06).

    `field`, `from_field` and the like (REFERENCE_KEYS), and the keys of any `values` map (a
    field update), in branches and nested actions too.
    """
    found = set(named_fields(node))

    def walk(item: Any) -> None:  # noqa: ANN401 - JSON
        if isinstance(item, Mapping):
            for key, value in item.items():
                if key == "values" and isinstance(value, Mapping):
                    found.update(str(k) for k in value)
                walk(value)
        elif isinstance(item, list | tuple):
            for each in item:
                walk(each)

    walk(node)
    return found
