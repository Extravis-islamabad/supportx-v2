"""Split docs/PROGRESS.md into one file per work package and per lane's status (D-208).

The file format, the ID and slug rule and the order rule are in tooling/progress_entries.py. This
script moves the existing entries once, in a window the coordinator announces:

- each `### ` section of a `## Stage N` section becomes docs/progress/<ID>.md: the same text,
  its heading promoted to `# `, its order line added; relative Markdown links get `../`, since
  the file is one folder deeper (docs/_build/ is too, so the rendered view keeps them working);
- the "Current status" text goes to docs/progress/status/: a `### ` subsection whose heading
  names exactly one lane ("lane B") to that lane's file, everything else to shared.md;
- PROGRESS.md becomes the fixed page (intro, how to update, the stage headings with their intro,
  the session-log pointer);
- links elsewhere in the repo to a PROGRESS anchor point at the new file (an entry's anchor is
  dropped, its file starts with that heading; a status subsection keeps its anchor). Links it
  cannot map, and `PROGRESS.md:<line>` references, are reported and left alone.

It writes nothing when anything is wrong: it refuses when PROGRESS.md has no entries left (the
split has happened), when a target file exists with other content, or when two sections claim
one ID. A heading with no text under it whose ID another section also has is a stray duplicate:
it is dropped and reported. Run again over the same input, it changes nothing (files with the
same content are left as they are).

Usage: uv run python -m tooling.progress_split --check [--page] | --write
"""

import os
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from tooling.docs_entries import REPO, EntryError
from tooling.progress_entries import (
    HOW_TO_HEADING,
    LANE_FILES,
    PROGRESS,
    PROGRESS_DIR,
    STAGE_HEADING,
    STATUS_DIRNAME,
    STATUS_HEADING,
    TITLE,
    entry_id,
    is_wp_id,
)

ORDER_STEP = 10
LANE_IN_HEADING = re.compile(r"\blane ([ABC])\b", re.IGNORECASE)
# A Markdown link to a relative path: not a URL, not an anchor, not root-relative.
RELATIVE_LINK = re.compile(r"\]\((?![a-z][a-z0-9+.-]*:|#|/)([^)\s]+)\)", re.IGNORECASE)
ANCHOR_LINK = re.compile(r"(?P<path>[\w./-]*(?<![\w-])PROGRESS\.md)#(?P<anchor>[\w-]+)")
LINE_REFERENCE = re.compile(r"(?<![\w-])PROGRESS\.md:\d+(?:-\d+)?")
TEXT_SUFFIXES = {
    ".md", ".py", ".ts", ".tsx", ".js", ".mjs", ".cjs", ".yaml", ".yml", ".toml", ".json",
    ".txt", ".html", ".sh", ".cfg", ".ini",
}  # fmt: skip
TEXT_NAMES = {"Makefile", "Dockerfile"}
SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "_build", "dist", "build", "__pycache__",
    ".mypy_cache", ".ruff_cache", ".pytest_cache", "target", "coverage", "test-results",
    "playwright-report", ".claude",
}  # fmt: skip
# This script and its test spell the pattern out; they are not links.
SKIP_FILES = {"backend/tooling/progress_split.py", "backend/tests/test_progress_split.py"}

FIXED_INTRO = """\
This page is fixed (D-208): it holds no entries, so two lanes never conflict here. Each work
package is its own file in `docs/progress/`, the current status is in `docs/progress/status/`,
and `make progress` renders the whole view to `docs/_build/PROGRESS.md` (not committed)."""

HOW_TO = """\
1. A work package's status and notes: edit its own file, `docs/progress/<ID>.md` (for example
   `docs/progress/WP-014b.md`). Its first line is its heading, `# [ ] WP-NNN — title (...)`
   (`[ ]` todo, `[~]` in progress, `[x]` done); its last line is its place in the view,
   `<!-- progress: stage N, order M -->`.
2. A new work package: a new file named after its ID, with that heading and, as its last line,
   its stage and an order after the last one in that stage (orders go up in tens, so one can go
   between two others; equal orders are listed by ID). A note without a WP ID is named by a slug
   of its title up to the first " — " or " (" (lowercase, words joined by hyphens).
3. Current status: your lane's lines go in your lane's file, `docs/progress/status/lane-a.md`,
   `lane-b.md` or `lane-c.md`; lines for every lane are the coordinator's, in
   `docs/progress/status/shared.md`.
4. Session log: a new file in `docs/progress-log/` (D-123), never here.
5. `make progress` checks every file and renders the whole view to `docs/_build/PROGRESS.md`."""

STATUS_POINTER = (
    "In `docs/progress/status/` (D-208): `shared.md` (the coordinator's) and each lane's own\n"
    "file. `make progress` shows it at the top of the rendered view."
)


