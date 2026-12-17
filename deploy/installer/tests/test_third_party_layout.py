"""The bundle's third-party OCI layout for one architecture (WP-014c S3b), no registry.

A fake `copy` writes each lock image as a two-platform index (amd64, arm64, plus an
attestation) into the layout, as `oras cp` would; staging must keep each index and only the
chosen architecture's image, and name everything by its original reference.
"""

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

RELEASE = Path(__file__).resolve().parents[2] / "release"


def _load(name: str) -> ModuleType:
    sys.path.insert(0, str(RELEASE))
    spec = importlib.util.spec_from_file_location(name, RELEASE / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


layout_mod = _load("third_party_layout")
INDEX = "application/vnd.oci.image.index.v1+json"
MANIFEST = "application/vnd.oci.image.manifest.v1+json"


def _put(layout: Path, data: bytes) -> str:
    digest = "sha256:" + hashlib.sha256(data).hexdigest()
    path = layout / "blobs" / "sha256" / digest.split(":")[1]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return digest


def _image(layout: Path, seed: str, arch: str) -> dict:  # type: ignore[type-arg]  # OCI descriptor
    config = _put(layout, f"config {seed} {arch}".encode())
    layer = _put(layout, f"layer {seed} {arch}".encode())
    body = json.dumps({"mediaType": MANIFEST, "config": {"digest": config},
                       "layers": [{"digest": layer}]}).encode()  # fmt: skip
    return {"mediaType": MANIFEST, "digest": _put(layout, body),
            "platform": {"os": "linux", "architecture": arch}}  # fmt: skip


def fake_copy(registry: dict[str, str]) -> object:
    """Writes each reference's index; `registry` maps the lock digest the copy must produce."""

    def copy(reference: str, layout: Path, tag: str) -> None:
        seed = reference.split("@", maxsplit=1)[0]
        manifests = [_image(layout, seed, "amd64"), _image(layout, seed, "arm64")]
        attestation = {"mediaType": MANIFEST, "digest": _put(layout, f"att {seed}".encode()),
                       "platform": {"os": "unknown", "architecture": "unknown"}}  # fmt: skip
        body = json.dumps({"mediaType": INDEX, "manifests": [*manifests, attestation]}).encode()
        digest = _put(layout, body)
        registry[reference] = digest
        index_path = layout / "index.json"
        index = json.loads(index_path.read_text()) if index_path.exists() else {"manifests": []}
        index["manifests"].append({"mediaType": INDEX, "digest": digest,
                                   "annotations": {layout_mod.REF_NAME: tag}})  # fmt: skip
        # Like oras: each child manifest also listed, untagged.
        index["manifests"] += [{"mediaType": MANIFEST, "digest": m["digest"]} for m in manifests]
        index_path.write_text(json.dumps(index))

    return copy


@pytest.fixture
def lock(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, str]:
    """A two-image lock whose digests are what the fake copy will produce."""
    produced: dict[str, str] = {}
    scratch = tmp_path / "scratch"
    copy = fake_copy(produced)
    refs = ["docker.io/valkey/valkey:9.1.2", "quay.io/keycloak/keycloak:26.8.1"]
    for ref in refs:
        copy(f"{ref.rsplit(':', 1)[0]}@placeholder", scratch, "x")  # type: ignore[operator]
    images = [{"ref": ref, "digest": produced[f"{ref.rsplit(':', 1)[0]}@placeholder"],
               "source": "chart"} for ref in refs]  # fmt: skip
    fake_lock = {"prereqs": [], "images": images}
    monkeypatch.setattr(layout_mod.tpi, "load", lambda: fake_lock)

    def copy_by_digest(reference: str, layout: Path, tag: str) -> None:
        name, _, _ = reference.partition("@")
        copy(f"{name}@placeholder", layout, tag)  # type: ignore[operator]

    monkeypatch.setattr(layout_mod, "oras_copy", copy_by_digest)
    return {i["ref"]: i["digest"] for i in images}


@pytest.mark.parametrize("arch", ["amd64", "arm64"])
def test_each_index_stays_with_only_its_architecture(
    tmp_path: Path, lock: dict[str, str], arch: str
) -> None:
    root = tmp_path / "bundle"
    assert layout_mod.stage(root, arch, copy=layout_mod.oras_copy) == []
    oci = root / "images" / "third-party" / "oci"
    listed = json.loads((root / "images" / "third-party" / "index.json").read_text())
    assert [i["ref"] for i in listed] == sorted(lock)
    other = "arm64" if arch == "amd64" else "amd64"
    blobs = {p.read_bytes() for p in (oci / "blobs" / "sha256").iterdir()}
    for item in listed:
        assert item["digest"] == lock[item["ref"]]  # the index digest the chart pins resolves
        assert (oci / "blobs" / "sha256" / item["platform_digest"].split(":")[1]).is_file()
    assert any(f" {arch}".encode() in b for b in blobs)
    assert not any(f" {other}".encode() in b for b in blobs)  # no other architecture's layers
    assert not any(b.startswith(b"att ") for b in blobs)  # nor attestations
    names = [m["annotations"] for m in json.loads((oci / "index.json").read_text())["manifests"]]
    pinned = {f"{layout_mod.tpi.parse(r).name}@{d}" for r, d in lock.items()}
    # Each image by its tag and by its digest: a chart's `tag@digest` is looked up by the latter.
    assert {n[layout_mod.CONTAINERD_NAME] for n in names} == set(lock) | pinned


def test_an_image_without_the_architecture_is_named(tmp_path: Path) -> None:
    layout = tmp_path / "oci"
    body = json.dumps({"mediaType": INDEX, "manifests": [_image(layout, "x", "amd64")]}).encode()
    digest = _put(layout, body)
    (layout / "index.json").write_text(
        json.dumps(
            {
                "manifests": [
                    {
                        "mediaType": INDEX,
                        "digest": digest,
                        "annotations": {layout_mod.REF_NAME: "x"},
                    }
                ]
            }
        )
    )
    _, problems = layout_mod.prune(layout, "arm64")
    assert problems == [f"{digest}: no linux/arm64 image"]


# --- oras_copy's retry (the coordinator, 12-17) ------------------------------------------------


class _Oras:
    """A fake `oras cp`: fails with each given stderr in turn, then succeeds."""

    def __init__(self, *failures: str) -> None:
        self.failures = list(failures)
        self.calls = 0

    def __call__(self, argv: list[str], **_: object) -> "subprocess.CompletedProcess[str]":
        self.calls += 1
        if self.failures:
            raise subprocess.CalledProcessError(1, argv, output="", stderr=self.failures.pop(0))
        return subprocess.CompletedProcess(argv, 0, "", "")


def test_a_rate_limit_is_tried_again_then_succeeds(tmp_path: Path) -> None:
    oras = _Oras("toomanyrequests: You have reached your pull rate limit")
    waits: list[float] = []
    layout_mod.oras_copy("docker.io/x/y:1", tmp_path, "t", run=oras, sleep=waits.append)
    assert (oras.calls, waits) == (2, [10])


def test_docker_hubs_block_answering_anonymous_pulls_as_a_bad_password_is_tried_again(
    tmp_path: Path,
) -> None:
    """12-17: an anonymous pull has no password; this answer is Docker Hub's IP block."""
    oras = _Oras("Error: unauthorized: incorrect username or password")
    layout_mod.oras_copy("docker.io/x/y:1", tmp_path, "t", run=oras, sleep=lambda _: None)
    assert oras.calls == 2


def test_a_missing_manifest_fails_at_once(tmp_path: Path) -> None:
    oras = _Oras("Error: docker.io/x/y:1: not found: manifest unknown")
    with pytest.raises(subprocess.CalledProcessError):
        layout_mod.oras_copy("docker.io/x/y:1", tmp_path, "t", run=oras, sleep=lambda _: None)
    assert oras.calls == 1


def test_three_tries_at_most_then_the_error_stands(tmp_path: Path) -> None:
    oras = _Oras(*["503 Service Unavailable"] * 3)
    waits: list[float] = []
    with pytest.raises(subprocess.CalledProcessError):
        layout_mod.oras_copy("docker.io/x/y:1", tmp_path, "t", run=oras, sleep=waits.append)
    assert (oras.calls, waits) == (3, [10, 30])


def test_the_failure_is_printed_with_credentials_redacted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    oras = _Oras("Error: 401 Authorization: Bearer abc.def.ghi token=s3cr3t not found")
    with pytest.raises(subprocess.CalledProcessError):
        layout_mod.oras_copy("docker.io/x/y:1", tmp_path, "t", run=oras, sleep=lambda _: None)
    printed = capsys.readouterr().err
    assert "oras cp docker.io/x/y:1: attempt 1 of 3 failed" in printed
    assert "abc.def.ghi" not in printed
    assert "s3cr3t" not in printed
