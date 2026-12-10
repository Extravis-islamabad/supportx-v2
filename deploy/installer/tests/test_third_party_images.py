"""The offline bundle's third-party list and locks (WP-014c S3a), no network and no helm."""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

RELEASE = Path(__file__).resolve().parents[2] / "release"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, RELEASE / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # its dataclass resolves the module by name
    spec.loader.exec_module(module)
    return module


tpi = _load("third_party_images")

D1 = "sha256:" + "1" * 64
D2 = "sha256:" + "2" * 64


def _lock() -> dict:  # type: ignore[type-arg]  # JSON
    return {
        "prereqs": [{"name": "op", "sha256": "a" * 64}],
        "images": [
            {"ref": "docker.io/library/nats:2.15.1", "digest": D1, "source": "chart"},
            {"ref": "quay.io/x/op:v1", "digest": D2, "source": "op"},
        ],
    }


def test_references_are_normalised() -> None:
    assert tpi.parse("nats@" + D1) == tpi.Image("docker.io/library/nats", None, D1)
    assert tpi.parse("valkey/valkey:9.1.2@" + D1).ref == "docker.io/valkey/valkey:9.1.2"
    assert tpi.parse("localhost:5000/a/b:1").name == "localhost:5000/a/b"
    assert tpi.parse("ghcr.io/o/i:t").tag == "t"


def test_images_are_found_in_every_rendered_form() -> None:
    text = "\n".join([
        '        image: "quay.io/k/k:1@' + D1 + '"',
        "  imageName: ghcr.io/cnpg/postgresql:16@" + D2,
        "        - name: OPERATOR_IMAGE_NAME",
        '          value: "ghcr.io/cnpg/op:1"',
        '  SIDECAR_IMAGE: "ghcr.io/cnpg/side:2"',
        "        imagePullPolicy: IfNotPresent",
        "        image:",
    ])  # fmt: skip
    assert tpi.images_in(text) == {
        "quay.io/k/k:1@" + D1,
        "ghcr.io/cnpg/postgresql:16@" + D2,
        "ghcr.io/cnpg/op:1",
        "ghcr.io/cnpg/side:2",
    }


def test_deployments_are_named() -> None:
    text = "kind: Deployment\nmetadata:\n  name: a\n---\nkind: Service\nmetadata:\n  name: b\n"
    assert tpi.deployments_in(text) == {"a"}


def test_a_rendered_image_must_be_in_the_lock_by_its_digest() -> None:
    lock = _lock()
    assert tpi.image_problems(["nats@" + D1, "ghcr.io/e/supportx-backend:1"], lock, "chart") == []
    assert tpi.image_problems(["nats:2.15.1"], lock, "chart") == [
        "nats:2.15.1: not pinned by digest"
    ]
    assert tpi.image_problems(["nats@" + D2], lock, "chart") == [f"nats@{D2}: the lock pins {D1}"]
    problems = tpi.image_problems(["nats@" + D1, "quay.io/new/one@" + D1], lock, "chart")
    assert problems == [f"quay.io/new/one@{D1}: not in third-party.lock.json (chart)"]


def test_a_lock_entry_nothing_renders_is_stale() -> None:
    assert tpi.image_problems([], _lock(), "op") == [
        "quay.io/x/op:v1: in the lock but rendered by nothing (op)"
    ]


def test_the_committed_lock_keeps_its_rules() -> None:
    lock = tpi.load()
    assert tpi.lock_problems(lock) == []
    assert [p["name"] for p in lock["prereqs"]] == [
        "cloudnative-pg",
        "cert-manager",
        "plugin-barman-cloud",
    ]  # lane B's order: the operator, the plugin's certificates, then the plugin
    index = tpi.prereqs_index(lock)
    assert {"name", "version", "namespace", "release", "chart", "values", "wait"} == set(index[0])


def test_a_bad_lock_entry_is_named() -> None:
    lock = _lock()
    lock["images"].append({"ref": "nats@" + D1, "digest": "sha1:x", "source": "nowhere"})
    problems = tpi.lock_problems(lock)
    assert any("full name and tag" in p for p in problems)
    assert any("is not sha256" in p for p in problems)
    assert any("unknown source" in p for p in problems)


@pytest.mark.parametrize("arch", ["amd64", "arm64"])
def test_k3s_files_must_match_their_pins(tmp_path: Path, arch: str) -> None:
    files = {"k3s": b"binary", "air.tar.zst": b"images", "install.sh": b"script"}
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
    pin = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    lock = {"k3s": {"install_sh": {"sha256": pin["install.sh"]}, "arch": {arch: {
        "binary": {"name": "k3s", "sha256": pin["k3s"]},
        "airgap": {"name": "air.tar.zst", "sha256": pin["air.tar.zst"]},
    }}}}  # fmt: skip
    assert tpi.k3s_problems(tmp_path, arch, lock) == []
    (tmp_path / "k3s").write_bytes(b"tampered")
    assert tpi.k3s_problems(tmp_path, arch, lock) == ["k3s: k3s does not match its pin"]
    (tmp_path / "install.sh").unlink()
    assert "k3s: install.sh is missing" in tpi.k3s_problems(tmp_path, arch, lock)
    assert tpi.k3s_problems(tmp_path, "riscv64", lock) == ["k3s: no pins for riscv64"]


def test_the_lock_pins_both_architectures() -> None:
    lock = json.loads(tpi.LOCK.read_text(encoding="utf-8"))
    assert set(lock["k3s"]["arch"]) == {"amd64", "arm64"}


def test_the_pgbouncer_pin_follows_the_cnpg_operator() -> None:
    """The pooler's image is pinned to the CloudNativePG operator's own default (#869): an
    operator bump may change that default, so this trips until the pin is read again (lane B).
    When it fails: look up the new operator's default PgBouncer image, update images.pgbouncer
    in values.yaml and its lock entry, then the pair below."""
    lock = tpi.load()
    cnpg = next(p for p in lock["prereqs"] if p["name"] == "cloudnative-pg")
    operator = cnpg["values"]["image"]["tag"].split("@")[0]
    pgbouncer = next(
        i["ref"] for i in lock["images"] if i["ref"].startswith("ghcr.io/cloudnative-pg/pgbouncer:")
    )
    assert (operator, pgbouncer.rsplit(":", 1)[1]) == ("1.30.1", "1.25.2")
