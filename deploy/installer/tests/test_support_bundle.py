"""`supportx-install support-bundle`: logs and versions, redacted, never a secret (POC runbook)."""

import argparse
import ast
import json
import stat
import tarfile
from collections.abc import Sequence
from pathlib import Path

import pytest
import support_bundle as sb

PODS = (
    "supportx-api-1\tapi\tapi\n"
    "supportx-keycloak-0\tkeycloak\tkeycloak\n"
    "supportx-temporal-2\ttemporal\ttemporal\n"
)


class Fake:
    """A kubectl that answers from a table, and records every command it was given."""

    def __init__(self, *, pods_code: int = 0, fail: str | None = None) -> None:
        self.pods_code, self.fail = pods_code, fail
        self.calls: list[list[str]] = []

    def __call__(self, command: Sequence[str]) -> tuple[int, str]:
        cmd = list(command)
        self.calls.append(cmd)
        text = " ".join(cmd)
        if "get pods -o jsonpath={range .items[*]}{.metadata.name}{'\\t'}" in text:
            return self.pods_code, PODS if self.pods_code == 0 else "forbidden"
        if self.fail and self.fail in text:
            return 1, "Error from server: boom"
        if " logs " in f" {text} ":
            return 0, (
                "INFO started\n"
                "ERROR db password=hunter2 failed\n"
                "GET /cb?code=abc&state=xyz\n"
                "auth Bearer abc.def-ghi\n"
            )
        return 0, f"output of {text}\n"


def _args(tmp_path: Path, **over: object) -> argparse.Namespace:
    values = {
        "out": tmp_path / "help.tar.gz",
        "namespace": "supportx",
        "kubectl": "kubectl",
        "since": "24h",
        "json": False,
    } | over
    return argparse.Namespace(**values)


def _members(path: Path) -> dict[str, str]:
    with tarfile.open(path, "r:gz") as tar:
        return {
            m.name: tar.extractfile(m).read().decode()  # type: ignore[union-attr]  # files only
            for m in tar.getmembers()
        }


def test_it_writes_a_redacted_bundle_without_keycloak_or_secrets(tmp_path: Path) -> None:
    fake = Fake()
    assert sb.run(_args(tmp_path), runner=fake) == sb.OK
    out = tmp_path / "help.tar.gz"
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    members = _members(out)
    tops = {name.split("/", 1)[0] for name in members}
    assert len(tops) == 1  # lane B (3): one top folder per bundle
    assert next(iter(tops)).startswith("supportx-support-")
    names = {name.split("/", 1)[1] for name in members}
    assert "logs/supportx-api-1/api.log" in names
    assert not any("keycloak" in n for n in names)  # never Keycloak's log
    log = next(v for k, v in members.items() if k.endswith("api.log"))
    assert "hunter2" not in log
    assert "password=<redacted>" in log
    assert "?<redacted>" in log
    assert "abc&state" not in log
    assert "Bearer <redacted>" in log
    every = " ".join(" ".join(c) for c in fake.calls)
    for never in ("secret", "configmap", "-o yaml", "-o json "):
        assert never not in every
    events = next(c for c in fake.calls if "events" in c)
    assert "-o" not in events  # lane B (2): events without wide, then redacted
    index = json.loads(next(v for k, v in members.items() if k.endswith("index.json")))
    assert index["failed"] == {}
    assert index["since"] == "24h"


def test_a_failed_collector_is_named_and_the_rest_written(tmp_path: Path) -> None:
    assert sb.run(_args(tmp_path), runner=Fake(fail="statefulsets")) == sb.PARTIAL
    index = json.loads(
        next(v for k, v in _members(tmp_path / "help.tar.gz").items() if k.endswith("index.json"))
    )
    assert index["failed"] == {"cluster/statefulsets.txt": "Error from server: boom"}


def test_an_unreadable_namespace_writes_nothing(tmp_path: Path) -> None:
    assert sb.run(_args(tmp_path), runner=Fake(pods_code=1)) == sb.REFUSED
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "over",
    [{"since": "2d"}, {"since": "169h"}, {"since": "0h"}, {"out": Path("help.zip")}],
)
def test_bad_flags_are_refused(tmp_path: Path, over: dict[str, object]) -> None:
    if "out" in over:
        over = {"out": tmp_path / "help.zip"}
    assert sb.run(_args(tmp_path, **over), runner=Fake()) == sb.REFUSED
    assert list(tmp_path.iterdir()) == []


def test_an_existing_output_is_never_overwritten(tmp_path: Path) -> None:
    out = tmp_path / "help.tar.gz"
    out.write_text("keep")
    assert sb.run(_args(tmp_path), runner=Fake()) == sb.REFUSED
    assert out.read_text() == "keep"


def test_the_redactor_matches_ci_log_lines() -> None:
    line = (
        "https://user:pw@host/x?token=1 Authorization: Basic Zm9v api_key: abc"
        " eyJabcdefghij.klmnopqrst.uv"
    )
    got = sb.redact(line)
    for gone in ("user:pw", "token=1", "Zm9v", "abc ", "eyJabcdefghij"):
        assert gone not in got


def test_every_installer_module_runs_on_python_3_9() -> None:
    """The installer runs on the host's python3, 3.9 on older systems (lane B's review): no
    `datetime.UTC` (3.11+), and every module parses with 3.9's grammar."""
    for path in sorted(Path(sb.__file__).parent.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), feature_version=(3, 9))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "datetime":
                assert "UTC" not in {a.name for a in node.names}, path.name
            if isinstance(node, ast.Attribute) and node.attr == "UTC":
                assert not (isinstance(node.value, ast.Name) and node.value.id == "datetime"), (
                    path.name
                )
