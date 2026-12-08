"""WP-014c S1: `supportx-install verify` refuses any bundle that is not exactly what was signed.

Each test builds a tiny bundle in a temp dir, signs its manifest with a throwaway cosign key made
here (never a real key), and runs verify with no network (a dead proxy, an empty HOME): the
check works air-gapped. Without cosign the tests skip locally, but fail in CI
(SUPPORTX_INSTALLER_REQUIRE_COSIGN=1; lane C's review of the plan).
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import supportx_install as si

COSIGN = shutil.which(os.environ.get(si.COSIGN_ENV, "cosign"))
if COSIGN is None:
    if os.environ.get("SUPPORTX_INSTALLER_REQUIRE_COSIGN") == "1":
        pytest.fail("cosign is required in CI (SUPPORTX_INSTALLER_REQUIRE_COSIGN=1)")
    pytest.skip("cosign is not installed: brew install cosign", allow_module_level=True)

PASSWORD = "throwaway-test-key"  # a key made for this test run only


@pytest.fixture(autouse=True)
def offline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No network and no cosign cache: what an air-gapped host has."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv(si.KEY_ENV, raising=False)


def _cosign(*args: str, cwd: Path) -> None:
    env = {**os.environ, "COSIGN_PASSWORD": PASSWORD}
    subprocess.run([str(COSIGN), *args], cwd=cwd, env=env, check=True, capture_output=True)  # noqa: S603


def make_key(where: Path, name: str) -> Path:
    """A throwaway key pair; returns the public key."""
    where.mkdir(parents=True, exist_ok=True)
    _cosign("generate-key-pair", "--output-key-prefix", name, cwd=where)
    return where / f"{name}.pub"


def sign(bundle: Path, public: Path) -> None:
    """Sign the bundle's manifest with the private key next to `public` (no tlog, offline)."""
    private = public.with_suffix(".key")
    _cosign(
        "sign-blob", "--yes", "--key", str(private), "--use-signing-config=false",
        "--tlog-upload=false", "--bundle", str(bundle / si.SIGNATURE), str(bundle / si.MANIFEST),
        cwd=bundle,
    )  # fmt: skip


def write_manifest(bundle: Path, files: list[dict[str, Any]], **extra: Any) -> None:  # noqa: ANN401 - JSON
    data = {"format": 1, "version": "2026.12.0", "created_at": "2026-12-08T00:00:00Z"}
    data.update(extra)
    data["files"] = files
    (bundle / si.MANIFEST).write_text(json.dumps(data), encoding="utf-8")


CONTENT = {
    "charts/supportx-1.0.0.tgz": b"chart bytes",
    "images/api.tar": b"image bytes " * 1000,
    "ai/manifest.json": b'{"format": 1, "models": []}',
}


def entries(content: dict[str, bytes]) -> list[dict[str, Any]]:
    return [
        {"path": p, "sha256": hashlib.sha256(b).hexdigest(), "size": len(b)}
        for p, b in sorted(content.items())
    ]


@pytest.fixture
def key(tmp_path: Path) -> Path:
    return make_key(tmp_path / "keys", "release")


@pytest.fixture
def bundle(tmp_path: Path, key: Path) -> Path:
    """A good, signed bundle."""
    root = tmp_path / "supportx-2026.12.0"
    for rel, data in CONTENT.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    write_manifest(root, entries(CONTENT))
    sign(root, key)
    return root


def codes(report: si.Report) -> list[tuple[str, str]]:
    return [(p.code, p.path) for p in report.problems]


def test_a_good_bundle_verifies_offline_and_says_which_key_and_cosign(
    bundle: Path, key: Path
) -> None:
    report = si.verify(bundle, [key])
    assert report.ok, report.problems
    assert (report.files, report.bytes) == (3, sum(len(b) for b in CONTENT.values()))
    assert (report.version, report.key) == ("2026.12.0", str(key))
    assert set(report.cosign) == {"path", "version", "sha256"}
    assert len(report.cosign["sha256"]) == 64


def test_a_missing_signature_is_refused(bundle: Path, key: Path) -> None:
    (bundle / si.SIGNATURE).unlink()
    assert codes(si.verify(bundle, [key])) == [("signature_missing", si.SIGNATURE)]


def test_another_keys_signature_is_refused(bundle: Path, tmp_path: Path) -> None:
    other = make_key(tmp_path / "other", "other")
    assert codes(si.verify(bundle, [other])) == [("signature_invalid", si.SIGNATURE)]


def test_a_manifest_changed_after_signing_is_refused(bundle: Path, key: Path) -> None:
    data = json.loads((bundle / si.MANIFEST).read_text())
    data["files"] = data["files"][:-1]  # quietly drop a file from the list
    (bundle / si.MANIFEST).write_text(json.dumps(data))
    assert codes(si.verify(bundle, [key])) == [("signature_invalid", si.SIGNATURE)]


def test_the_signature_is_checked_on_the_bytes_that_are_parsed(bundle: Path, key: Path) -> None:
    """Read once: cosign checks exactly the bytes verify then parses, never the file again."""
    signed = (bundle / si.MANIFEST).read_bytes()
    cosign = si.cosign_identity("cosign")["path"]
    assert si._check_signature(bundle, [key], cosign, signed) == str(key)  # noqa: SLF001
    swapped = signed.replace(b"2026.12.0", b"2026.12.9")
    with pytest.raises(si.Refused) as refused:
        si._check_signature(bundle, [key], cosign, swapped)  # noqa: SLF001
    assert refused.value.problem.code == "signature_invalid"


