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

# Gzip bytes. 2026-12-09: 869,004 measured once Arabic and Urdu labels load on demand (lane C's
# labels split, part 1; was about 1,400,685 with every language up front), plus about 3.5%. The
# console-only modules' English (60-80 KB) still loads up front: their split is post-R1.
# 2026-12-23 (WP-066 S2a): the portal's first load carries only its shell's English labels
# (669,064 measured, was 790,541); the budget stays as it is, the room is for features. The
# console gets a budget at last: 951,589 measured, plus about 5% (its own label split is S2b).
BUDGETS: dict[str, int] = {"portal": 900_000, "console": 999_000}

# Text that must never be in an app's first load (REQ-PRT-023): Arabic and Urdu labels arrive on
# demand (packages/labels, lane C). One distinctive label per language, from the shared module.
FORBIDDEN: dict[str, tuple[tuple[str, str], ...]] = {
    "portal": (
        ("Arabic labels", "تعذّر تحميل {{language}}"),
        ("Urdu labels", "لوڈ نہیں ہو سکی"),
        # WP-066 S2a: console-only English (the audit module's) loads with the console's screens,
        # never in the portal's first load.
        ("console-only English labels", "Used or was refused an action link"),
    ),
}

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


def forbidden_in(dist: Path, app: str) -> list[str]:
    """What the first load carries that it must not (each forbidden text found, by name)."""
    html = (dist / "index.html").read_text(encoding="utf-8")
    texts: list[str] = []
    for ref in dict.fromkeys(_ASSET.findall(html)):
        tail = ref.split("/assets/", 1)[-1] if "/assets/" in ref else ref.rsplit("/", 1)[-1]
        path = dist / "assets" / tail if "/assets/" in ref else dist / tail
        texts.append(path.read_text(encoding="utf-8", errors="replace"))
    return [name for name, marker in FORBIDDEN.get(app, ()) if any(marker in t for t in texts)]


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
    found = forbidden_in(dist, app)
    for name in found:
        print(f"first load carries {name}: they must load on demand")  # noqa: T201 - the report
    return 0 if ok and not found else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
