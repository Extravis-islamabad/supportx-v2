"""One file per work package and per lane's status, rendered on demand (D-208).

docs/PROGRESS.md held every work package and the current status, so every lane edited the same
4,000-line file and each merge knocked the other lanes' PRs out of the queue (as D-123 found for
the decisions and the session log). After the split (tooling/progress_split.py):

- docs/progress/<ID>.md: one work package (or one cross-cutting note), its heading promoted to
  `# [ ] <ID> — title (...)` (`[ ]` todo, `[~]` in progress, `[x]` done; a note may have no
  box), then its text unchanged, and as its last line its place in the view:
  `<!-- progress: stage N, order M -->`.
  - **ID:** a heading that starts with a work-package number names the file after it (`WP-014b`,
    `WP-020b-FIX`, `WP-M1..M7`; `WP-060a, WP-060b` -> `WP-060a`). Any other heading is named by a
    slug of its title up to the first " — " or " (": lowercase letters and digits, every
    other run of characters one hyphen (`Survey engine (lane A, ...)` -> `survey-engine`).
  - **Order:** the view lists the stages in PROGRESS.md's order, and in each stage the files by
    (order, ID). The split numbers them in tens, in PROGRESS.md's order, so a new file can go
    between two others; equal orders fall back to the ID.
- docs/progress/status/: the current status. `lane-a.md`, `lane-b.md`, `lane-c.md` (each lane's
  own) and `shared.md` (the coordinator's), each a `# ` title line, then the status text. The
  view shows shared.md first, then the lanes' files.
- docs/PROGRESS.md: a fixed page: intro, how to update, the stage headings with their intro, and
  the session-log pointer. It holds no entries.

`make progress` writes the combined view to docs/_build/PROGRESS.md (not committed);
tests/test_docs_entries.py checks every file once the split has happened.

Usage: uv run python -m tooling.progress_entries render|check
"""

import re
import sys
from dataclasses import dataclass
from pathlib import Path

from tooling.docs_entries import BUILD, DOCS, REPO, EntryError

PROGRESS = DOCS / "PROGRESS.md"
PROGRESS_DIR = DOCS / "progress"
STATUS_DIRNAME = "status"
# Rendered in this order: the coordinator's file, then the lanes'.
STATUS_FILES = ("shared.md", "lane-a.md", "lane-b.md", "lane-c.md")
LANE_FILES = {"A": "lane-a.md", "B": "lane-b.md", "C": "lane-c.md"}

# WP-014b, WP-020b-FIX, WP-M1..M7. It must end at the end of the label, a space or a comma.
WP_ID = re.compile(r"WP-[A-Za-z0-9]+(?:\.\.[A-Za-z0-9]+)?(?:-FIX)?(?=$|[ ,])")
TITLE = re.compile(r"^# (?:\[(?P<box>[ x~])\] )?(?P<label>\S.*)$")
ORDER = re.compile(r"^<!-- progress: stage (?P<stage>\d+), order (?P<order>\d+) -->$")
STAGE_HEADING = re.compile(r"^## Stage (?P<stage>\d+)\b")
STATUS_HEADING = "## Current status"
HOW_TO_HEADING = "## How to update progress"


def entry_id(label: str) -> str:
    """The file name (without .md) for a heading's label, the text after its box."""
    wp = WP_ID.match(label)
    if wp is not None:
        # A range (WP-M1..M7) names its file WP-M1-M7: no ".." in a file name (lane C, #771).
        return wp.group(0).replace("..", "-")
    name = re.split(r" — | \(", label, maxsplit=1)[0]
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not slug:
        reason = f"'{label}': no letters or digits to name a file after"
        raise EntryError(reason)
    return slug


def is_wp_id(identifier: str) -> bool:
    """WP-... rather than a slug."""
    return identifier.startswith("WP-")


@dataclass(frozen=True)
class ProgressEntry:
    """One docs/progress/<ID>.md."""

    id: str
    box: str | None  # " ", "~", "x", or None for a note without a box
    stage: int
    order: int
    text: str  # the heading (promoted, `# `) and the section's text, without the order line

    @property
    def section(self) -> str:
        """The text as a `###` section of the combined view."""
        return "##" + self.text


def _bad(path: Path, reason: str) -> EntryError:
    return EntryError(f"{path.name}: {reason}")


def parse_entry(path: Path) -> ProgressEntry:
    """Read one progress file, or raise EntryError saying what is wrong."""
    if not path.name.endswith(".md"):
        raise _bad(path, "a progress file is named <ID>.md")
    lines = path.read_text(encoding="utf-8").rstrip("\n").split("\n")
    title = TITLE.match(lines[0]) if lines else None
    if title is None:
        raise _bad(path, "the first line is '# [ ] <ID> — title (...)'")
    identifier = entry_id(title.group("label"))
    if identifier != path.name.removesuffix(".md"):
        raise _bad(path, f"the heading's ID is {identifier}")
    if is_wp_id(identifier) and title.group("box") is None:
        raise _bad(path, "a work package's heading starts with [ ], [~] or [x]")
    order = ORDER.match(lines[-1]) if len(lines) > 1 else None
    if order is None:
        raise _bad(path, "the last line is '<!-- progress: stage N, order M -->'")
    body = "\n".join(lines[:-1]).rstrip()
    if any(line.startswith(("# ", "## ")) for line in lines[1:]):
        raise _bad(path, "only the first line is a '#' or '##' heading")
    return ProgressEntry(
        id=identifier,
        box=title.group("box"),
        stage=int(order.group("stage")),
        order=int(order.group("order")),
        text=body,
    )


