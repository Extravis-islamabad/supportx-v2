"""REQ-AI-044 AC1: no AI feature sends or publishes anything without a person's action.

An architecture test over the AI module's code, read as source (no imports, no database). What
AI writes (a summary, a draft, a suggestion) only ever goes back to the person who asked; it
takes effect when they insert it and send it through the record's own routes. So:

1. the AI module reaches no module or shared service that sends or publishes (mail,
   notifications, records' replies and notes, knowledge publishing, workflows);
2. its outbox events are its own (`ai.*`), and no consumer anywhere acts on them, so an AI
   answer cannot set something off later either;
3. its write routes are the known list, each reviewed: a new one fails here until it is
   checked against this rule and added.
"""

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[4]
APP = BACKEND / "app"
AI = APP / "modules" / "ai"

# Other modules the AI module may call: who the person is and what they may do, the audit
# trail, and the licence. None of them sends or publishes on its behalf.
ALLOWED_MODULES = {"ai", "identity_access", "audit", "licensing"}
# Modules the AI module only reads from, and the read ports it may call there (the articles
# it may index and quote, and who may read them; never anything that publishes).
READ_ONLY_PORTS = {
    "knowledge": {
        "index_versions",
        "published_text",
        "index_article_ids",
        "readable_article_ids",
        "visible_article_ids",
    },
}
# Shared services that deliver something to people or change records. Egress (app.shared.egress,
# the outbound HTTP guard) is not here: the providers reach the configured model through it, and
# a model's answer goes back to the person who asked, never on to anyone else.
SENDING_SHARED = (
    "app.shared.mail",
    "app.shared.notifications",
    "app.shared.action_links",
    "app.shared.records",
    "app.shared.connectors",
)
# Every write route of the AI module, as reviewed for REQ-AI-044 (method, path). Settings,
# outcomes and masking patterns change AI's own configuration and log; the summary and writing
# routes return text to the person who asked and write only the AI module's own rows.
REVIEWED_WRITE_ROUTES = {
    ("patch", "/settings"),
    ("post", "/calls/{call_id}/outcome"),
    ("post", "/summaries/{record_type}/{record_id}/refresh"),
    ("post", "/summaries/{record_type}/{record_id}/refresh/stream"),
    ("post", "/writing/{record_type}/{record_id}"),
    ("post", "/writing/{record_type}/{record_id}/stream"),
    ("post", "/mask-patterns"),
    ("patch", "/mask-patterns/{pattern_id}"),
    ("delete", "/mask-patterns/{pattern_id}"),
    ("post", "/mask-patterns/try"),
}


def _sources(root: Path) -> list[Path]:
    return [p for p in root.rglob("*.py") if "tests" not in p.relative_to(root).parts]


def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def test_req_ai_044_ac1_the_ai_module_reaches_nothing_that_sends_or_publishes() -> None:
    reached: dict[str, set[str]] = {}
    for path in _sources(AI):
        for name in _imports(path):
            parts = name.split(".")
            if parts[:2] == ["app", "modules"] and len(parts) > 2:
                if parts[2] not in ALLOWED_MODULES | READ_ONLY_PORTS.keys():
                    reached.setdefault(name, set()).add(path.name)
            elif name.startswith(SENDING_SHARED):
                reached.setdefault(name, set()).add(path.name)
    assert reached == {}, f"the AI module reaches a module or service that sends: {reached}"


def test_req_ai_044_ac1_from_read_only_modules_it_calls_only_their_read_ports() -> None:
    called: set[str] = set()
    for path in _sources(AI):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        # The names a read-only module goes by in this file, `knowledge as kb` included.
        aliases = {
            alias.asname or alias.name: alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module == "app.modules"
            for alias in node.names
            if alias.name in READ_ONLY_PORTS
        }
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id in aliases
            ):
                if node.attr not in READ_ONLY_PORTS[aliases[node.value.id]]:
                    called.add(f"{path.name}: {node.value.id}.{node.attr}")
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                parts = node.module.split(".")
                if (
                    parts[:2] == ["app", "modules"]
                    and len(parts) > 2
                    and parts[2] in READ_ONLY_PORTS
                ):
                    called.update(
                        f"{path.name}: from {node.module} import {alias.name}"
                        for alias in node.names
                        if alias.name not in READ_ONLY_PORTS[parts[2]]
                    )
    assert called == set(), f"the AI module calls more than the read ports it may: {called}"


def test_req_ai_044_ac1_ai_events_are_its_own_and_nothing_acts_on_them() -> None:
    tree = ast.parse((AI / "events.py").read_text(encoding="utf-8"))
    types = [
        node.value.value
        for node in ast.walk(tree)
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and node.target.id == "event_type"
        and isinstance(node.value, ast.Constant)
    ]
    assert types, "no event types found: the test no longer reads ai/events.py"
    assert all(str(t).startswith("ai.") for t in types), types
    # Any mention of an AI event type outside the AI module, however it is written (inside
    # ConsumerSpec(...), or in a named tuple such as automation's TRIGGER_EVENT_TYPES), could
    # subscribe to it: none may exist (lane B's review of #815).
    listeners: list[str] = []
    for path in _sources(APP):
        if path.is_relative_to(AI):
            continue
        listeners += [
            f"{path.relative_to(APP)}:{node.lineno}: {node.value}"
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value in types
        ]
    assert listeners == [], f"an AI event type is named outside the AI module: {listeners}"


def test_req_ai_044_ac1_every_ai_write_route_is_reviewed() -> None:
    found: set[tuple[str, str]] = set()
    for path in _sources(AI / "api"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for decorator in node.decorator_list:
                call = decorator if isinstance(decorator, ast.Call) else None
                func = call.func if call else None
                if (
                    call is not None
                    and isinstance(func, ast.Attribute)
                    and func.attr in {"post", "put", "patch", "delete"}
                    and call.args
                    and isinstance(call.args[0], ast.Constant)
                ):
                    found.add((func.attr, str(call.args[0].value)))
    assert found, "no write routes found: the test no longer reads ai/api"
    assert found == REVIEWED_WRITE_ROUTES, (
        "AI write routes changed; check each new one sends or publishes nothing without a"
        f" person's action (REQ-AI-044), then list it: {found ^ REVIEWED_WRITE_ROUTES}"
    )
