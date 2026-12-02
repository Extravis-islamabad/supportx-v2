"""deploy/scripts/sign-in-key.sh (D-190, lane C's rules for the sign-in address job's key pair).

- never regenerates a key without a rotation step;
- `--rotate` ADDS a second kid to the JWKS (never replaces the first), `--switch` moves the job to
  the new key, `--retire` drops the old public key: no step alone locks the job out;
- private keys are 0600 files and never printed: stdout is the public JWKS only;
- `--import` takes an operator's own P-256 key and refuses any other curve.
"""

import json
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "deploy" / "scripts" / "sign-in-key.sh"

pytestmark = pytest.mark.skipif(
    shutil.which("openssl") is None or shutil.which("bash") is None,
    reason="needs openssl and bash",
)


def _run(directory: Path, *step: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - the repository's own script
        ["bash", str(SCRIPT), str(directory), *step],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )


def _kids(out: str) -> list[str]:
    keys = json.loads(out)["keys"]
    assert all("d" not in k for k in keys)  # public keys only, ever
    return [k["kid"] for k in keys]


def test_a_pair_is_made_once_and_never_silently_regenerated(tmp_path: Path) -> None:
    made = _run(tmp_path)
    assert made.returncode == 0, made.stderr
    first = _kids(made.stdout)
    assert len(first) == 1
    assert "PRIVATE" not in made.stdout
    key = tmp_path / "private-key.pem"
    assert stat.S_IMODE(key.stat().st_mode) == 0o600
    again = _run(tmp_path)
    assert again.returncode == 3
    assert "--rotate" in again.stderr
    assert _kids((tmp_path / "jwks.json").read_text()) == first  # untouched


def test_a_rotation_adds_then_switches_then_retires(tmp_path: Path) -> None:
    first = _kids(_run(tmp_path).stdout)
    old_key = (tmp_path / "private-key.pem").read_bytes()
    rotated = _run(tmp_path, "--rotate")
    assert rotated.returncode == 0, rotated.stderr
    both = _kids(rotated.stdout)
    assert both[0] == first[0]
    assert len(both) == 2
    assert (tmp_path / "private-key.pem").read_bytes() == old_key  # the job still signs as before
    assert _run(tmp_path, "--rotate").returncode == 3
    switched = _run(tmp_path, "--switch")
    assert switched.returncode == 0, switched.stderr
    assert _kids(switched.stdout) == both  # both still registered while the job moves
    assert (tmp_path / "private-key.pem").read_bytes() != old_key
    retired = _run(tmp_path, "--retire")
    assert _kids(retired.stdout) == [both[1]]


def test_an_operators_own_key_is_imported_and_another_curve_refused(tmp_path: Path) -> None:
    own = tmp_path / "own.pem"
    subprocess.run(  # noqa: S603
        ["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(own)],  # noqa: S607
        check=True,
        capture_output=True,
    )
    imported = _run(tmp_path / "a", "--import", str(own))
    assert imported.returncode == 0, imported.stderr
    assert len(_kids(imported.stdout)) == 1
    other = tmp_path / "other.pem"
    subprocess.run(  # noqa: S603
        ["openssl", "ecparam", "-name", "secp384r1", "-genkey", "-noout", "-out", str(other)],  # noqa: S607
        check=True,
        capture_output=True,
    )
    assert _run(tmp_path / "b", "--import", str(other)).returncode == 4
    assert not (tmp_path / "b" / "private-key.pem").exists()
