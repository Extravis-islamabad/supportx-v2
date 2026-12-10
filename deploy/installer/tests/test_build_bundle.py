"""The release workflow's bundle builder (WP-014c S2): what it writes, the installer accepts."""

import importlib.util
from pathlib import Path

import pytest
import supportx_install as si

from tests.test_verify import COSIGN, make_key, sign

BUILDER = Path(__file__).resolve().parents[2] / "release" / "build_bundle.py"
spec = importlib.util.spec_from_file_location("build_bundle", BUILDER)
assert spec is not None
assert spec.loader is not None
build_bundle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_bundle)


def _stage(root: Path) -> None:
    for rel, data in {
        "images/backend.oci.tar": b"image " * 4096,
        "charts/supportx-1.0.0.tgz": b"chart",
        "sbom/backend.cdx.json": b"{}",
        "installer/supportx-install": b"#!/usr/bin/env python3\n",
    }.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)


def test_a_built_and_signed_bundle_verifies(tmp_path: Path) -> None:
    if COSIGN is None:
        pytest.fail("cosign is needed for the installer tests (make installer-test)")
    root = tmp_path / "supportx-1.0.0"
    _stage(root)
    build_bundle.write(root, "1.0.0")
    key = make_key(tmp_path / "keys", "release")
    sign(root, key)
    report = si.verify(root, [key], str(COSIGN))
    assert report.ok, report.problems


def test_the_manifest_lists_every_file_but_itself(tmp_path: Path) -> None:
    root = tmp_path / "b"
    _stage(root)
    (root / build_bundle.SIGNATURE).write_text("old")
    build_bundle.write(root, "1.0.0")
    paths = [e["path"] for e in build_bundle.entries(root)]
    assert paths == sorted(paths)
    assert build_bundle.MANIFEST not in paths
    assert build_bundle.SIGNATURE not in paths
    assert "images/backend.oci.tar" in paths


def test_a_symlink_refuses_the_bundle(tmp_path: Path) -> None:
    root = tmp_path / "b"
    _stage(root)
    (root / "link").symlink_to(root / "charts")
    with pytest.raises(SystemExit, match="not a plain file"):
        build_bundle.write(root, "1.0.0")