class AlreadySplitError(EntryError):
    """PROGRESS.md has no entries left to move."""


@dataclass(frozen=True)
class Section:
    """A `### ` section: its heading line and the lines under it (no blank lines at the end)."""

    heading: str
    body: list[str]

    @property
    def text(self) -> str:
        """Heading and body as one block."""
        return "\n".join([self.heading, *self.body])


@dataclass(frozen=True)
class TopSection:
    """A `## ` section: heading, the text before its first `### `, its `### ` sections."""

    heading: str
    intro: str
    sections: list[Section]


@dataclass
class Plan:
    """Everything a split would write, and what it found on the way."""

    files: dict[Path, str] = field(default_factory=dict)
    progress: str = ""
    link_edits: dict[Path, str] = field(default_factory=dict)
    ids: list[str] = field(default_factory=list)
    slugged: list[tuple[str, str]] = field(default_factory=list)  # (slug, heading)
    dropped: list[str] = field(default_factory=list)
    status: dict[str, list[str]] = field(default_factory=dict)  # file -> its ### headings
    relative_links: int = 0
    links_mapped: list[str] = field(default_factory=list)
    links_unmappable: list[str] = field(default_factory=list)
    unchanged: list[Path] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)


def _strip_blank_ends(lines: list[str], *, start: bool = True) -> list[str]:
    first, end = 0, len(lines)
    while start and first < end and not lines[first].strip():
        first += 1
    while end > first and not lines[end - 1].strip():
        end -= 1
    return lines[first:end]


def _refuse(heading: str, reason: str) -> EntryError:
    return EntryError(f"PROGRESS.md: {heading}: {reason}" if heading else f"PROGRESS.md: {reason}")


def parse(text: str) -> tuple[str, list[TopSection]]:
    """PROGRESS.md as its title line and its `## ` sections.

    Text between the title and the first `## ` is only allowed on the fixed page (which the split
    refuses anyway, as it has no entries).
    """
    lines = text.rstrip("\n").split("\n")
    raw: list[tuple[str, list[str]]] = []
    prelude = False
    for line in lines[1:]:
        if line.startswith("## "):
            raw.append((line, []))
        elif raw:
            raw[-1][1].append(line)
        elif line.strip():
            prelude = True
    if prelude and any(line.startswith("### ") for line in lines):
        raise _refuse(lines[0], "text between the title and the first '## '")
    return lines[0], [_top_section(heading, body) for heading, body in raw]


def _top_section(heading: str, body: list[str]) -> TopSection:
    intro: list[str] = []
    sections: list[tuple[str, list[str]]] = []
    for line in body:
        if line.startswith("### "):
            sections.append((line, []))
        elif sections:
            sections[-1][1].append(line)
        else:
            intro.append(line)
    return TopSection(
        heading=heading,
        intro="\n".join(_strip_blank_ends(intro)),
        sections=[Section(h, _strip_blank_ends(b, start=False)) for h, b in sections],
    )


def github_anchor(heading: str) -> str:
    """GitHub's anchor for a heading's text (without the #s)."""
    lowered = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return lowered.replace(" ", "-")


def _relink(text: str) -> tuple[str, int]:
    """Relative links one folder deeper."""
    return RELATIVE_LINK.subn(lambda m: f"](../{m.group(1)})", text)


def _promoted(section: Section) -> str:
    return section.text.removeprefix("##")


def _stage_number(top: TopSection) -> int | None:
    stage = STAGE_HEADING.match(top.heading)
    return int(stage.group("stage")) if stage else None


# One work-package section: its stage, the section, its ID.
Found = tuple[int, Section, str]


def _collect(tops: list[TopSection]) -> dict[str, list[Found]]:
    """Every stage's `### ` sections in PROGRESS.md's order, grouped by ID."""
    by_id: dict[str, list[Found]] = {}
    for top in tops:
        stage = _stage_number(top)
        if stage is None:
            if top.sections and top.heading != STATUS_HEADING:
                raise _refuse(top.heading, "only a stage or the status has '### ' sections")
            continue
        for section in top.sections:
            title = TITLE.match(_promoted(section).split("\n", 1)[0])
            if title is None:
                raise _refuse(section.heading, "not a heading")
            identifier = entry_id(title.group("label"))
            if is_wp_id(identifier) and title.group("box") is None:
                raise _refuse(section.heading, "a work package starts with [ ], [~] or [x]")
            by_id.setdefault(identifier.lower(), []).append((stage, section, identifier))
    if not by_id:
        raise AlreadySplitError(_refuse("", "no '### ' work-package sections: already split"))
    return by_id


