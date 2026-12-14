"""deploy/scripts/secrets.sh never puts a secret value on a command line, and never prints one.

Every process's argv is readable by every user on the server (ps, /proc/<pid>/cmdline), so a
`--from-literal=password=…` there leaks it. The script is run here against stand-ins: kubectl is a
fake that keeps what it reads on stdin, openssl's `rand` answers values the test knows, and every
other tool the script runs is wrapped to log its argv before running the real one. No known value
may be in any logged argv, or in the script's output, even under `bash -x`; each must reach kubectl
on stdin, in a manifest or a merge patch.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "deploy" / "scripts" / "secrets.sh"
BASH = shutil.which("bash")
# Every other tool secrets.sh and sign-in-key.sh run.
WRAPPED = (
    "base64", "bash", "cat", "chmod", "date", "dirname", "grep", "mktemp", "mv", "python3", "rm",
    "tail",
)  # fmt: skip
APP_KEYS = 24  # the keys of a new supportx-app Secret
ADDED_KEYS = 13  # what add_missing fills in on an existing one with none of them

pytestmark = pytest.mark.skipif(
    BASH is None or shutil.which("openssl") is None,
    reason="needs bash and openssl",
)

# openssl: `rand` answers a value the test records; anything else (the sign-in key) is the real one.
FAKE_OPENSSL = """
import base64, os, sys
args = sys.argv[1:]
with open(os.environ["ARGV_LOG"], "a") as log:
    log.write("openssl " + " ".join(args) + "\\n")
if args[:1] == ["rand"]:
    count_file = os.environ["VALUES_LOG"] + ".n"
    n = int(open(count_file).read()) + 1 if os.path.exists(count_file) else 1
    open(count_file, "w").write(str(n))
    size = int(args[-1])
    seed = (b"S3CR3T%05d" % n).ljust(size, b"x")[:size]
    value = seed.hex() if args[1] == "-hex" else base64.b64encode(seed).decode()
    with open(os.environ["VALUES_LOG"], "a") as values:
        values.write(value + "\\n")
    print(value)
else:
    os.execv(os.environ["REAL_OPENSSL"], ["openssl", *args])
"""

# kubectl: what a cluster would answer, per FAKE_STATE (fresh: nothing exists; existing: every
# Secret exists, and supportx-app has none of the keys add_missing fills in; complete: every
# Secret exists with every key).
FAKE_KUBECTL = """
import os, sys
args = sys.argv[1:]
with open(os.environ["ARGV_LOG"], "a") as log:
    log.write("kubectl " + " ".join(args) + "\\n")
words = [a for a in args if not a.startswith("-") and a != os.environ["NS"]]
fresh = os.environ["FAKE_STATE"] == "fresh"
if words[:2] == ["get", "namespace"]:
    sys.exit(0)
if words[:1] == ["get"]:
    if any(a.startswith("-o") or a.startswith("jsonpath") for a in args):
        if os.environ["FAKE_STATE"] == "complete":
            print("c2V0")  # a field that holds a value
        sys.exit(0)  # otherwise an empty field
    sys.exit(1 if fresh else 0)
if "--dry-run=client" in args:
    print("{}")
    sys.exit(0)
if words[:1] in (["create"], ["patch"], ["apply"]) and ("-f" in args or "--patch-file" in args):
    with open(os.environ["STDIN_LOG"], "a") as out:
        out.write(sys.stdin.read() + "\\n")
    sys.exit(0)
sys.exit(0)
"""


def _wrap(bin_dir: Path, name: str) -> None:
    real = shutil.which(name)
    assert real, name
    tool = bin_dir / name
    tool.write_text(
        f'#!{BASH}\n{{ printf "%s" "{name}"; printf " %s" "$@"; printf "\\n"; }} >>"$ARGV_LOG"\n'
        f'exec {real} "$@"\n'
    )
    tool.chmod(0o755)


def _run(tmp_path: Path, state: str, *, trace: bool) -> tuple[str, list[str], str, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in WRAPPED:
        _wrap(bin_dir, name)
    for name, body in (("openssl", FAKE_OPENSSL), ("kubectl", FAKE_KUBECTL)):
        tool = bin_dir / name
        tool.write_text(f"#!{sys.executable}\n{body}")
        tool.chmod(0o755)
    logs = {name: tmp_path / f"{name}.log" for name in ("argv", "values", "stdin")}
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "ARGV_LOG": str(logs["argv"]),
        "VALUES_LOG": str(logs["values"]),
        "STDIN_LOG": str(logs["stdin"]),
        "REAL_OPENSSL": str(shutil.which("openssl")),
        "FAKE_STATE": state,
        "NS": "sx-test",
    }
    command = [str(BASH), *(["-x"] if trace else []), str(SCRIPT), "sx-test"]
    result = subprocess.run(command, env=env, capture_output=True, text=True, check=False)  # noqa: S603
    assert result.returncode == 0, result.stderr
    values = logs["values"].read_text().split()
    stdin = logs["stdin"].read_text() if logs["stdin"].exists() else ""
    return logs["argv"].read_text(), values, stdin, result.stdout + result.stderr


@pytest.mark.parametrize("state", ["fresh", "existing"])
@pytest.mark.parametrize("trace", [False, True], ids=["plain", "bash -x"])
def test_no_value_on_a_command_line_or_in_the_output(
    tmp_path: Path, state: str, *, trace: bool
) -> None:
    argv, values, stdin, output = _run(tmp_path, state, trace=trace)
    assert values, "the script made no values"
    for value in values:
        assert value not in argv, f"a generated value is on a command line ({state})"
        assert value not in output, f"a generated value was printed ({state})"
    # Each value went to kubectl on stdin instead (S3 keys pair up with their SeaweedFS config).
    assert all(value in stdin for value in values)


def test_a_fresh_install_creates_each_secret_from_a_manifest(tmp_path: Path) -> None:
    _, _, stdin, _ = _run(tmp_path, "fresh", trace=False)
    docs = [json.loads(line) for line in stdin.splitlines() if line.startswith('{"apiVersion"')]
    by_name = {doc["metadata"]["name"]: doc for doc in docs}
    assert len(by_name["supportx-app"]["stringData"]) == APP_KEYS
    assert by_name["supportx-app"]["type"] == "Opaque"
    for name, user in (("supportx-db-keycloak", "keycloak"),
                       ("supportx-db-seaweedfs-filer", "seaweedfs_filer")):  # fmt: skip
        assert by_name[name]["type"] == "kubernetes.io/basic-auth"
        assert by_name[name]["stringData"]["username"] == user
        assert by_name[name]["stringData"]["password"]


def test_an_existing_secret_gets_only_merge_patches(tmp_path: Path) -> None:
    argv, _, stdin, _ = _run(tmp_path, "existing", trace=False)
    patches = [json.loads(line) for line in stdin.splitlines() if line.startswith('{"stringData"')]
    assert len(patches) == ADDED_KEYS
    assert all(len(patch["stringData"]) == 1 for patch in patches)
    assert "create -f" not in argv  # nothing existing is replaced


def test_a_complete_secret_is_left_alone(tmp_path: Path) -> None:
    argv, _, stdin, output = _run(tmp_path, "complete", trace=False)
    assert stdin == ""  # no manifest and no patch
    assert "create -f" not in argv
    assert "patch" not in argv
    assert "existing values left unchanged" in output
