"""The commit hook lints the commit's own frontend files; CI still lints the whole tree (12-24).

`eslint .` type-checks all ~1,600 frontend files through one program. On a Mac deep in swap a merge
commit's hook ran over two hours, mostly paging (68 min wall, 1 min 40 s CPU). The hook now gets
the staged files by name; CI's frontend-lint job keeps `pnpm lint` (`eslint .`), so a file a type
change breaks without being staged is still caught before merge.
"""

import json
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]


def _hook(hook_id: str) -> dict[str, Any]:
    config = yaml.safe_load((ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
    hooks = [hook for repo in config["repos"] for hook in repo["hooks"] if hook["id"] == hook_id]
    assert len(hooks) == 1
    return dict(hooks[0])


def test_the_hook_lints_only_the_files_it_is_given() -> None:
    hook = _hook("eslint")
    assert hook["pass_filenames"] is True
    assert hook["require_serial"] is True  # one type-checked program, never several at once
    entry = hook["entry"]
    assert "eslint ." not in entry
    assert "pnpm lint" not in entry
    assert '-- "${@#frontend/}"' in entry  # pre-commit's repo-root paths, made frontend-relative
    assert entry.rstrip().endswith("eslint-staged")  # bash -c's $0, so every file is in "$@"
    assert "--max-warnings=0" in entry
    assert "--no-warn-ignored" in entry  # a staged schema.ts (ignored) is no warning
    assert "--max-old-space-size=8192" in entry


def test_the_hook_keeps_pnpm_lints_other_checks() -> None:
    """Whatever `pnpm lint` checks besides eslint, the hook checks too."""
    lint = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))["scripts"][
        "lint"
    ]
    before_eslint = [part.strip() for part in lint.split("&&") if "eslint" not in part]
    assert before_eslint  # ensure-generated and the label order, today
    entry = _hook("eslint")["entry"]
    for check in before_eslint:
        assert check in entry, check


def test_ci_still_lints_the_whole_frontend() -> None:
    package = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    assert "eslint . --max-warnings=0" in package["scripts"]["lint"]
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    target = makefile[makefile.index("\nfrontend-lint:") :].split("\n\n")[0]
    assert "pnpm lint" in target
    lint = _lint_steps()
    assert len(lint) == 1
    assert "eslint" not in lint[0].get("env", {}).get("SKIP", "")


def _jobs() -> dict[str, Any]:
    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    return dict(ci["jobs"])


def _lint_steps() -> list[dict[str, Any]]:
    return [
        step
        for job in _jobs().values()
        for step in job.get("steps", [])
        if step.get("run") == "make frontend-lint"
    ]


def test_cis_pre_commit_job_skips_only_eslint() -> None:
    """Given every file by name, eslint could split into several full runs there; the frontend
    job already lints the tree, so only that hook is skipped and every other hook still runs."""
    steps = _jobs()["pre-commit"]["steps"]
    run = [step for step in steps if step.get("run") == "make precommit"]
    assert len(run) == 1
    assert run[0].get("env", {}).get("SKIP") == "eslint"
