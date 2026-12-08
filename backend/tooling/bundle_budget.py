"""The portal's first-load budget (REQ-PRT-023): CI fails when the first load grows past it.

Reads a production build's index.html, sums the gzip size of every script and stylesheet it
loads or preloads (what a browser fetches before the first page shows), and compares it to the
budget. Route chunks loaded later are not counted. Run after `make build`:

    uv run python -m tooling.bundle_budget ../frontend/apps/portal/dist

Raise BUDGETS only on purpose, in the same PR as the growth, with the reason in the commit.
"""

import gzip
import re
import sys
from pathlib import Path

# Gzip bytes. Set 2026-12-04 at the measured 1,355,009 plus about 3%: today most of it is every
# label in every language (lane C's labels package); splitting those is post-R1.
# Raised 2026-12-08 to 1,410,000 for WP-056 S1's notification template labels (console-only, but
# every label module loads with the portal; measured 1,400,685). Temporary until the label split
# (lane C, R1): the portal then loads only the label modules it uses.
BUDGETS: dict[str, int] = {"portal": 1_410_000}

_ASSET = re.compile(r'(?:src|href)="([^"]+\.(?:js|css))"')


def first_load(dist: Path) -> dict[str, int]:
    """Each first-load file's gzip size, by its path in the build."""
    html = (dist / "index.html").read_text(encoding="utf-8")
    sizes: dict[str, int] = {}
    for ref in dict.fromkeys(_ASSET.findall(html)):
        # Deployed builds carry a base path (/portal/assets/...): find the file by its tail.
        tail = ref.split("/assets/", 1)[-1] if "/assets/" in ref else ref.rsplit("/", 1)[-1]
        path = dist / "assets" / tail if "/assets/" in ref else dist / tail
        if not path.is_file():
            missing = f"{ref}: named in index.html but not in the build"
            raise SystemExit(missing)
        sizes[ref] = len(gzip.compress(path.read_bytes(), compresslevel=9, mtime=0))
    return sizes


def check(dist: Path, budget: int) -> tuple[bool, str]:
    """Whether the build is within the budget, and a report to print."""
    sizes = first_load(dist)
    total = sum(sizes.values())
    lines = [f"{size:>10,}  {ref}" for ref, size in sorted(sizes.items(), key=lambda kv: -kv[1])]
    verdict = "within" if total <= budget else "OVER"
    lines.append(f"{total:>10,}  first load, gzip ({verdict} the budget of {budget:,})")
    return total <= budget, "\n".join(lines)


def main(argv: list[str]) -> int:
    """`bundle_budget <dist> [app]` (app defaults to the dist's app folder name)."""
    dist = Path(argv[0])
    app = argv[1] if len(argv) > 1 else dist.resolve().parent.name
    ok, report = check(dist, BUDGETS[app])
    print(report)  # noqa: T201 - a CI tool's report
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
