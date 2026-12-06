"""Build the offline bundle's `ai/` folder: the local model weights, pinned (AI-005, D-197).

Run on a connected build machine (`make ai-bundle`; `--gpu` adds the GPU model). The file list
comes from the chart itself: the rendered `weights` init containers name each model's repo,
revision, files and sha256, the very pins they verify at start, so the bundle cannot drift from
what an installation checks. Each file is downloaded from the mirror, its sha256 checked (any
mismatch refuses the whole bundle), and laid out as the mirror lays it out:

    <out>/ai/<repo>/resolve/<revision>/<path>
    <out>/ai/manifest.json      {"format": 1, "models": [{name, role, repo, revision, files}]}

`size` is exact: the installer's pre-flight checks free space with it. The installer (WP-014c,
lane B) signs the bundle, manifest included, and places `ai/` on the volume the chart's
`ai.weights.bundle.claimName` names (docs/deployment.md § Local AI models offline).
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import httpx

FORMAT = 1
ROLES = {"llm-cpu": "chat", "llm-gpu": "chat", "llm-embed": "embeddings"}
_DOCUMENT = re.compile(r"^---\s*$", re.MULTILINE)
_NAME = re.compile(
    r"^  name: (?P<release>[a-z0-9-]+?)-(?P<component>llm-(?:cpu|embed|gpu))$", re.MULTILINE
)
_SOURCE = re.compile(r'src="/bundle/ai/(?P<repo>[^"]+)/resolve/(?P<revision>[0-9a-f]{40})/\$path"')
_FETCH = re.compile(r'^\s*fetch "(?P<path>[^"]+)" "(?P<sha256>[0-9a-f]{64})"\s*$', re.MULTILINE)
# The server's model name: llama.cpp's --alias, vLLM's --served-model-name.
_ALIAS = re.compile(r"^\s*- --(?:alias|served-model-name)\n\s*- (?P<name>\S+)$", re.MULTILINE)
CHUNK = 1 << 20


class BundleError(RuntimeError):
    """The bundle cannot be built as pinned: nothing half-built is kept as a bundle.

    Its message says what failed, for the build log (TRY003: one class, many plain reasons).
    """


@dataclass(frozen=True)
class PinnedFile:
    """One weight file the chart verifies: its path in the model repo and its sha256."""

    path: str
    sha256: str


@dataclass
class PinnedModel:
    """A model server's pins: its name, role, repo, revision and files."""

    name: str
    role: str
    repo: str
    revision: str
    files: list[PinnedFile] = field(default_factory=list)


def pinned_models(rendered: str) -> list[PinnedModel]:
    """Every model server's pins, read from the chart's rendered Deployments."""
    models: list[PinnedModel] = []
    for document in _DOCUMENT.split(rendered):
        if "kind: Deployment" not in document:
            continue
        named = _NAME.search(document)
        source = _SOURCE.search(document)
        if named is None or source is None:
            continue
        alias = _ALIAS.search(document)
        files = [PinnedFile(m["path"], m["sha256"]) for m in _FETCH.finditer(document)]
        if not files:
            msg = f"{named['component']}: the chart pins no file"
            raise BundleError(msg)
        models.append(
            PinnedModel(
                name=alias["name"] if alias else named["component"],
                role=ROLES[named["component"]],
                repo=source["repo"],
                revision=source["revision"],
                files=files,
            )
        )
    if not models:
        msg = "the chart rendered no model server: is ai.local.enabled set?"
        raise BundleError(msg)
    return models


def _safe(part: str) -> str:
    """A repo or file path as a relative path inside the bundle, never outside it."""
    path = Path(part)
    if path.is_absolute() or ".." in path.parts:
        msg = f"unsafe path in the chart's pins: {part}"
        raise BundleError(msg)
    return part


