"""Temporal's shard count: 8 on one node, and never changed on an existing install (POC, #898).

Temporal fixes its shard count when its database is created and refuses to start with another.
The single-node profile starts with 8 (512 kept an air-gapped install's server from answering
for 15 minutes), and the chart refuses a count that differs from the installation's own: the
value set in `temporal.bundled.liveHistoryShards`, else the running server's NUM_HISTORY_SHARDS
read by `lookup` (lane B's design). lookup reads nothing under `helm template`, so these tests set
the live count as an operator would where the chart can't read the cluster: the same comparison.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

CHART = Path(__file__).resolve().parents[2] / "deploy" / "helm" / "supportx"
BASE = (
    "--set", "publicUrl=https://x.example.com", "--set", "routing.tls.secretName=t",
    "-f", str(CHART / "values-single-node.yaml"),
)  # fmt: skip

pytestmark = pytest.mark.skipif(
    shutil.which("helm") is None or not list((CHART / "charts").glob("nats-*.tgz")),
    reason="needs Helm and the chart's dependencies (make chart-deps); run by the chart job",
)


def _render(*extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - the test's own helm call
        ["helm", "template", "supportx", str(CHART), "-n", "supportx", *BASE, *extra],  # noqa: S607
        capture_output=True, text=True, check=False,
    )  # fmt: skip


def _shards(out: str) -> str:
    line = next(x for x in out.splitlines() if "NUM_HISTORY_SHARDS" in x)
    return line.split("value:")[1].strip(" }\"'")


def test_one_node_starts_with_eight_shards() -> None:
    done = _render()
    assert done.returncode == 0, done.stderr
    assert _shards(done.stdout) == "8"


def test_a_count_that_differs_from_the_installations_is_refused() -> None:
    done = _render("--set", "temporal.bundled.liveHistoryShards=512")
    assert done.returncode != 0
    assert "created with 512 shards" in done.stderr
    assert "Keep historyShards: 512" in done.stderr


def test_the_same_count_or_an_acknowledged_wipe_passes() -> None:
    assert _render("--set", "temporal.bundled.liveHistoryShards=8").returncode == 0
    wiped = _render(
        "--set", "temporal.bundled.liveHistoryShards=512",
        "--set", "temporal.bundled.reshardAcknowledged=true",
    )  # fmt: skip
    assert wiped.returncode == 0, wiped.stderr
    assert _shards(wiped.stdout) == "8"


def test_staging_keeps_its_own_count() -> None:
    done = _render("-f", str(CHART / "values-staging.yaml"))
    assert done.returncode == 0, done.stderr
    assert _shards(done.stdout) == "4"
