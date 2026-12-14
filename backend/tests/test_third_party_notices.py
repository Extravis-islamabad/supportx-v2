"""The bundle's THIRD-PARTY-NOTICES and our images' licence label (WP-014c S3; lane B, #867).

- The committed notices name DB-IP's CC BY 4.0 attribution, each bundled font's OFL text and
  the NOTICE of every runtime Python dependency that ships one: a dependency added or bumped
  without `make notices` fails here.
- Every image we build says its licence (`org.opencontainers.image.licenses`).
- The release run copies the notices into each bundle.
"""

import importlib.util
import json
import re
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
NOTICES = ROOT / "deploy" / "release" / "THIRD-PARTY-NOTICES"


def _module() -> ModuleType:
    """The release script, loaded by path."""
    spec = importlib.util.spec_from_file_location(
        "third_party_notices", ROOT / "deploy" / "release" / "third_party_notices.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_notices_name_db_ip_and_every_font() -> None:
    text = NOTICES.read_text(encoding="utf-8")
    assert "DB-IP Lite (CC BY 4.0)" in text
    assert "https://creativecommons.org/licenses/by/4.0/" in text
    fonts = json.loads((ROOT / "frontend" / "packages" / "ui" / "package.json").read_text())
    for name, version in fonts["dependencies"].items():
        if name.startswith("@fontsource/"):
            assert f"{name} {version} (SIL Open Font License 1.1)" in text, name


def test_every_runtime_notice_is_in_the_file() -> None:
    try:
        found = _module()._python_notices()  # noqa: SLF001 - the generator's own reader
    except FileNotFoundError:
        pytest.skip("uv is not on PATH here")
    text = NOTICES.read_text(encoding="utf-8")
    assert found, "no runtime NOTICE found: is the backend environment installed?"
    missing = [name for name, _ in found if f"{name} (NOTICE)" not in text]
    assert missing == [], f"run make notices: {missing}"


def test_every_image_we_build_says_its_licence() -> None:
    for dockerfile in sorted((ROOT / "deploy" / "images").glob("*.Dockerfile")):
        text = dockerfile.read_text(encoding="utf-8")
        labels = len(re.findall(r"^LABEL ", text, re.MULTILINE))
        licensed = text.count('org.opencontainers.image.licenses="LicenseRef-Extravis-Proprietary"')
        assert labels == licensed, dockerfile.name


def test_the_release_puts_the_notices_in_each_bundle() -> None:
    # The release stages each bundle through one script (shared with the rehearsal), so the
    # notices are copied there and the workflow must call it.
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    stage = (ROOT / "deploy" / "release" / "stage_bundle.sh").read_text(encoding="utf-8")
    assert "deploy/release/stage_bundle.sh" in workflow
    assert 'cp deploy/release/THIRD-PARTY-NOTICES "$root/THIRD-PARTY-NOTICES"' in stage
