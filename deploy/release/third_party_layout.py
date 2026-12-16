# ruff: noqa: INP001 - a standalone script (release.yml runs it by path)
"""The bundle's third-party images for one architecture (WP-014c S3b).

    python3 deploy/release/third_party_layout.py stage <bundle root> <amd64|arm64>

Every image in `third-party.lock.json` is copied by its INDEX digest into one OCI layout,
`images/third-party/oci`. The chart pins that index digest, so it must resolve offline. Then
everything another architecture needs is removed: each index blob stays, with only this
architecture's manifest, config and layers (lane B's contract; their installer imports with
`--platform`). Each image is named by its original reference (`docker.io/valkey/valkey:9.1.2`)
in the layout's `index.json`, and `images/third-party/index.json` lists
`{ref, digest, platform_digest}` for the installer. Standard library only (oras is called by
path).
"""

import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import third_party_images as tpi  # noqa: E402 - the lock's reader, beside this script

INDEX_TYPES = frozenset({
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
})  # fmt: skip
REF_NAME = "org.opencontainers.image.ref.name"
CONTAINERD_NAME = "io.containerd.image.name"
Copy = Callable[[str, Path, str], None]
ORAS = os.environ.get("ORAS", "oras")  # pinned by the release workflow (setup-oras)


# A registry's passing trouble: worth another try (the coordinator, 12-17: twice in an hour on
# one image, with nothing to say why). A missing manifest or a bad reference never gets better by
# waiting, so it fails at once. The one login message retried is marked below: our pulls are
# anonymous, so it can only be Docker Hub's block.
TRANSIENT = re.compile(
    r"toomanyrequests|too many requests|\b429\b|\b50[0234]\b|timeout|timed out|"
    r"connection reset|connection refused|EOF|i/o timeout|TLS handshake|temporar|"
    # Our pulls are anonymous, so no password can be wrong: Docker Hub's IP block answered
    # anonymous pulls this way on 12-17 (Trivy, run 49901525739). It is the same block as a 429.
    r"incorrect username or password",
    re.IGNORECASE,
)
ATTEMPTS = 3
BACKOFF_SECONDS = (10, 30)  # before the second and the third try
LOG_LINES = HERE.parent / "scripts" / "ci-log-lines.sh"
Run = Callable[..., "subprocess.CompletedProcess[str]"]


def _say_why(reference: str, attempt: int, stderr: str) -> None:
    """The image, the attempt and oras's own words, redacted (the repository is public)."""
    sys.stderr.write(f"oras cp {reference}: attempt {attempt} of {ATTEMPTS} failed\n")
    if not stderr.strip():
        return
    shown = subprocess.run(  # noqa: S603 - the repository's own script, by path
        ["bash", str(LOG_LINES), "--redact"],  # noqa: S607 - bash from PATH on the runner
        input=stderr, capture_output=True, text=True, check=False,
    )  # fmt: skip
    sys.stderr.write((shown.stdout.rstrip() or "(nothing printable)") + "\n")


