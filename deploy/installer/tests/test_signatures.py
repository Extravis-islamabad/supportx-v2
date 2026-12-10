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
    """Answers like kubectl for the ClamAV pods.

    `bad`: files sigtool refuses; `pods`: the pods, their Ready status, and "no" third when
    their freshclam container is not running; `tar`: whether the image
    has tar; `fail_mv`: the file whose move into place fails; `fail_aside`: the file that cannot
    be set aside; `reload_ok`: whether clamdscan --reload works; `only`: the one pod those
    failures happen in (every pod when None).
    """

    def __init__(
        self,
        bad: frozenset[str] = frozenset(),
        *,
        pods: tuple[tuple[str, ...], ...] = (("sx-clamav-0", "True"),),
        tar: bool = True,
        fail_mv: str | None = None,
        fail_aside: str | None = None,
        reload_ok: bool = True,
        only: str | None = None,
    ) -> None:
        self.bad, self.pods, self.tar, self.only = bad, pods, tar, only
        self.fail_mv, self.fail_aside, self.reload_ok = fail_mv, fail_aside, reload_ok
        self.calls: list[list[str]] = []

    def __call__(self, command: Sequence[str]) -> tuple[int, str]:  # noqa: PLR0911 - one answer per command
        self.calls.append(list(command))
        here = self.only is None or self.only in command
        if "get" in command:
            # name, Ready, and when freshclam started (empty: not running, e.g. crash-looping)
            return 0, "".join(
                f"{pod[0]} {pod[1]} {'' if pod[2:3] == ('no',) else '2026-12-10T00:00:00Z'}\n"
                for pod in self.pods
            )
        if "tar" in command:
            return (0, "tar 1.35") if self.tar or not here else (127, "tar: not found")
        if "sigtool" in command:
            name = command[-1].rsplit(".incoming-", 1)[-1]
            refused = name in self.bad and here
            return (1, "ERROR: Verification failed\n") if refused else (0, OK)
        aside = self.fail_aside and f'/{self.fail_aside}.previous"' in command[-1]
        if "sh" in command and aside and here and command[-1].startswith("[ ! -e"):
            return 1, "mv: read-only file system"
        failing = self.fail_mv and command[-1].endswith("/" + self.fail_mv)
        if "mv" in command and failing and here:
            return 1, "mv: No space left on device"
        if "--reload" in command:
            return (0, "RELOADING") if self.reload_ok else (2, "connection refused")
        return 0, ""

    def moved(self) -> list[str]:
        return [c[-1] for c in self.calls if "mv" in c]

    def shell(self) -> list[str]:
        return [c[-1] for c in self.calls if "sh" in c]

    def in_pod(self, pod: str) -> list[list[str]]:
        return [c for c in self.calls if pod in c]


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
    assert problems == [
        "sx-clamav-0: refused: daily.cvd: ClamAV's signature check failed",
        "nothing was loaded on any pod",
    ]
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
        _databases(tmp_path / "s"), "supportx", run=FakeKubectl(pods=())
    )
    assert loaded == []
    assert problems == ["no running ClamAV pod in namespace supportx (is clamav.enabled on?)"]
    # Lane B: a crash-looping pod (its phase may still read Running) is never chosen.
    _, problems = si.load_signatures(
        _databases(tmp_path / "s"),
        "supportx",
        run=FakeKubectl(pods=(("sx-clamav-0", "False", "no"),)),
    )
    assert problems == ["no running ClamAV pod in namespace supportx (is clamav.enabled on?)"]


def test_a_first_load_into_a_waiting_pod(tmp_path: Path) -> None:
    """An empty volume, then a running not-Ready pod (clamd waiting), then `signatures` loads,
    and clamd starts on them by itself: said so, never as a failed reload (the coordinator,
    lane B; airgap run 48452632938)."""
    kubectl = FakeKubectl(pods=(("sx-clamav-0", "False"),))
    loaded, problems = si.load_signatures(_databases(tmp_path / "s"), "supportx", run=kubectl)
    assert problems == []
    assert [s.name for s in loaded] == ["main.cvd", "daily.cvd", "bytecode.cvd"]
    assert si.reload_clamd("supportx", run=kubectl) == "clamd: clamd starts with the new files"
    assert not [c for c in kubectl.calls if "--reload" in c]  # nothing to reload yet


def test_no_tar_in_the_image_copies_nothing(tmp_path: Path) -> None:
    kubectl = FakeKubectl(tar=False)
    loaded, problems = si.load_signatures(_databases(tmp_path / "s"), "supportx", run=kubectl)
    assert loaded == []
    assert problems == [
        "sx-clamav-0: the ClamAV image has no tar, which kubectl cp needs",
        "nothing was loaded on any pod",
    ]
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
        "sx-clamav-0: daily.cvd: could not put in place (mv: No space left on device)",
        "sx-clamav-0: the previous signatures were put back",
        "nothing was loaded on any pod",
    ]
    back = 'mv -f "/var/lib/clamav/main.cvd.previous" "/var/lib/clamav/main.cvd"'
    assert any(back in c for c in kubectl.shell())  # main.cvd, already moved, goes back
    removed = [c[-1] for c in kubectl.calls if "rm" in c]
    assert f"{si.CLAMAV_DIR}/.incoming-bytecode.cvd" in removed


