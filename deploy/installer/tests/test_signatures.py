"""`supportx-install signatures` (WP-014c S3): ClamAV databases the customer supplies.

They are not in the bundle (item 80), so ClamAV's own signature check is the integrity check: a
file sigtool doesn't verify is refused, and one refused file loads none. No cluster: kubectl is
a fake runner that records each command.
"""

from collections.abc import Sequence
from pathlib import Path

import pytest
import supportx_install as si

OK = """File: daily.cvd
Build time: 09 Dec 2026 08:20 -0500
Version: 27845
Signatures: 2077041
Digital signature: abc
Verification OK.
"""


class FakeKubectl:
    """Answers like kubectl for the ClamAV pod.

    `bad`: files sigtool refuses; `ready`: the pod's Ready status; `tar`: whether the image has
    tar; `fail_mv`: the file whose move fails; `reload_ok`: whether clamdscan --reload works.
    """

    def __init__(
        self,
        bad: frozenset[str] = frozenset(),
        *,
        pod: str = "sx-clamav-0",
        ready: str = "True",
        tar: bool = True,
        fail_mv: str | None = None,
        reload_ok: bool = True,
    ) -> None:
        self.bad, self.pod, self.ready, self.tar = bad, pod, ready, tar
        self.fail_mv, self.reload_ok = fail_mv, reload_ok
        self.calls: list[list[str]] = []

    def __call__(self, command: Sequence[str]) -> tuple[int, str]:
        self.calls.append(list(command))
        if "get" in command:
            return 0, f"{self.pod} {self.ready}\n" if self.pod else ""
        if "tar" in command:
            return (0, "tar 1.35") if self.tar else (127, "tar: not found")
        if "sigtool" in command:
            name = command[-1].rsplit(".incoming-", 1)[-1]
            return (1, "ERROR: Verification failed\n") if name in self.bad else (0, OK)
        if "mv" in command and self.fail_mv and command[-1].endswith("/" + self.fail_mv):
            return 1, "mv: No space left on device"
        if "--reload" in command:
            return (0, "RELOADING") if self.reload_ok else (2, "connection refused")
        return 0, ""

    def moved(self) -> list[str]:
        return [c[-1] for c in self.calls if "mv" in c]

    def shell(self) -> list[str]:
        return [c[-1] for c in self.calls if "sh" in c]


def _databases(
    folder: Path, names: Sequence[str] = ("main.cvd", "daily.cvd", "bytecode.cvd")
) -> Path:
    folder.mkdir(exist_ok=True)
    for name in names:
        (folder / name).write_bytes(b"ClamAV-VDB:" + name.encode())
    return folder


def test_verified_databases_are_loaded(tmp_path: Path) -> None:
    kubectl = FakeKubectl()
    loaded, problems = si.load_signatures(_databases(tmp_path / "sigs"), "supportx", run=kubectl)
    assert problems == []
    assert [s.name for s in loaded] == ["main.cvd", "daily.cvd", "bytecode.cvd"]
    assert loaded[1].version == "27845"
    assert kubectl.moved() == [
        f"{si.CLAMAV_DIR}/{n}" for n in ("main.cvd", "daily.cvd", "bytecode.cvd")
    ]
    # Checked by ClamAV in the pod, as copied: sigtool reads the incoming copy.
    first_check = next(c for c in kubectl.calls if "sigtool" in c)
    assert first_check[-3:] == ["sigtool", "--info", f"{si.CLAMAV_DIR}/.incoming-main.cvd"]


def test_one_refused_file_loads_none_and_cleans_up(tmp_path: Path) -> None:
    kubectl = FakeKubectl(bad=frozenset({"daily.cvd"}))
    loaded, problems = si.load_signatures(_databases(tmp_path / "sigs"), "supportx", run=kubectl)
    assert loaded == []
    assert problems == ["refused: daily.cvd: ClamAV's signature check failed"]
    assert kubectl.moved() == []
    removed = [c[-1] for c in kubectl.calls if "rm" in c]
    assert removed == [
        f"{si.CLAMAV_DIR}/.incoming-{n}" for n in ("main.cvd", "daily.cvd", "bytecode.cvd")
    ]


