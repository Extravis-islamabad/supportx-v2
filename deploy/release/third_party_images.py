# ruff: noqa: INP001 - a standalone script (chart-lint and release.yml run it by path)
"""What an offline bundle carries besides our own images, checked against the chart (WP-014c S3).

    python3 deploy/release/third_party_images.py check-chart <rendered.yaml>...
    python3 deploy/release/third_party_images.py check-prereqs <dir with the prerequisite charts>
    python3 deploy/release/third_party_images.py verify-k3s <dir> <amd64|arm64>
    python3 deploy/release/third_party_images.py prereqs-index > charts/prereqs/index.json

The list is derived, never kept by hand: `third-party.lock.json` pins each image by its index
digest, and these checks fail when a rendered image is missing from it, isn't pinned by digest,
or pins another digest; when a lock entry is no longer rendered by anything (stale); when a
prerequisite chart's SHA-256 differs, or it renders an image or a Deployment the lock doesn't
name; and when a k3s file differs from its pin. Standard library only (helm is called by path).
"""

import hashlib
import json
import re
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

LOCK = Path(__file__).with_name("third-party.lock.json")
OURS = re.compile(r"(^|/)supportx-(onprem-)?(backend|worker|web)([:@]|$)")
DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
# `image: x`, `imageName: x`, and env/config values of image variables (OPERATOR_IMAGE_NAME,
# SIDECAR_IMAGE): the forms the chart and the prerequisite charts render.
IMAGE_LINE = re.compile(
    r"""^\s*-?\s*(?:image|imageName|[A-Z_]*IMAGE[A-Z_]*):\s*"?([^"\s]+)"?\s*$"""
)
ENV_NAME = re.compile(r"""^\s*-\s*name:\s*"?[A-Z_]*IMAGE[A-Z_]*"?\s*$""")
ENV_VALUE = re.compile(r"""^\s*value:\s*"?([^"\s]+)"?\s*$""")
REFERENCE = re.compile(r"^[a-z0-9][a-z0-9._/:-]*[a-z0-9](:[\w.-]+)?(@sha256:[0-9a-f]{64})?$")


@dataclass(frozen=True)
class Image:
    """A reference split into its full name (registry and repository), tag and digest."""

    name: str
    tag: str | None
    digest: str | None

    @property
    def ref(self) -> str:
        """`name:tag` (the name the bundle imports it under), or the name alone."""
        return f"{self.name}:{self.tag}" if self.tag else self.name


def parse(reference: str) -> Image:
    """`docker.io/library/nats:2.15.1@sha256:..` and its short forms, normalised."""
    rest, _, digest = reference.partition("@")
    tag = None
    last = rest.rsplit("/", 1)[-1]
    if ":" in last:
        rest, tag = rest.rsplit(":", 1)
    first = rest.split("/", 1)[0]
    if "." not in first and ":" not in first and first != "localhost":
        rest = f"docker.io/{rest}" if "/" in rest else f"docker.io/library/{rest}"
    return Image(rest, tag, digest or None)


def images_in(text: str) -> set[str]:
    """Every image reference a rendered manifest names."""
    found: set[str] = set()
    lines = text.splitlines()
    for index, line in enumerate(lines):
        match = IMAGE_LINE.match(line)
        if match is None and ENV_NAME.match(line) and index + 1 < len(lines):
            match = ENV_VALUE.match(lines[index + 1])
        if match is not None and REFERENCE.match(match[1]) and any(c in match[1] for c in "/:@"):
            found.add(match[1])
    return found


def deployments_in(text: str) -> set[str]:
    """The names of the Deployments a rendered manifest makes."""
    names: set[str] = set()
    for document in re.split(r"^---\s*$", text, flags=re.MULTILINE):
        if re.search(r"^kind:\s*Deployment\s*$", document, re.MULTILINE):
            name = re.search(
                r"^metadata:\n(?:\s.*\n)*?\s+name:\s*\"?([^\"\s]+)", document, re.MULTILINE
            )
            if name:
                names.add(name[1])
    return names


def load(path: Path = LOCK) -> dict:  # type: ignore[type-arg]  # JSON, checked by `lock_problems`
    """The lock, as written."""
    lock: dict = json.loads(path.read_text(encoding="utf-8"))  # type: ignore[type-arg]  # JSON
    return lock


def lock_problems(lock: dict) -> list[str]:  # type: ignore[type-arg]  # JSON
    """The lock's own rules: each image once, by full name and index digest, from a known source."""
    problems: list[str] = []
    sources = {"chart"} | {p["name"] for p in lock["prereqs"]}
    seen: set[str] = set()
    for entry in lock["images"]:
        image = parse(entry["ref"])
        if image.ref != entry["ref"] or image.tag is None or image.digest is not None:
            problems.append(f"{entry['ref']}: write it as the full name and tag, no digest")
        if not DIGEST.match(entry["digest"]):
            problems.append(f"{entry['ref']}: digest {entry['digest']!r} is not sha256")
        if entry["source"] not in sources:
            problems.append(f"{entry['ref']}: unknown source {entry['source']!r}")
        if image.name in seen:
            problems.append(f"{entry['ref']}: named twice")
        seen.add(image.name)
    unpinned = [
        p["name"] for p in lock["prereqs"] if not re.fullmatch(r"[0-9a-f]{64}", p["sha256"])
    ]
    problems.extend(f"{name}: chart sha256 missing" for name in unpinned)
    return problems


