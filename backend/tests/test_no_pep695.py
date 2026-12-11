"""D-215: no PEP 695 generic syntax anywhere in the backend.

Nuitka 2.8.10, the pinned compiler (never 4.x), cannot run `def f[T]`, `class C[T]` or
`type X = ...`: the compiled module fails at import with NameError (lane C's spike, #880). The
pyupgrade rules that suggest that syntax (UP040, UP046, UP047) are off in pyproject.toml; this
keeps it out whoever writes it. Use `TypeVar`, `Generic[...]` and `TypeAlias` instead.
"""

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
SKIP = {".venv", "node_modules", "__pycache__", "build", "dist"}


def _sources() -> list[Path]:
    return [
        path
        for path in BACKEND.rglob("*.py")
        if not SKIP.intersection(path.relative_to(BACKEND).parts)
    ]


def _pep695(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.TypeAlias):
            found.append(f"{path.relative_to(BACKEND)}:{node.lineno}: `type` statement")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and (
            node.type_params
        ):
            found.append(f"{path.relative_to(BACKEND)}:{node.lineno}: {node.name}[...]")
    return found


def test_d215_no_pep695_generics_in_the_backend() -> None:
    sources = _sources()
    assert len(sources) > 500  # the walk found the code, not an empty folder
    found = [hit for path in sources for hit in _pep695(path)]
    assert found == [], (
        "D-215: Nuitka 2.8.10 cannot compile PEP 695 generics; use TypeVar/Generic/TypeAlias:\n"
        + "\n".join(found)
    )


def test_the_scan_sees_each_form() -> None:
    """The guard itself: each PEP 695 form is caught (a scan that finds nothing proves nothing)."""
    for text, form in (
        ("def f[T](x: T) -> T: ...", "f[...]"),
        ("async def g[T](x: T) -> T: ...", "g[...]"),
        ("class C[T]: ...", "C[...]"),
        ("type X = int", "`type` statement"),
    ):
        tree = ast.parse(text)
        node = tree.body[0]
        hit = isinstance(node, ast.TypeAlias) or bool(getattr(node, "type_params", None))
        assert hit, form
