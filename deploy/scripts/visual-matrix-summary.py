"""The visual matrix's findings as Markdown for the run's step summary (lane C, 2026-12-29).

A reviewer judges a run (overlaps, cut text, sideways scroll, accessibility, right to left above
all) from the run page, without downloading the artifact:

    python3 deploy/scripts/visual-matrix-summary.py visual-matrix/index.json \
        >> "$GITHUB_STEP_SUMMARY"

Run by .github/workflows/visual-matrix.yml's merge job after it writes the day's index.json.

The repository is public and so are its run pages: a finding is named by the element's test ID
or tag only. The spec's warning carries up to 24 characters of the element's own text after a
colon (`overlap:inc-save:Save|inc-cancel:Cancel`); that text is dropped here, never printed.
Nothing goes to the job log. Rows are capped (a step summary has a size limit); index.json in the
artifact keeps everything.
"""

# A standalone script under deploy/scripts (no package), loaded by path from its test.
# ruff: noqa: INP001
import json
import sys
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

ROWS_MAX = 200
RTL = frozenset({"ar", "ur"})
KINDS = ("overlap", "clipped")


def element(named: str) -> str:
    """`inc-save:Save` → `inc-save`: the test ID or tag, never the page's text."""
    return named.split(":", 1)[0].strip() or "?"


def finding(warning: str) -> tuple[str, str] | None:
    """An overlap or clipped warning as (kind, the elements it names); None for any other."""
    kind, _, rest = warning.partition(":")
    if kind not in KINDS or not rest:
        return None
    parts = rest.split("|")
    if kind == "clipped":
        return kind, element(rest)
    # The two elements are the first part and the last: a `|` inside the (dropped) text of the
    # first can never surface as an element name.
    return kind, f"{element(parts[0])} ↔ {element(parts[-1])}"


def _cell(text: object) -> str:
    """A table cell: no pipe or backtick can break the table."""
    return str(text).replace("|", "/").replace("`", "'")


def _capped(rows: Sequence[str], header: str) -> list[str]:
    shown = list(rows[:ROWS_MAX])
    if len(rows) > ROWS_MAX:
        shown.append(f"\n…and {len(rows) - ROWS_MAX} more rows: see index.json in the artifact.")
    return [header, *shown] if rows else []


def by_screen(shots: Iterable[Mapping[str, Any]]) -> list[str]:
    """One row per screen with any warning or accessibility finding, the worst first."""
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for shot in shots:
        c = counts[shot["screen"]]
        c["shots"] += 1
        warnings = shot.get("warnings") or []
        c["warned"] += 1 if warnings else 0
        c["axe"] += 1 if shot.get("axe") else 0
        for w in warnings:
            if w == "horizontal_scroll":
                c["scroll"] += 1
            found = finding(w)
            if found is not None:
                c[found[0]] += 1
    rows = [(screen, c) for screen, c in counts.items() if c["warned"] or c["axe"]]
    rows.sort(key=lambda r: (-(r[1]["warned"] + r[1]["axe"]), r[0]))
    lines = [
        f"| `{_cell(screen)}` | {c['shots']} | {c['warned']} | {c['overlap']} | {c['clipped']} "
        f"| {c['scroll']} | {c['axe']} |"
        for screen, c in rows
    ]
    return _capped(
        lines,
        f"\n#### Screens with findings ({len(rows)})\n\n"
        "| screen | shots | with warnings | overlap | clipped | sideways scroll | axe |\n"
        "|---|---|---|---|---|---|---|",
    )


def by_finding(shots: Iterable[Mapping[str, Any]]) -> list[str]:
    """Each overlap or clipped element per screen, language and layout, with its widths.

    Right-to-left rows first: a problem only Arabic or Urdu shows is the one easiest to miss.
    """
    widths: dict[tuple[str, str, str, str, str], set[int]] = defaultdict(set)
    for shot in shots:
        for w in shot.get("warnings") or []:
            found = finding(w)
            if found is not None:
                kind, named = found
                key = (kind, named, shot["screen"], shot["lang"], str(shot["layout"]))
                widths[key].add(int(shot["width"]))
    keys = sorted(widths, key=lambda k: (k[3] not in RTL, k[2], k[0], k[1], k[3], k[4]))
    lines = [
        f"| {kind} | `{_cell(named)}` | `{_cell(screen)}` | "
        f"{'**' + lang + '**' if lang in RTL else lang} | {_cell(layout)} | "
        f"{', '.join(str(w) for w in sorted(widths[key]))} |"
        for key in keys
        for kind, named, screen, lang, layout in [key]
    ]
    rtl = sum(1 for k in keys if k[3] in RTL)
    return _capped(
        lines,
        f"\n#### Overlap and clipped text ({len(keys)}; right to left: {rtl})\n\n"
        "| kind | elements | screen | language | layout | widths |\n"
        "|---|---|---|---|---|---|",
    )


def summary(index: Mapping[str, Any]) -> str:
    """The Markdown for one day's index.json; empty sections are left out."""
    shots = index.get("shots") or []
    lines = by_screen(shots) + by_finding(shots)
    if not lines:
        return "\nNo overlap, clipped text, sideways scroll or accessibility finding.\n"
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str]) -> int:
    """Print the summary of the index.json named on the command line."""
    if len(argv) != 2:  # noqa: PLR2004 - the script and one path
        sys.stderr.write("usage: visual-matrix-summary.py <index.json>\n")
        return 2
    sys.stdout.write(summary(json.loads(Path(argv[1]).read_text(encoding="utf-8"))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
