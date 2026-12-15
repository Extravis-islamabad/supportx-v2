"""A mirror (images.registry) replaces each image's source registry, never keeps it as a path.

#926 lets a bundle's images come from a registry with a port (localhost:5000). Under a customer's
mirror the chart must then render `<mirror>/supportx-onprem-web`, not
`<mirror>/localhost:5000/supportx-onprem-web`, which no registry serves (lane C's review). The
first segment is a registry when it has a dot or a port, or is localhost: Docker's own rule.
"""

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

CHART = Path(__file__).resolve().parents[2] / "deploy" / "helm" / "supportx"
MIRROR = "mirror.customer.local:8443/sx"
DIGEST = "sha256:" + "a" * 64
BASE = (
    "-f", str(CHART / "values-single-node.yaml"),
    "--set", "publicUrl=https://supportx.example.com",
    "--set", "routing.hostnames={supportx.example.com}",
    "--set", "routing.gateway.tlsSecret=supportx-tls",
    "--set", f"images.registry={MIRROR}",
    "--set", f"global.imageRegistry={MIRROR}",
    "--set", f"global.image.registry={MIRROR}",
)  # fmt: skip

pytestmark = pytest.mark.skipif(
    shutil.which("helm") is None or not list((CHART / "charts").glob("nats-*.tgz")),
    reason="needs Helm and the chart's dependencies (make chart-deps); run by the chart job",
)


def _images(source: str) -> set[str]:
    """Every container image of the render, with the web image coming from `source`."""
    args = [*BASE, "--set", f"images.web.repository={source}/supportx-onprem-web",
            "--set", f"images.web.digest={DIGEST}"]  # fmt: skip
    rendered = subprocess.run(  # noqa: S603 - the test's own helm call
        ["helm", "template", "supportx", str(CHART), "-n", "supportx", "--skip-tests", *args],  # noqa: S607
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    found: set[str] = set()
    for doc in yaml.safe_load_all(rendered):
        spec = (doc or {}).get("spec", {})
        pod = spec.get("template", {}).get("spec", spec.get("jobTemplate", {}).get("spec", {})
                                           .get("template", {}).get("spec", {}))  # fmt: skip
        for key in ("containers", "initContainers"):
            found |= {c["image"] for c in (pod or {}).get(key, []) if "image" in c}
    return found


@pytest.mark.parametrize(
    "source", ["localhost:5000", "localhost", "10.0.0.5:30500", "registry.example.com/team"]
)
def test_the_mirror_replaces_a_source_registry(source: str) -> None:
    images = _images(source)
    # Only the registry goes: a path after it stays (team/supportx-onprem-web), as before.
    path = source.partition("/")[2]
    web = "/".join(filter(None, (MIRROR, path, "supportx-onprem-web")))
    assert f"{web}@{DIGEST}" in images, sorted(images)
    registry = source.partition("/")[0]
    assert not [i for i in images if f"/{registry}/" in i], "the source registry kept as a path"


def test_every_image_comes_from_the_mirror() -> None:
    images = _images("localhost:5000")
    assert images
    assert all(image.startswith(f"{MIRROR}/") for image in images), sorted(images)
