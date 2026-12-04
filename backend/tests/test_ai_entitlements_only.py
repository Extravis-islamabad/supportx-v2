"""No AI code checks deployment mode (REQ-AI-108; CLAUDE.md rule 5f, architecture.md §13.1).

AI features are gated only through the entitlement interface, so the same licence gives the same
AI on SaaS and on-prem (AC2). This guard reads the AI module's code (never its comments or
docstrings) and refuses any branch on the process profile or a deployment name.
"""

import ast
import re
from pathlib import Path

AI = Path(__file__).parents[1] / "app" / "modules" / "ai"
# A deployment named in code: SaaS, on-prem, air-gapped, a "deployment mode" setting.
DEPLOYMENT = re.compile(r"saas|on_?prem|air_?gapped|deployment_mode", re.IGNORECASE)


def _docstrings(tree: ast.AST) -> set[int]:
    """The ids of string constants that are docstrings (allowed to talk about deployments)."""
    found: set[int] = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body:
            first = body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                found.add(id(first.value))
    return found


def _named(node: ast.AST, docstrings: set[int]) -> str | None:
    """The identifier or string a node names in code (docstrings excluded)."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return None if id(node) in docstrings else node.value
    return None


def problems_in(code: str, where: str) -> list[str]:
    """Each place `code` reads the process profile or names a deployment."""
    tree = ast.parse(code)
    docstrings = _docstrings(tree)
    found: list[str] = []
    for node in ast.walk(tree):
        line = f"{where}:{getattr(node, 'lineno', '?')}"
        if isinstance(node, ast.Attribute) and node.attr == "profile":
            found.append(f"{line}: reads the process profile")
        name = _named(node, docstrings)
        if name is not None and DEPLOYMENT.search(name):
            found.append(f"{line}: names a deployment ({name!r})")
    return found


def test_no_ai_code_branches_on_deployment_mode() -> None:
    files = [p for p in AI.rglob("*.py") if "tests" not in p.parts]
    assert files, AI
    problems = [
        problem
        for path in files
        for problem in problems_in(path.read_text(), str(path.relative_to(AI.parents[2])))
    ]
    assert problems == [], "gate AI through has_feature / check_limit, never deployment"


def test_the_guard_catches_a_deployment_branch() -> None:
    """A profile read and a deployment name are caught; a docstring about deployments is not."""
    code = 'def f(s):\n    """On-prem only."""\n    return s.profile == "saas"\n'
    found = problems_in(code, "sample.py")
    assert found == [
        "sample.py:3: reads the process profile",
        "sample.py:3: names a deployment ('saas')",
    ]