def image_problems(rendered: Iterable[str], lock: dict, source: str) -> list[str]:  # type: ignore[type-arg]  # JSON
    """Rendered images against the lock entries of one source (the chart, or one prerequisite)."""
    pinned = {parse(e["ref"]).name: e for e in lock["images"] if e["source"] == source}
    problems: list[str] = []
    used: set[str] = set()
    for reference in sorted(set(rendered)):
        if OURS.search(reference):
            continue  # ours: built, signed and pinned by the release run itself
        image = parse(reference)
        entry = pinned.get(image.name)
        if image.digest is None:
            problems.append(f"{reference}: not pinned by digest")
        elif entry is None:
            problems.append(f"{reference}: not in {LOCK.name} ({source})")
        elif entry["digest"] != image.digest:
            problems.append(f"{reference}: the lock pins {entry['digest']}")
        used.add(image.name)
    problems += [f"{e['ref']}: in the lock but rendered by nothing ({source})"
                 for name, e in sorted(pinned.items()) if name not in used]  # fmt: skip
    return problems


def sha256(path: Path) -> str:
    """The file's SHA-256, read in chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def k3s_problems(folder: Path, arch: str, lock: dict) -> list[str]:  # type: ignore[type-arg]  # JSON
    """The k3s binary, air-gap images and install.sh in `folder`, each against its pin."""
    pins = lock["k3s"]["arch"].get(arch)
    if pins is None:
        return [f"k3s: no pins for {arch}"]
    wanted = {pins["binary"]["name"]: pins["binary"]["sha256"],
              pins["airgap"]["name"]: pins["airgap"]["sha256"],
              "install.sh": lock["k3s"]["install_sh"]["sha256"]}  # fmt: skip
    problems = []
    for name, expected in wanted.items():
        path = folder / name
        if not path.is_file() or path.is_symlink():
            problems.append(f"k3s: {name} is missing")
        elif sha256(path) != expected:
            problems.append(f"k3s: {name} does not match its pin")
    return problems


def helm_values(prereq: dict) -> list[str]:  # type: ignore[type-arg]  # JSON
    """`--set-json` arguments for a prerequisite's pinned values."""
    return [f"--set-json={key}={json.dumps(value)}" for key, value in prereq["values"].items()]


def prereq_problems(folder: Path, lock: dict, helm: str = "helm") -> list[str]:  # type: ignore[type-arg]  # JSON
    """Each prerequisite chart in `folder`: its SHA-256, the images and Deployments it renders."""
    problems: list[str] = []
    for prereq in lock["prereqs"]:
        chart = folder / f"{prereq['name']}-{prereq['version']}.tgz"
        if not chart.is_file():
            problems.append(f"{chart.name}: missing")
            continue
        if sha256(chart) != prereq["sha256"]:
            problems.append(f"{chart.name}: does not match its pin")
            continue
        rendered = subprocess.run(  # noqa: S603 - helm by path, the arguments are ours
            [helm, "template", prereq["release"], str(chart), "--namespace", prereq["namespace"],
             *helm_values(prereq)],
            check=True, capture_output=True, text=True,
        ).stdout  # fmt: skip
        problems += image_problems(images_in(rendered), lock, prereq["name"])
        made = deployments_in(rendered)
        if set(prereq["wait"]) != made:
            problems.append(f"{prereq['name']}: waits for {sorted(prereq['wait'])}, "
                            f"renders {sorted(made)}")  # fmt: skip
    return problems


def prereqs_index(lock: dict) -> list[dict]:  # type: ignore[type-arg]  # JSON
    """`charts/prereqs/index.json`: the order the installer applies them (lane B's contract)."""
    return [{"name": p["name"], "version": p["version"], "namespace": p["namespace"],
             "release": p["release"], "chart": f"{p['name']}-{p['version']}.tgz",
             "values": p["values"], "wait": p["wait"]} for p in lock["prereqs"]]  # fmt: skip


def main(argv: list[str]) -> int:
    """The command line (see the module's docstring)."""
    lock = load()
    problems = lock_problems(lock)
    match argv:
        case ["check-chart", *files] if files:
            rendered: set[str] = set()
            for file in files:
                rendered |= images_in(Path(file).read_text(encoding="utf-8"))
            problems += image_problems(rendered, lock, "chart")
        case ["check-prereqs", folder]:
            problems += prereq_problems(Path(folder), lock)
        case ["verify-k3s", folder, arch]:
            problems += k3s_problems(Path(folder), arch, lock)
        case ["prereqs-index"]:
            if not problems:
                sys.stdout.write(json.dumps(prereqs_index(lock), indent=2) + "\n")
        case _:
            sys.stderr.write(__doc__ or "")
            return 2
    for problem in problems:
        sys.stderr.write(f"third-party: {problem}\n")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
