"""The release workflow's small scripts (WP-014c S2): inputs, chart image values, licence core."""

import hashlib
import importlib.util
import json
import zipfile
from datetime import date
from pathlib import Path
from types import ModuleType

import pytest

RELEASE = Path(__file__).resolve().parents[2] / "release"
DIGEST = "sha256:" + "a" * 64
REGISTRY = "ghcr.io/extravis-islamabad"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, RELEASE / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


release_inputs = _load("release_inputs")
image_values = _load("image_values")
install_licence_core = _load("install_licence_core")


def test_good_inputs_pass_and_an_empty_date_is_today() -> None:
    assert release_inputs.outputs("1.2.3", "", today=date(2026, 12, 9)) == {
        "version": "1.2.3",
        "release_date": "2026-12-09",
    }
    assert release_inputs.outputs("0.10.0", "2026-12-01")["release_date"] == "2026-12-01"


@pytest.mark.parametrize(
    ("version", "day"),
    [
        ("1.2", ""),
        ("v1.2.3", ""),
        ("1.2.3-rc1", ""),
        ("01.2.3", ""),
        ("1.2.3\nx=y", ""),
        ("1.2.3", "2026-02-30"),
        ("1.2.3", "09-12-2026"),
        ("1.2.3", "2026-12-09\nversion=9.9.9"),
    ],
)
def test_bad_inputs_fail(version: str, day: str) -> None:
    with pytest.raises(SystemExit):
        release_inputs.outputs(version, day)


def _refs() -> list[str]:
    return [f"{REGISTRY}/supportx-onprem-{name}@{DIGEST}" for name in ("backend", "worker", "web")]


def test_image_values_pin_each_image_by_digest() -> None:
    found = image_values.values(_refs())
    assert found["images"]["worker"] == {
        "repository": f"{REGISTRY}/supportx-onprem-worker",
        "digest": DIGEST,
    }
    assert json.loads(json.dumps(found)) == found


@pytest.mark.parametrize(
    "registry", ["localhost:5000", "mirror.example.com:443/team/sx", "10.0.0.5:30500"]
)
def test_image_values_take_a_registry_with_a_port(registry: str) -> None:
    # Lane A's trial 6: a local registry on another port was refused.
    refs = [f"{registry}/supportx-onprem-{name}@{DIGEST}" for name in ("backend", "worker", "web")]
    found = image_values.values(refs)
    assert found["images"]["web"]["repository"] == f"{registry}/supportx-onprem-web"


@pytest.mark.parametrize(
    "web",
    [
        f"localhost:5000:1/supportx-onprem-web@{DIGEST}",
        f"localhost/path:5000/supportx-onprem-web@{DIGEST}",
        f"localhost:/supportx-onprem-web@{DIGEST}",
    ],
    ids=["two ports", "a port in the path", "an empty port"],
)
def test_image_values_refuse_a_port_anywhere_else(web: str) -> None:
    with pytest.raises(SystemExit):
        image_values.values([*_refs()[:2], web])


@pytest.mark.parametrize(
    "lines",
    [
        _refs()[:2],
        [*_refs(), _refs()[0]],
        [*_refs()[:2], f"{REGISTRY}/supportx-onprem-web:1.0.0"],
        [*_refs()[:2], f"{REGISTRY}/other@{DIGEST}"],
    ],
)
def test_image_values_refuse_a_wrong_list(lines: list[str]) -> None:
    with pytest.raises(SystemExit):
        image_values.values(lines)


def _wheel(where: Path, name: str, members: dict[str, bytes]) -> Path:
    where.mkdir(parents=True, exist_ok=True)
    path = where / name
    with zipfile.ZipFile(path, "w") as archive:
        for member, data in members.items():
            archive.writestr(member, data)
    return path


def _lock(where: Path, wheel: Path) -> Path:
    lock = where / "licence-core.lock"
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    lock.write_text(f'version = "0.1.0"\n\n[wheels]\n"{wheel.name}" = "{digest}"\n')
    return lock


NAME = "supportx_licence-0.1.0-cp312-abi3-manylinux_2_28_x86_64.whl"


def test_no_wheel_installs_nothing(tmp_path: Path) -> None:
    site = tmp_path / "site"
    site.mkdir()
    lock = tmp_path / "licence-core.lock"
    lock.write_text('[wheels]\n"x.whl" = "00"\n')
    line = install_licence_core.install(tmp_path / "empty", lock, site)
    assert "none in this build" in line
    assert not any(site.iterdir())


def test_the_pinned_wheel_is_unpacked(tmp_path: Path) -> None:
    wheel = _wheel(tmp_path / "w", NAME, {"supportx_licence/__init__.py": b"X = 1\n"})
    site = tmp_path / "site"
    site.mkdir()
    line = install_licence_core.install(wheel.parent, _lock(tmp_path, wheel), site)
    assert "installed" in line
    assert (site / "supportx_licence" / "__init__.py").read_bytes() == b"X = 1\n"


def test_a_wheel_with_another_hash_is_refused(tmp_path: Path) -> None:
    wheel = _wheel(tmp_path / "w", NAME, {"supportx_licence/__init__.py": b"X = 1\n"})
    lock = _lock(tmp_path, wheel)
    _wheel(tmp_path / "w", NAME, {"supportx_licence/__init__.py": b"X = 2\n"})
    with pytest.raises(SystemExit, match="not the pinned wheel"):
        install_licence_core.install(wheel.parent, lock, tmp_path)


def test_an_unpinned_wheel_name_is_refused(tmp_path: Path) -> None:
    wheel = _wheel(tmp_path / "w", NAME, {"a.py": b""})
    lock = _lock(tmp_path, wheel)
    wheel.rename(wheel.with_name("supportx_licence-9.9.9-cp312-abi3-manylinux_2_28_x86_64.whl"))
    with pytest.raises(SystemExit, match="not the pinned wheel"):
        install_licence_core.install(wheel.parent, lock, tmp_path)


def test_two_wheels_are_refused(tmp_path: Path) -> None:
    _wheel(tmp_path / "w", NAME, {"a.py": b""})
    _wheel(tmp_path / "w", "other.whl", {"a.py": b""})
    with pytest.raises(SystemExit, match="expected one wheel"):
        install_licence_core.install(tmp_path / "w", tmp_path / "missing.lock", tmp_path)


@pytest.mark.parametrize("member", ["../escape.py", "/abs.py", "a/../../b.py"])
def test_a_wheel_reaching_outside_site_packages_is_refused(tmp_path: Path, member: str) -> None:
    wheel = _wheel(tmp_path / "w", NAME, {member: b""})
    site = tmp_path / "site"
    site.mkdir()
    with pytest.raises(SystemExit, match="unsafe path"):
        install_licence_core.install(wheel.parent, _lock(tmp_path, wheel), site)
    assert not any(site.iterdir())