def test_during_a_key_rotation_either_key_verifies(bundle: Path, key: Path, tmp_path: Path) -> None:
    other = make_key(tmp_path / "other", "next")
    report = si.verify(bundle, [other, key])
    assert report.ok, report.problems
    assert report.key == str(key)


def test_no_key_and_a_missing_key_file_are_refused(bundle: Path, tmp_path: Path) -> None:
    assert codes(si.verify(bundle, [])) == [("key_required", "")]
    gone = tmp_path / "nowhere.pub"
    assert codes(si.verify(bundle, [gone])) == [("key_not_found", str(gone))]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ("edit", ("file_sha256_differs", "images/api.tar")),
        ("truncate", ("file_size_differs", "images/api.tar")),
        ("delete", ("file_missing", "images/api.tar")),
    ],
)
def test_a_changed_file_is_refused_by_name(
    bundle: Path, key: Path, change: str, expected: tuple[str, str]
) -> None:
    target = bundle / "images/api.tar"
    data = target.read_bytes()
    if change == "edit":
        target.write_bytes(b"X" + data[1:])  # same size, other bytes
    elif change == "truncate":
        target.write_bytes(data[:-1])
    else:
        target.unlink()
    assert codes(si.verify(bundle, [key])) == [expected]


@pytest.mark.parametrize("extra", ["extra.sh", "images/nested/extra.tar"])
def test_a_file_not_in_the_manifest_is_refused(bundle: Path, key: Path, extra: str) -> None:
    (bundle / extra).parent.mkdir(parents=True, exist_ok=True)
    (bundle / extra).write_bytes(b"#!/bin/sh\n")
    assert codes(si.verify(bundle, [key])) == [("file_not_listed", extra)]


def test_symlinks_are_refused_inside_and_out(bundle: Path, key: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.write_text("x")
    (bundle / "images/to-outside").symlink_to(outside)
    (bundle / "charts/to-inside").symlink_to(bundle / "images/api.tar")
    (bundle / "linked-dir").symlink_to(bundle / "images", target_is_directory=True)
    found = codes(si.verify(bundle, [key]))
    assert ("symlink_in_bundle", "images/to-outside") in found
    assert ("symlink_in_bundle", "charts/to-inside") in found
    assert ("symlink_in_bundle", "linked-dir") in found


def test_a_symlinked_bundle_root_is_refused(bundle: Path, key: Path, tmp_path: Path) -> None:
    link = tmp_path / "bundle-link"
    link.symlink_to(bundle, target_is_directory=True)
    assert codes(si.verify(link, [key])) == [("bundle_not_a_directory", str(link))]


@pytest.mark.parametrize(
    ("path", "code"),
    [
        ("/etc/passwd", "manifest_path_unsafe"),
        ("../outside", "manifest_path_unsafe"),
        ("images/../../outside", "manifest_path_unsafe"),
        ("images//api.tar", "manifest_path_unsafe"),
        ("manifest.json", "manifest_path_unsafe"),
        ("images/api.tar", "manifest_path_twice"),
    ],
)
def test_a_signed_manifest_with_a_bad_path_is_still_refused(
    bundle: Path, key: Path, path: str, code: str
) -> None:
    # Signed with the real key: the signature holds, the shape check still refuses.
    files = [*entries(CONTENT), {"path": path, "sha256": "0" * 64, "size": 0}]
    write_manifest(bundle, files)
    sign(bundle, key)
    assert [c for c, _ in codes(si.verify(bundle, [key]))] == [code]


def test_a_signed_manifest_of_another_format_is_refused(bundle: Path, key: Path) -> None:
    write_manifest(bundle, entries(CONTENT), format=2)
    sign(bundle, key)
    assert codes(si.verify(bundle, [key])) == [("manifest_format_unsupported", si.MANIFEST)]


def test_an_oversized_manifest_is_refused_before_it_is_parsed(
    bundle: Path, key: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(si, "MAX_MANIFEST_BYTES", 10)
    assert codes(si.verify(bundle, [key])) == [("manifest_too_large", si.MANIFEST)]


def test_verify_writes_nothing(bundle: Path, key: Path) -> None:
    before = sorted((p, p.stat().st_mtime_ns) for p in bundle.rglob("*"))
    si.verify(bundle, [key])
    assert sorted((p, p.stat().st_mtime_ns) for p in bundle.rglob("*")) == before


def test_the_command_line_exits_non_zero_and_prints_json(
    bundle: Path, key: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert si.main(["verify", "--bundle", str(bundle), "--key", str(key)]) == 0
    assert "verified: 3 files" in capsys.readouterr().out
    (bundle / "images/api.tar").write_bytes(b"tampered")
    assert si.main(["verify", "--bundle", str(bundle), "--key", str(key), "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is False
    assert report["problems"][0]["code"] == "file_size_differs"
    assert report["cosign"]["sha256"]


def test_the_key_may_come_from_the_environment(
    bundle: Path, key: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(si.KEY_ENV, str(key))
    assert si.main(["verify", "--bundle", str(bundle)]) == 0