def _plan_entries(tops: list[TopSection], progress_dir: Path, plan: Plan) -> dict[str, str]:
    """Fill plan.files with the entry files; return each heading's anchor -> its new target."""
    anchors: dict[str, str] = {}
    kept: list[Found] = []
    for group in _collect(tops).values():
        with_text = [found for found in group if found[1].body]
        if len(with_text) > 1 or (not with_text and len(group) > 1):
            names = "; ".join(s.heading for _, s, _ in group)
            plan.conflicts.append(f"one ID, {len(group)} sections: {names}")
            continue
        chosen = with_text[0] if with_text else group[0]
        for _, other, _ in group:
            anchors[github_anchor(other.heading.removeprefix("### "))] = f"{chosen[2]}.md"
            if other is not chosen[1]:
                plan.dropped.append(other.heading)
        kept.append(chosen)
    position = {id(s): n for n, s in enumerate(s for top in tops for s in top.sections)}
    order_in_stage: Counter[int] = Counter()
    for stage, section, identifier in sorted(kept, key=lambda found: position[id(found[1])]):
        order_in_stage[stage] += ORDER_STEP
        body, relinked = _relink(_promoted(section))
        plan.relative_links += relinked
        line = f"<!-- progress: stage {stage}, order {order_in_stage[stage]} -->"
        plan.files[progress_dir / f"{identifier}.md"] = f"{body}\n\n{line}\n"
        plan.ids.append(identifier)
        if not is_wp_id(identifier):
            plan.slugged.append((identifier, section.heading))
    return anchors


def _plan_status(tops: list[TopSection], progress_dir: Path, plan: Plan) -> dict[str, str]:
    """Fill plan.files with the status files; return each heading's anchor -> its new target."""
    status = next((t for t in tops if t.heading == STATUS_HEADING), None)
    shared: list[str] = [status.intro] if status and status.intro else []
    lanes: dict[str, list[str]] = {name: [] for name in LANE_FILES.values()}
    shared_target = f"{STATUS_DIRNAME}/shared.md"
    anchors = {github_anchor(STATUS_HEADING.removeprefix("## ")): shared_target}
    plan.status = {"shared.md": [], **{name: [] for name in lanes}}
    for section in status.sections if status else []:
        named = {lane.upper() for lane in LANE_IN_HEADING.findall(section.heading)}
        name = LANE_FILES[named.pop()] if len(named) == 1 else "shared.md"
        text, relinked = _relink(section.text)
        plan.relative_links += relinked
        (shared if name == "shared.md" else lanes[name]).append(text)
        plan.status[name].append(section.heading)
        anchor = github_anchor(section.heading.removeprefix("### "))
        anchors[anchor] = f"{STATUS_DIRNAME}/{name}#{anchor}"  # a subsection keeps its anchor
    status_dir = progress_dir / STATUS_DIRNAME
    title = "# Current status: shared (the coordinator's file, D-208)"
    plan.files[status_dir / "shared.md"] = "\n\n".join([title, *shared]) + "\n"
    for lane, name in LANE_FILES.items():
        title = f"# Current status: lane {lane} (lane {lane}'s own file, D-208)"
        plan.files[status_dir / name] = "\n\n".join([title, *lanes[name]]) + "\n"
    return anchors


def fixed_page(title: str, tops: list[TopSection]) -> str:
    """PROGRESS.md after the split: no entries, only the page's frame."""
    blocks = [title, FIXED_INTRO, HOW_TO_HEADING, HOW_TO, STATUS_HEADING, STATUS_POINTER]
    for top in tops:
        if top.heading != STATUS_HEADING:
            blocks += [top.heading, *([top.intro] if top.intro else [])]
    return "\n\n".join(blocks) + "\n"


def _repo_files(repo: Path) -> list[Path]:
    if (repo / ".git").exists():
        listed = subprocess.run(  # noqa: S603 - fixed arguments, no shell
            ["git", "-C", str(repo), "ls-files", "-z"],  # noqa: S607 - git from PATH, dev tool
            capture_output=True,
            check=True,
        ).stdout.decode()
        candidates = [repo / name for name in listed.split("\0") if name]
    else:
        candidates = []
        for root, dirs, names in os.walk(repo):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            candidates += [Path(root) / n for n in names]
    return [
        p
        for p in candidates
        if (p.suffix in TEXT_SUFFIXES or p.name in TEXT_NAMES)
        and not set(p.relative_to(repo).parts) & SKIP_DIRS
        and p.relative_to(repo).as_posix() not in SKIP_FILES
        and p.is_file()
    ]


