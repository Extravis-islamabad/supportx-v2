"""D-215: Nuitka is pinned to one Apache-2.0 version and its sdist hash; never 4.x (AGPL).

The pin may change only with a decision: a `docs/decisions/D-*.md` that names both the new version
and the new SHA-256. Every image that compiles the backend reads `deploy/release/nuitka.lock`.
"""

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCK = ROOT / "deploy" / "release" / "nuitka.lock"


def _lock() -> dict[str, str]:
    return tomllib.loads(LOCK.read_text(encoding="utf-8"))


def test_the_pin_is_an_exact_version_and_sdist_hash() -> None:
    lock = _lock()
    assert re.fullmatch(r"\d+\.\d+(\.\d+)?", lock["version"])
    assert re.fullmatch(r"[0-9a-f]{64}", lock["sha256"])
    assert lock["url"] == (
        f"https://files.pythonhosted.org/packages/source/n/nuitka/nuitka-{lock['version']}.tar.gz"
    )


def test_never_nuitka_4_or_later() -> None:
    """From 4.0 Nuitka is AGPL-3.0-or-later; only a new decision after legal review may allow it."""
    assert int(_lock()["version"].split(".")[0]) < 4


def test_a_decision_records_this_exact_version_and_hash() -> None:
    lock = _lock()
    recorded = [
        path.name
        for path in sorted((ROOT / "docs" / "decisions").glob("D-*.md"))
        if lock["version"] in (text := path.read_text(encoding="utf-8")) and lock["sha256"] in text
    ]
    assert recorded, "the Nuitka pin changed without a decision naming its version and hash"