def entries(progress_dir: Path = PROGRESS_DIR) -> list[ProgressEntry]:
    """Every progress file, by stage, order and ID. Two files may not claim one ID."""
    found = [parse_entry(path) for path in sorted(progress_dir.glob("*.md"))]
    ids = [e.id.lower() for e in found]
    if len(ids) != len(set(ids)):  # WP-014B.md and WP-014b.md on a case-sensitive disk
        raise _bad(progress_dir, "the same ID is used twice")
    return sorted(found, key=lambda e: (e.stage, e.order, e.id))


def status_body(path: Path) -> str:
    """A status file's text without its `# ` title line ("" when it holds nothing yet)."""
    text = path.read_text(encoding="utf-8")
    first, _, rest = text.partition("\n")
    if not first.startswith("# "):
        raise _bad(path, "the first line is a '# ' title")
    return rest.strip("\n")


def status_bodies(progress_dir: Path = PROGRESS_DIR) -> list[str]:
    """The status files' texts in view order. Any other file in status/ is an error."""
    status_dir = progress_dir / STATUS_DIRNAME
    names = sorted(p.name for p in status_dir.iterdir()) if status_dir.is_dir() else []
    extra = set(names) - set(STATUS_FILES)
    if extra:
        raise _bad(status_dir, f"only {', '.join(STATUS_FILES)}; found {', '.join(sorted(extra))}")
    return [status_body(status_dir / n) for n in STATUS_FILES if (status_dir / n).is_file()]


def top_sections(text: str) -> tuple[str, list[tuple[str, str]]]:
    """A page's `# ` title line and its `## ` sections as (heading, body without blank ends)."""
    lines = text.rstrip("\n").split("\n")
    title, sections = lines[0], list[tuple[str, list[str]]]()
    for line in lines[1:]:
        if line.startswith("## "):
            sections.append((line, []))
        elif sections:
            sections[-1][1].append(line)
    return title, [(h, "\n".join(body).strip("\n")) for h, body in sections]


def is_split(progress_dir: Path = PROGRESS_DIR) -> bool:
    """True once docs/progress/ holds work-package files (D-208's split has happened)."""
    return progress_dir.is_dir() and any(progress_dir.glob("WP-*.md"))


def render(progress_md: Path = PROGRESS, progress_dir: Path = PROGRESS_DIR) -> str:
    """The combined view: title, current status, each stage with its files, then the rest.

    The fixed page's own "How to update progress" and status pointer are left out; every other
    `## ` section (the stages, the session-log pointer) is shown as it stands.
    """
    title, sections = top_sections(progress_md.read_text(encoding="utf-8"))
    found = entries(progress_dir)
    blocks = [title, STATUS_HEADING, *(b for b in status_bodies(progress_dir) if b)]
    stages: set[int] = set()
    for heading, body in sections:
        if heading in (STATUS_HEADING, HOW_TO_HEADING):
            continue
        blocks += [heading, *([body] if body else [])]
        stage = STAGE_HEADING.match(heading)
        if stage is not None:
            number = int(stage.group("stage"))
            stages.add(number)
            blocks += [e.section for e in found if e.stage == number]
    orphans = sorted(e.id for e in found if e.stage not in stages)
    if orphans:
        raise _bad(progress_md, f"no '## Stage N' heading for {', '.join(orphans)}")
    return "\n\n".join(blocks) + "\n"


def main(argv: list[str]) -> int:
    """Render the view to docs/_build/PROGRESS.md, or only check every file."""
    command = argv[0] if argv else ""
    if command not in ("render", "check"):
        sys.stdout.write("usage: python -m tooling.progress_entries render|check\n")
        return 2
    if not is_split():
        # Before the split PROGRESS.md is still the whole view (D-208 has not run yet).
        if command == "check":
            sys.stdout.write("docs/progress/ not split yet (D-208): nothing to check\n")
            return 0
        text = PROGRESS.read_text(encoding="utf-8")
    else:
        try:
            text = render()
        except EntryError as error:
            sys.stderr.write(f"error: {error}\n")
            return 1
        if command == "check":
            sys.stdout.write(f"{len(entries())} progress files: OK\n")
            return 0
    BUILD.mkdir(exist_ok=True)
    (BUILD / "PROGRESS.md").write_text(text, encoding="utf-8")
    sys.stdout.write(f"wrote {(BUILD / 'PROGRESS.md').relative_to(REPO)}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