def test_missing_or_linked_files_are_refused_before_the_cluster(tmp_path: Path) -> None:
    kubectl = FakeKubectl()
    folder = _databases(tmp_path / "sigs", ["main.cvd"])
    (folder / "daily.cvd").symlink_to(folder / "main.cvd")
    loaded, problems = si.load_signatures(folder, "supportx", run=kubectl)
    assert loaded == []
    assert problems == ["daily.cvd: not a plain file"]
    assert kubectl.calls == []
    (folder / "daily.cvd").unlink()
    assert si.load_signatures(folder, "supportx", run=kubectl)[1] == ["daily.cvd: missing"]


def test_bytecode_is_optional_and_cld_is_accepted(tmp_path: Path) -> None:
    folder = _databases(tmp_path / "sigs", ["main.cvd", "daily.cld"])
    loaded, problems = si.load_signatures(folder, "supportx", run=FakeKubectl())
    assert problems == []
    assert [s.name for s in loaded] == ["main.cvd", "daily.cld"]


def test_no_clamav_pod_is_said(tmp_path: Path) -> None:
    loaded, problems = si.load_signatures(
        _databases(tmp_path / "s"), "supportx", run=FakeKubectl(pod="")
    )
    assert loaded == []
    assert problems == ["no Ready ClamAV pod in namespace supportx (is clamav.enabled on?)"]
    _, problems = si.load_signatures(
        _databases(tmp_path / "s"), "supportx", run=FakeKubectl(ready="False")
    )
    assert problems == ["no Ready ClamAV pod in namespace supportx (is clamav.enabled on?)"]


def test_no_tar_in_the_image_copies_nothing(tmp_path: Path) -> None:
    kubectl = FakeKubectl(tar=False)
    loaded, problems = si.load_signatures(_databases(tmp_path / "s"), "supportx", run=kubectl)
    assert loaded == []
    assert problems == ["the ClamAV image has no tar, which kubectl cp needs: nothing was copied"]
    assert not [c for c in kubectl.calls if "cp" in c]


def test_files_land_on_the_signatures_volume(tmp_path: Path) -> None:
    kubectl = FakeKubectl()
    si.load_signatures(_databases(tmp_path / "s"), "supportx", run=kubectl)
    copied = [c[5] for c in kubectl.calls if c[3] == "cp"]
    assert all(target.startswith("sx-clamav-0:/var/lib/clamav/.incoming-") for target in copied)
    assert si.CLAMAV_DIR == "/var/lib/clamav"  # the StatefulSet's PVC (clamav.yaml)


def test_a_move_failing_halfway_puts_the_previous_set_back(tmp_path: Path) -> None:
    kubectl = FakeKubectl(fail_mv="daily.cvd")
    loaded, problems = si.load_signatures(_databases(tmp_path / "s"), "supportx", run=kubectl)
    assert loaded == []
    assert problems == [
        "daily.cvd: could not put in place (mv: No space left on device)",
        "the previous signatures were put back",
    ]
    restored = [c for c in kubectl.shell() if 'previous" "' in c or '.previous"; then mv' in c]
    assert len(restored) == 1  # main.cvd, the one moved before the failure
    assert f"{si.CLAMAV_DIR}/main.cvd" in restored[0]
    removed = [c[-1] for c in kubectl.calls if "rm" in c]
    assert f"{si.CLAMAV_DIR}/.incoming-bytecode.cvd" in removed


def test_clamd_is_told_to_reload_and_says_so() -> None:
    assert si.reload_clamd("supportx", run=FakeKubectl()) == "clamd: reloaded"
    said = si.reload_clamd("supportx", run=FakeKubectl(reload_ok=False))
    assert said.startswith("clamd: reload not confirmed (connection refused)")
    assert "SelfCheck" in said


@pytest.mark.parametrize("output", ["Verification failed", "File: x\nBuild time: y\n", ""])
def test_only_a_verified_signature_counts(output: str) -> None:
    assert si._sigtool_report("x.cvd", output) is None  # noqa: SLF001 - the parser itself
