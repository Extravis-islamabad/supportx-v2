"""ClamAV starts without signatures and waits for them (airgap run 48452632938; the coordinator).

An air-gapped site has no signatures until `supportx-install signatures` loads them, and the
installer loads into a running pod. So the init container never fails, clamd's container waits
for the main and daily databases before starting clamd, its liveness probe never restarts a
waiting container, and it is Ready only once clamd answers PING. The rendered shell is run here
against a scratch folder (a fake clamdscan), so the behaviour is tested, not only its text.
"""

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest
import yaml

CHART = Path(__file__).resolve().parents[2] / "deploy" / "helm" / "supportx"
BASE = (
    "--set", "publicUrl=https://x.example.com", "--set", "routing.tls.secretName=t",
)  # fmt: skip
DB = "/var/lib/clamav"

pytestmark = pytest.mark.skipif(
    shutil.which("helm") is None or not list((CHART / "charts").glob("nats-*.tgz")),
    reason="needs Helm and the chart's dependencies (make chart-deps); run by the chart job",
)


ROOT = CHART.parents[2]


def _rendered() -> list[dict]:  # type: ignore[type-arg]  # rendered manifests, YAML
    rendered = subprocess.run(  # noqa: S603 - the test's own helm call
        ["helm", "template", "supportx", str(CHART), "-n", "supportx", *BASE],  # noqa: S607
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    return [doc for doc in yaml.safe_load_all(rendered) if doc]


def _clamav() -> dict:  # type: ignore[type-arg]  # a rendered manifest, YAML
    for doc in _rendered():
        if doc.get("kind") == "StatefulSet" and doc["metadata"]["name"].endswith("clamav"):
            return doc["spec"]["template"]["spec"]  # type: ignore[no-any-return]
    pytest.fail("no ClamAV StatefulSet rendered")


STARTED = "/tmp/clamd-started"  # noqa: S108 - the pod's own emptyDir path, swapped in tests


def _run(script: str, folder: Path, ping: int) -> int:
    """The rendered shell, on `folder` instead of the volume, with clamdscan answering `ping`."""
    bin_dir = folder / "bin"
    bin_dir.mkdir(exist_ok=True)
    for name, body in (("clamdscan", f"exit {ping}"), ("clamd", "echo clamd-started"),
                       ("sleep", "exit 0")):  # fmt: skip
        tool = bin_dir / name
        tool.write_text(f"#!/bin/sh\n{body}\n")
        tool.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    script = script.replace(DB, str(folder / "db")).replace(STARTED, str(folder / "started"))
    return subprocess.run(  # noqa: S603 - the chart's own shell, on a scratch folder
        ["/bin/sh", "-c", script],
        env=env, capture_output=True, text=True, check=False, timeout=10,
    ).returncode  # fmt: skip


def test_the_init_container_never_fails_without_a_mirror(tmp_path: Path) -> None:
    init = next(c for c in _clamav()["initContainers"] if c["name"] == "signatures")
    (tmp_path / "db").mkdir()
    # freshclam cannot reach a mirror (air-gapped): the init container still succeeds.
    script = init["args"][0].replace("freshclam ", "false ", 1)
    assert _run(script, tmp_path, ping=1) == 0


def test_clamd_waits_for_both_databases_then_starts(tmp_path: Path) -> None:
    clamd = next(c for c in _clamav()["containers"] if c["name"] == "clamd")
    script = clamd["args"][0]
    assert "main.c?d" in script  # both, as the installer checks
    assert "daily.c?d" in script
    assert "supportx-install signatures" in script  # says what to run while it waits
    assert script.rstrip().endswith(
        "exec clamd --foreground --config-file=/etc/clamav-sx/clamd.conf"
    )
    (tmp_path / "db").mkdir()
    (tmp_path / "db" / "main.cvd").write_text("x")
    (tmp_path / "db" / "daily.cld").write_text("x")
    assert _run(script, tmp_path, ping=1) == 0  # both there: clamd starts at once
    assert (tmp_path / "started").read_text().strip().isdigit()  # its start, for the liveness grace


def test_a_waiting_clamd_is_alive_but_not_ready(tmp_path: Path) -> None:
    clamd = next(c for c in _clamav()["containers"] if c["name"] == "clamd")
    assert "startupProbe" not in clamd  # a start timeout would kill the wait
    alive = clamd["livenessProbe"]["exec"]["command"][-1]
    ready = clamd["readinessProbe"]["exec"]["command"]
    assert ready[0] == "clamdscan"  # Ready only when clamd answers
    assert "--ping" in ready
    (tmp_path / "db").mkdir()
    # Empty volume: alive (nothing to restart for), whatever clamd would say.
    assert _run(alive, tmp_path, ping=1) == 0
    (tmp_path / "db" / "main.cvd").write_text("x")
    assert _run(alive, tmp_path, ping=1) == 0  # only one of the two: still waiting
    # Both loaded: alive is clamd answering.
    (tmp_path / "db" / "daily.cvd").write_text("x")
    assert _run(alive, tmp_path, ping=0) == 0
    assert _run(alive, tmp_path, ping=1) != 0


def test_a_loading_clamd_is_alive_for_twenty_minutes(tmp_path: Path) -> None:
    # Run 48480944391: loading took over five minutes on a busy node, and the liveness probe
    # killed clamd mid-load again and again. Alive for 20 minutes from its start, then it must
    # answer.
    clamd = next(c for c in _clamav()["containers"] if c["name"] == "clamd")
    alive = clamd["livenessProbe"]["exec"]["command"][-1]
    (tmp_path / "db").mkdir()
    (tmp_path / "db" / "main.cvd").write_text("x")
    (tmp_path / "db" / "daily.cvd").write_text("x")
    now = int(time.time())
    (tmp_path / "started").write_text(f"{now - 60}\n")  # started a minute ago, still loading
    assert _run(alive, tmp_path, ping=1) == 0
    (tmp_path / "started").write_text(f"{now - 1300}\n")  # past the grace: must answer
    assert _run(alive, tmp_path, ping=1) != 0
    assert _run(alive, tmp_path, ping=0) == 0


def test_every_clamdscan_call_names_the_address_clamd_listens_on() -> None:
    """Run 48540408023: clamd listened on 0.0.0.0 and [::] at 3310, yet clamdscan given no
    TCPAddr could not connect from its own container, so ClamAV was never Ready. The probes and
    the installer use a client config naming 127.0.0.1; clamd keeps listening on every address
    (the consumers reach it through the Service)."""
    rendered = _rendered()
    config = next(
        d for d in rendered if d["kind"] == "ConfigMap" and "clamdscan.conf" in d.get("data", {})
    )
    assert "TCPAddr 127.0.0.1" in config["data"]["clamdscan.conf"]
    assert "TCPAddr" not in config["data"]["clamd.conf"]  # clamd: every address
    clamd = next(c for c in _clamav()["containers"] if c["name"] == "clamd")
    probes = " ".join(
        [*clamd["readinessProbe"]["exec"]["command"], *clamd["livenessProbe"]["exec"]["command"]]
    )
    assert probes.count("--config-file=/etc/clamav-sx/clamdscan.conf") == 2
    assert "clamav-sx/clamd.conf" not in probes
    installer = (ROOT / "deploy/installer/supportx_install.py").read_text()
    assert "--config-file=/etc/clamav-sx/clamdscan.conf" in installer
    assert '"--config-file=/etc/clamav-sx/clamd.conf"' not in installer
