# ruff: noqa: INP001 - a standalone script (release.yml runs it by path)
"""The chart values that pin a bundle's images by digest (WP-014c S2).

    python3 deploy/release/image_values.py <refs file> > charts/values-images.yaml

The refs file has one `<registry>[:port]/supportx-onprem-<image>@sha256:<digest>` per line (one
architecture's images, as the release workflow writes them). The output sets each image's
repository and digest for the chart (`images.<key>.repository` / `.digest`); the installer
points `images.registry` at the customer's mirror. JSON is valid YAML, so no YAML library is
needed. Standard library only.
"""

import json
import re
import sys
from pathlib import Path

# The registry host may carry a port (localhost:5000, lane A's trial 6), and only the host may:
# the path after it is lowercase names and slashes, as before.
REF = re.compile(r"^(?P<repo>[a-z0-9.-]+(?::[0-9]{1,5})?(?:/[a-z0-9._-]+)*"
                 r"/supportx-onprem-(?P<image>backend|worker|web))"
                 r"@(?P<digest>sha256:[0-9a-f]{64})$")  # fmt: skip


def values(lines: list[str]) -> dict[str, dict[str, dict[str, str]]]:
    """`{"images": {key: {"repository", "digest"}}}` for every line; refuses anything else."""
    images: dict[str, dict[str, str]] = {}
    for line in filter(None, (raw.strip() for raw in lines)):
        match = REF.fullmatch(line)
        if match is None:
            msg = f"image_values: not an image reference by digest: {line}"
            raise SystemExit(msg)
        if match["image"] in images:
            msg = f"image_values: {match['image']} is named twice"
            raise SystemExit(msg)
        images[match["image"]] = {"repository": match["repo"], "digest": match["digest"]}
    missing = {"backend", "worker", "web"} - images.keys()
    if missing:
        msg = f"image_values: missing {', '.join(sorted(missing))}"
        raise SystemExit(msg)
    return {"images": images}


if __name__ == "__main__":
    if len(sys.argv) != 2:  # noqa: PLR2004 - one argument
        msg = "usage: image_values.py <refs file>"
        raise SystemExit(msg)
    found = values(Path(sys.argv[1]).read_text(encoding="utf-8").splitlines())
    sys.stdout.write(json.dumps(found, indent=2, sort_keys=True) + "\n")