def download(
    client: httpx.Client, mirror: str, model: PinnedModel, pinned: PinnedFile, target: Path
) -> int:
    """One pinned file into `target`, its sha256 checked; returns its size in bytes."""
    url = f"{mirror.rstrip('/')}/{model.repo}/resolve/{model.revision}/{pinned.path}"
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    digest = hashlib.sha256()
    size = 0
    with client.stream("GET", url, follow_redirects=True) as response:
        if response.status_code != httpx.codes.OK:
            msg = f"{url}: HTTP {response.status_code}"
            raise BundleError(msg)
        with partial.open("wb") as out:
            for chunk in response.iter_bytes(CHUNK):
                digest.update(chunk)
                size += len(chunk)
                out.write(chunk)
    if digest.hexdigest() != pinned.sha256:
        partial.unlink(missing_ok=True)
        msg = f"{model.repo}/{pinned.path}: sha256 does not match the chart's pin"
        raise BundleError(msg)
    partial.replace(target)
    return size


def build(client: httpx.Client, mirror: str, models: Sequence[PinnedModel], out: Path) -> Path:
    """Download and verify every pinned file, then write the manifest; returns its path."""
    root = out / "ai"
    listed: list[dict[str, object]] = []
    for model in models:
        files: list[dict[str, object]] = []
        for pinned in model.files:
            target = root / _safe(model.repo) / "resolve" / model.revision / _safe(pinned.path)
            size = download(client, mirror, model, pinned, target)
            files.append({"path": pinned.path, "sha256": pinned.sha256, "size": size})
        listed.append(
            {
                "name": model.name,
                "role": model.role,
                "repo": model.repo,
                "revision": model.revision,
                "files": files,
            }
        )
    manifest = root / "manifest.json"
    manifest.write_text(json.dumps({"format": FORMAT, "models": listed}, indent=2) + "\n")
    return manifest


def render(chart: Path, *, gpu: bool) -> str:
    """The chart's model servers as an air-gapped install renders them."""
    flags = [
        # The single-node profile with its required values, so the chart renders (they change no
        # model pin: the pins are values.yaml's own).
        "-f",
        str(chart / "values-single-node.yaml"),
        "--set",
        "publicUrl=https://bundle.invalid",
        "--set",
        "routing.hostnames={bundle.invalid}",
        "--set",
        "routing.gateway.tlsSecret=bundle",
        "--set",
        "ai.local.enabled=true",
        "--set",
        "ai.weights.source=bundle",
        "--set",
        "ai.weights.bundle.claimName=bundle",
    ]
    if gpu:
        flags += ["--set", "ai.gpu.enabled=true", "--set", "ai.gpu.resourceName=gpu"]
    done = subprocess.run(  # noqa: S603 - fixed arguments, no shell
        ["helm", "template", "supportx", str(chart), "-s", "templates/ai-models.yaml", *flags],  # noqa: S607 - helm on PATH, as make chart-lint
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout


def main(argv: Sequence[str] | None = None) -> int:
    """Build the bundle's ai/ folder; 0 when every pinned file is downloaded and verified."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True, help="the bundle's folder")
    parser.add_argument("--chart", type=Path, default=Path("../deploy/helm/supportx"))
    parser.add_argument("--mirror", default="https://huggingface.co")
    parser.add_argument("--gpu", action="store_true", help="add the GPU model (about 10 GB)")
    args = parser.parse_args(argv)
    # The CPU models always (a site may have no GPU, or lose it), the GPU model too with --gpu.
    models = pinned_models(render(args.chart, gpu=False))
    if args.gpu:
        known = {(m.repo, m.revision) for m in models}
        models += [
            m
            for m in pinned_models(render(args.chart, gpu=True))
            if (m.repo, m.revision) not in known
        ]
    try:
        with httpx.Client(timeout=httpx.Timeout(60.0, read=600.0)) as client:
            manifest = build(client, args.mirror, models, args.out)
    except BundleError as error:
        sys.stderr.write(f"ai-bundle: {error}\n")
        return 1
    sys.stdout.write(f"ai-bundle: {sum(len(m.files) for m in models)} files verified; {manifest}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
