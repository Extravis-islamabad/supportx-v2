"""What a tenant's own notification template may contain, checked when it is saved (WP-056 S1).

REQ-NTF-011 AC2 and AC3, the coordinator's condition (2): a template that reaches beyond its
event's variables, or uses a construct that could, is refused at save with a message naming
the problem, never only at render. Rendering keeps the sandbox as it is
(`domain.templates.render`); this is the first line, a whitelist over the parsed template:

- only the event's offered variables (the existing `unknown_variables` check);
- no attribute or item whose name starts with "_" (`__class__`, `_secret`);
- no call of any kind: `.format(...)`, `cycler()`, `range()`, `loop.cycle()`, a method;
- no `%` string formatting;
- only plain text filters (upper, default, join ...), never `attr`, `format`, `map` or
  `xmlattr`;
- no `include`, `import`, `extends`, `macro`, `call` or `filter` blocks.

Conditions (`{% if record.asset %}`) and lists (`{% for row in ... %}`) stay possible.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field

from jinja2 import TemplateSyntaxError, nodes
from jinja2.sandbox import SandboxedEnvironment

from app.modules.notifications.domain.templates import SYNTAX, unknown_variables

# Parsing only (the same syntax as rendering); rendering keeps the module's own sandbox.
_PARSER = SandboxedEnvironment(autoescape=False)

# The problems, as field error codes (labelled `errors.field.<code>`).
UNKNOWN = "template_variable_unknown"  # {variable}
PRIVATE = "template_private_name"  # {name}
CALL = "template_call_not_allowed"
FORMAT = "template_format_not_allowed"
FILTER = "template_filter_not_allowed"  # {filter}
TAG = "template_tag_not_allowed"  # {tag}
# Lane B's #835 review: a tenant template renders in shared workers.
ARITHMETIC = "template_arithmetic_not_allowed"  # *, **, / and //: "x" * 10**9 and the like
DYNAMIC_KEY = "template_dynamic_key"  # record[var] or record['_' ~ 'x']: only literal keys
LOOP_DEPTH = "template_loop_too_deep"  # {max}
MAX_LOOP_DEPTH = 2

# A node of these kinds is refused whatever it holds (its code).
_SIMPLE: tuple[tuple[type[nodes.Node], str], ...] = (
    (nodes.Call, CALL),
    (nodes.Mod, FORMAT),
    (nodes.Mul, ARITHMETIC),
    (nodes.Pow, ARITHMETIC),
    (nodes.Div, ARITHMETIC),
    (nodes.FloorDiv, ARITHMETIC),
)
SAFE_FILTERS = frozenset(
    {
        "capitalize",
        "default",
        "d",
        "first",
        "join",
        "last",
        "length",
        "count",
        "lower",
        "replace",
        "title",
        "trim",
        "truncate",
        "upper",
        "wordcount",
    }
)
_BLOCKED_TAGS: dict[type[nodes.Node], str] = {
    nodes.Include: "include",
    nodes.Import: "import",
    nodes.FromImport: "import",
    nodes.Extends: "extends",
    nodes.Macro: "macro",
    nodes.CallBlock: "call",
    nodes.FilterBlock: "filter",
}


@dataclass(frozen=True)
class TemplateProblem:
    """One reason a template part cannot be saved, by code and the name it concerns."""

    code: str
    params: dict[str, str] = field(default_factory=dict)


def _walk(node: nodes.Node) -> Iterable[nodes.Node]:
    yield node
    for child in node.iter_child_nodes():
        yield from _walk(child)


def _private(node: nodes.Node) -> str | None:
    """The name of an attribute, item or variable starting with "_", if this node reads one."""
    if isinstance(node, nodes.Getattr):
        name: object = node.attr
    elif isinstance(node, nodes.Getitem) and isinstance(node.arg, nodes.Const):
        name = node.arg.value
    elif isinstance(node, nodes.Name):
        name = node.name
    else:
        return None
    return name if isinstance(name, str) and name.startswith("_") else None


def _node_problem(node: nodes.Node) -> TemplateProblem | None:
    """What is wrong with one node of the parsed template, if anything."""
    private = _private(node)
    if private is not None:
        return TemplateProblem(PRIVATE, {"name": private})
    simple = next((code for kind, code in _SIMPLE if isinstance(node, kind)), None)
    if simple is not None:
        return TemplateProblem(simple)
    if isinstance(node, nodes.Getitem) and not isinstance(node.arg, nodes.Const):
        return TemplateProblem(DYNAMIC_KEY)
    if isinstance(node, nodes.Filter) and node.name not in SAFE_FILTERS:
        return TemplateProblem(FILTER, {"filter": node.name})
    tag = next((t for kind, t in _BLOCKED_TAGS.items() if isinstance(node, kind)), None)
    return None if tag is None else TemplateProblem(TAG, {"tag": tag})


def _loop_depth(node: nodes.Node, depth: int = 0) -> int:
    """The deepest nesting of `for` loops under `node`."""
    here = depth + 1 if isinstance(node, nodes.For) else depth
    return max([here, *(_loop_depth(child, here) for child in node.iter_child_nodes())])


def problems(source: str, offered: Iterable[str]) -> list[TemplateProblem]:
    """Every problem of one template part (subject, body or in-app text); none: it may be saved."""
    try:
        tree = _PARSER.parse(source)
    except TemplateSyntaxError as error:
        return [TemplateProblem(SYNTAX, {"line": str(error.lineno)})]
    found: list[TemplateProblem] = []

    def add(problem: TemplateProblem) -> None:
        if problem not in found:
            found.append(problem)

    for node in _walk(tree):
        problem = _node_problem(node)
        if problem is not None:
            add(problem)
    if _loop_depth(tree) > MAX_LOOP_DEPTH:
        add(TemplateProblem(LOOP_DEPTH, {"max": str(MAX_LOOP_DEPTH)}))
    # Names the event does not offer (loop, cycler, range, self ... included): AC2, AC3.
    for name in unknown_variables(source, set(offered)):
        if not name.split(".", 1)[0].startswith("_"):
            add(TemplateProblem(UNKNOWN, {"variable": name}))
    return found