def oras_copy(
    reference: str,
    layout: Path,
    tag: str,
    *,
    run: Run = subprocess.run,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """`oras cp` the whole index (every platform) into the layout, under `tag`.

    A transient failure (a rate limit, a 5xx, a dropped connection) is tried again, at most
    ATTEMPTS times in all, after BACKOFF_SECONDS; any other fails at once. Each failure prints
    the image, the attempt and oras's error output through ci-log-lines.sh --redact, so a 429
    is told from a missing manifest without a credential ever reaching the public log.
    """
    for attempt in range(1, ATTEMPTS + 1):
        try:
            run(  # oras by path, the arguments are ours
                [ORAS, "cp", "--to-oci-layout", reference, f"{layout}:{tag}"],
                check=True, capture_output=True, text=True,
            )  # fmt: skip
        except subprocess.CalledProcessError as failed:
            stderr = failed.stderr or ""
            _say_why(reference, attempt, stderr)
            if attempt == ATTEMPTS or not TRANSIENT.search(stderr):
                raise
            sleep(BACKOFF_SECONDS[attempt - 1])
        else:
            return


def _blob(layout: Path, digest: str) -> Path:
    algorithm, _, hexpart = digest.partition(":")
    return layout / "blobs" / algorithm / hexpart


def _json(layout: Path, digest: str) -> dict:  # type: ignore[type-arg]  # an OCI document
    document: dict = json.loads(_blob(layout, digest).read_bytes())  # type: ignore[type-arg]  # OCI
    return document


def _platform_manifest(layout: Path, index_digest: str, arch: str) -> dict | None:  # type: ignore[type-arg]  # OCI descriptor
    """The index's descriptor for linux/<arch> (never an attestation's unknown/unknown)."""
    for descriptor in _json(layout, index_digest).get("manifests", []):
        platform = descriptor.get("platform", {})
        if platform.get("os") == "linux" and platform.get("architecture") == arch:
            found: dict = descriptor  # type: ignore[type-arg]  # OCI descriptor
            return found
    return None


def prune(layout: Path, arch: str) -> tuple[dict[str, str], list[str]]:
    """Keep each image's index and its <arch> image; drop every other blob.

    Returns {index digest: platform manifest digest} and the problems (an image with no
    linux/<arch> manifest, or a blob it needs missing).
    """
    index_path = layout / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    # oras lists each child manifest it copied as an untagged entry too: only the tagged ones
    # are images (one per lock entry); the rest go from the index, and their blobs below.
    index["manifests"] = [m for m in index["manifests"] if m.get("annotations", {}).get(REF_NAME)]
    index_path.write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    keep: set[str] = set()
    platforms: dict[str, str] = {}
    problems: list[str] = []
    for entry in index["manifests"]:
        top = entry["digest"]
        keep.add(top)
        if entry.get("mediaType") not in INDEX_TYPES:
            problems.append(f"{top}: not a multi-platform index")
            continue
        descriptor = _platform_manifest(layout, top, arch)
        if descriptor is None:
            problems.append(f"{top}: no linux/{arch} image")
            continue
        manifest = _json(layout, descriptor["digest"])
        keep |= {descriptor["digest"], manifest["config"]["digest"]}
        keep |= {layer["digest"] for layer in manifest.get("layers", [])}
        platforms[top] = descriptor["digest"]
    for blob in sorted((layout / "blobs").glob("*/*")):
        digest = f"{blob.parent.name}:{blob.name}"
        if digest not in keep:
            blob.unlink()
    problems += [f"{digest}: needed but missing" for digest in sorted(keep)
                 if not _blob(layout, digest).is_file()]  # fmt: skip
    return platforms, problems


def _pinned(reference: str, digest: str) -> str | None:
    """`repo@sha256:…` for a named image (None for one the lock does not name)."""
    if not reference:
        return None
    return f"{tpi.parse(reference).name}@{digest}"


def _tag(reference: str) -> str:
    """A tag oras accepts for the copy (renamed to the full reference afterwards)."""
    return re.sub(r"[^A-Za-z0-9_.-]", "_", reference)[:128]


def stage(root: Path, arch: str, copy: Copy = oras_copy) -> list[str]:
    """Copy, prune and name every third-party image of the lock into `root`; the problems."""
    lock = tpi.load()
    problems = tpi.lock_problems(lock)
    if problems:
        return problems
    layout = root / "images" / "third-party" / "oci"
    layout.mkdir(parents=True, exist_ok=True)
    by_tag: dict[str, dict[str, str]] = {}
    for entry in lock["images"]:
        image = tpi.parse(entry["ref"])
        copy(f"{image.name}@{entry['digest']}", layout, _tag(entry["ref"]))
        by_tag[_tag(entry["ref"])] = entry
    platforms, problems = prune(layout, arch)
    index_path = layout / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    listed = []
    for descriptor in index["manifests"]:
        entry = by_tag.get(descriptor.get("annotations", {}).get(REF_NAME, ""))
        if entry is None or descriptor["digest"] != entry["digest"]:
            problems.append(f"{descriptor['digest']}: not the lock's image under its tag")
            continue
        descriptor["annotations"] = {REF_NAME: entry["ref"], CONTAINERD_NAME: entry["ref"]}
        listed.append({"ref": entry["ref"], "digest": entry["digest"],
                       "platform_digest": platforms.get(entry["digest"], "")})  # fmt: skip
    # The same image under its digest name too: a chart pins `repo:tag@sha256:…`, and the
    # container runtime looks that up as `repo@sha256:…`; with only the tag name it went to the
    # network, which an air-gapped site has not (airgap run 48414461662: CloudNativePG's
    # operator never pulled).
    index["manifests"] += [
        {**d, "annotations": {REF_NAME: pinned, CONTAINERD_NAME: pinned}}
        for d in list(index["manifests"])
        if (pinned := _pinned(d["annotations"].get(REF_NAME, ""), d["digest"])) is not None
    ]
    missing = {e["ref"] for e in by_tag.values()} - {item["ref"] for item in listed}
    problems += [f"{ref}: not in the layout" for ref in sorted(missing)]
    index_path.write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    (root / "images" / "third-party" / "index.json").write_text(
        json.dumps(sorted(listed, key=lambda i: i["ref"]), indent=2) + "\n", encoding="utf-8"
    )
    return problems


def main(argv: list[str]) -> int:
    """The command line (see the module's docstring)."""
    match argv:
        case ["stage", root, ("amd64" | "arm64") as arch]:
            problems = stage(Path(root), arch)
        case _:
            sys.stderr.write(__doc__ or "")
            return 2
    for problem in problems:
        sys.stderr.write(f"third-party layout: {problem}\n")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