@dataclass
class _Relinker:
    """Rewrites one file's links to PROGRESS anchors (re.sub's callback), noting each."""

    where: str
    anchors: dict[str, str]
    stays: set[str]  # anchors still on the fixed page: the title, the stages, the session log
    plan: Plan

    def __call__(self, match: re.Match[str]) -> str:
        anchor, target = match.group("anchor"), self.anchors.get(match.group("anchor"))
        if target is None:
            if anchor not in self.stays:
                self.plan.links_unmappable.append(f"{self.where}: {match.group(0)}")
            return match.group(0)
        new = match.group("path").removesuffix("PROGRESS.md") + "progress/" + target
        self.plan.links_mapped.append(f"{self.where}: {match.group(0)} -> {new}")
        return new


def _plan_links(
    repo: Path, skip: tuple[Path, Path], anchors: dict[str, str], stays: set[str], plan: Plan
) -> None:
    """Point links at PROGRESS anchors to the new files; report what cannot be mapped."""
    progress_md, progress_dir = skip
    for path in _repo_files(repo):
        if path == progress_md or progress_dir in path.parents:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        where = path.relative_to(repo).as_posix()
        changed = ANCHOR_LINK.sub(_Relinker(where, anchors, stays, plan), text)
        plan.links_unmappable += [
            f"{where}: {m.group(0)} (a line number; the lines move)"
            for m in LINE_REFERENCE.finditer(text)
        ]
        if changed != text:
            plan.link_edits[path] = changed


def plan_split(
    progress_md: Path = PROGRESS, progress_dir: Path = PROGRESS_DIR, repo: Path = REPO
) -> Plan:
    """What --write would do, without writing anything."""
    plan = Plan()
    title, tops = parse(progress_md.read_text(encoding="utf-8"))
    anchors = _plan_entries(tops, progress_dir, plan)
    anchors.update(_plan_status(tops, progress_dir, plan))
    plan.progress = fixed_page(title, tops)
    stays = {github_anchor(title.removeprefix("# "))} | {
        github_anchor(t.heading.removeprefix("## ")) for t in tops if t.heading != STATUS_HEADING
    }
    _plan_links(repo, (progress_md, progress_dir), anchors, stays, plan)
    for path, content in plan.files.items():
        if path.exists():
            if path.read_text(encoding="utf-8") == content:
                plan.unchanged.append(path)
            else:
                plan.conflicts.append(f"{path.relative_to(repo)} exists with other content")
    return plan


def write(plan: Plan, progress_md: Path = PROGRESS) -> None:
    """Write a plan that has no conflicts."""
    if plan.conflicts:
        raise EntryError("refusing to write: " + "; ".join(plan.conflicts))
    for path, content in plan.files.items():
        if path not in plan.unchanged:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    for path, content in plan.link_edits.items():
        path.write_text(content, encoding="utf-8")
    progress_md.write_text(plan.progress, encoding="utf-8")


def _headings(headings: list[str]) -> str:
    return "; ".join(h.removeprefix("### ") for h in headings) or "(no subsections)"


def summary(plan: Plan) -> str:
    """The report --check prints."""
    entries = [p for p in plan.files if p.parent.name != STATUS_DIRNAME]
    lines = [
        (
            f"{len(entries)} progress files and {len(plan.files) - len(entries)} status files"
            f" ({len(plan.unchanged)} already in place)"
        ),
        f"IDs: {', '.join(plan.ids)}",
        f"slugged sections ({len(plan.slugged)}):",
        *(f"  {slug}.md  <- {heading}" for slug, heading in plan.slugged),
        f"dropped empty duplicate headings ({len(plan.dropped)}):",
        *(f"  {heading}" for heading in plan.dropped),
        "status:",
        *(f"  {name}: {_headings(hs)}" for name, hs in plan.status.items()),
        f"relative links given ../ in moved text: {plan.relative_links}",
        f"links to PROGRESS anchors rewritten ({len(plan.links_mapped)}):",
        *(f"  {link}" for link in plan.links_mapped),
        f"references it cannot map, left alone ({len(plan.links_unmappable)}):",
        *(f"  {link}" for link in plan.links_unmappable),
        f"conflicts ({len(plan.conflicts)}):",
        *(f"  {conflict}" for conflict in plan.conflicts),
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    """--check: report, write nothing. --write: split (refused when anything is wrong)."""
    if not argv or argv[0] not in ("--check", "--write"):
        sys.stdout.write("usage: python -m tooling.progress_split --check [--page] | --write\n")
        return 2
    try:
        plan = plan_split()
    except EntryError as error:
        sys.stderr.write(f"error: {error}\n")
        return 1
    sys.stdout.write(summary(plan))
    if argv[0] == "--check":
        if "--page" in argv:
            sys.stdout.write("\n--- PROGRESS.md after the split ---\n" + plan.progress)
        return 1 if plan.conflicts else 0
    try:
        write(plan)
    except EntryError as error:
        sys.stderr.write(f"error: {error}\n")
        return 1
    sys.stdout.write("written\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