def test_the_other_form_of_a_database_is_set_aside_too(tmp_path: Path) -> None:
    """Lane B: clamd refuses daily.cvd beside daily.cld, so loading one moves the other aside."""
    kubectl = FakeKubectl()
    si.load_signatures(_databases(tmp_path / "s"), "supportx", run=kubectl)
    aside = [c for c in kubectl.shell() if c.startswith("[ ! -e") and ".previous" in c]
    assert any('/var/lib/clamav/daily.cld" ]' in c for c in aside)
    assert any('/var/lib/clamav/main.cld" ]' in c for c in aside)
    # On success the set-aside copies are removed, so only one form remains.
    removed = [c[-1] for c in kubectl.calls if "rm" in c]
    assert f"{si.CLAMAV_DIR}/daily.cld.previous" in removed


def test_a_failed_backup_changes_nothing(tmp_path: Path) -> None:
    """Lane B: a failed backup then a failed move lost main; now nothing moves at all."""
    kubectl = FakeKubectl(fail_aside="daily.cvd")
    loaded, problems = si.load_signatures(_databases(tmp_path / "s"), "supportx", run=kubectl)
    assert loaded == []
    aside = "sx-clamav-0: daily.cvd: could not set the current file aside"
    assert problems == [
        f"{aside} (mv: read-only file system); nothing was changed",
        "nothing was loaded on any pod",
    ]
    assert not [c for c in kubectl.calls if c[-3:-1] == ["mv", "-f"] and ".incoming-" in c[-2]]


def test_every_ready_pod_is_loaded(tmp_path: Path) -> None:
    """Lane B: HA runs two ClamAV pods, each with its own volume."""
    kubectl = FakeKubectl(pods=(("sx-clamav-0", "True"), ("sx-clamav-1", "True")))
    loaded, problems = si.load_signatures(_databases(tmp_path / "s"), "supportx", run=kubectl)
    assert problems == []
    assert len(loaded) == 3
    for pod in ("sx-clamav-0", "sx-clamav-1"):
        assert any("sigtool" in c for c in kubectl.in_pod(pod))
        assert any(c[-3:-1] == ["mv", "-f"] or "mv" in c for c in kubectl.in_pod(pod))


TWO = (("sx-clamav-0", "True"), ("sx-clamav-1", "True"))


def test_a_problem_on_the_second_pod_loads_none_and_cleans_both(tmp_path: Path) -> None:
    """Lane B (HA): every pod is checked before any swaps; pod 1 never moves alone."""
    for kubectl in (
        FakeKubectl(pods=TWO, bad=frozenset({"daily.cvd"}), only="sx-clamav-1"),
        FakeKubectl(pods=TWO, tar=False, only="sx-clamav-1"),
    ):
        loaded, problems = si.load_signatures(_databases(tmp_path / "s"), "supportx", run=kubectl)
        assert loaded == []
        assert problems[0].startswith("sx-clamav-1: ")
        assert problems[-1] == "nothing was loaded on any pod"
        assert kubectl.moved() == []  # no pod swapped
        removed = [c[-1] for c in kubectl.in_pod("sx-clamav-0") if "rm" in c]
        assert f"{si.CLAMAV_DIR}/.incoming-main.cvd" in removed  # pod 0's copies cleaned


def test_a_swap_failing_on_the_second_pod_names_the_pods_and_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lane B (HA): the pods differ then, so say which loaded and exit non-zero."""
    kubectl = FakeKubectl(pods=TWO, fail_mv="daily.cvd", only="sx-clamav-1")
    loaded, problems = si.load_signatures(_databases(tmp_path / "s"), "supportx", run=kubectl)
    assert [s.name for s in loaded] == ["main.cvd", "daily.cvd", "bytecode.cvd"]
    assert problems == [
        "sx-clamav-1: daily.cvd: could not put in place (mv: No space left on device)",
        "sx-clamav-1: the previous signatures were put back",
        "loaded on: sx-clamav-0",
        "the pods now hold different signatures: run this again once fixed",
    ]
    assert any("mv" in c and ".incoming-" in c[-2] for c in kubectl.in_pod("sx-clamav-0"))
    again = FakeKubectl(pods=TWO, fail_mv="daily.cvd", only="sx-clamav-1")
    monkeypatch.setattr(si, "_runner", lambda *_a, **_k: again)
    assert si.main(["signatures", "--dir", str(tmp_path / "s")]) == 1  # the command fails


def test_clamd_is_told_to_reload_and_says_so() -> None:
    assert si.reload_clamd("supportx", run=FakeKubectl()) == "clamd: reloaded"
    said = si.reload_clamd("supportx", run=FakeKubectl(reload_ok=False))
    assert said.startswith("clamd: sx-clamav-0: not confirmed (connection refused)")
    assert "SelfCheck" in said


@pytest.mark.parametrize("output", ["Verification failed", "File: x\nBuild time: y\n", ""])
def test_only_a_verified_signature_counts(output: str) -> None:
    assert si._sigtool_report("x.cvd", output) is None  # noqa: SLF001 - the parser itself
