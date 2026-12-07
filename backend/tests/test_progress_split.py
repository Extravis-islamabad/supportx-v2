"""The D-208 split of docs/PROGRESS.md loses nothing, runs twice safely and fixes links."""

import re
from collections import Counter
from pathlib import Path

import pytest

from tests import test_docs_entries
from tooling import progress_entries, progress_split
from tooling.docs_entries import EntryError
from tooling.progress_entries import entry_id, parse_entry
from tooling.progress_split import AlreadySplitError, github_anchor, plan_split, write


def _source() -> str:
    """The real PROGRESS.md; once split, the view rendered from the real files (same text)."""
    if progress_entries.is_split():
        return progress_entries.render()
    return progress_entries.PROGRESS.read_text(encoding="utf-8")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A throwaway repo holding a copy of PROGRESS.md and a page linking to its anchors."""
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "PROGRESS.md").write_text(_source(), encoding="utf-8")
    return tmp_path


def _split(repo: Path) -> progress_split.Plan:
    plan = plan_split(repo / "docs" / "PROGRESS.md", repo / "docs" / "progress", repo)
    write(plan, repo / "docs" / "PROGRESS.md")
    return plan


def _render(repo: Path) -> str:
    return progress_entries.render(repo / "docs" / "PROGRESS.md", repo / "docs" / "progress")


def _expected(source: str, dropped: list[str]) -> str:
    """The source as the view shows it: a blank line before every heading, stray duplicate
    headings gone, and the lanes' status subsections after the shared ones (lane A, B, C)."""
    text = re.sub(r"(?<=[^\n])\n(?=#{2,3} )", "\n\n", source.rstrip("\n") + "\n")
    for heading in dropped:
        text = text.replace(f"\n{heading}\n\n", "\n", 1)
    start = text.index("## Current status\n")
    end = text.index("\n## ", start + 1) + 1
    status = text[start:end].rstrip("\n")
    parts = re.split(r"\n\n(?=### )", status)
    lanes: dict[str, list[str]] = {"A": [], "B": [], "C": []}
    shared = []
    for part in parts:
        named = {
            m.upper() for m in re.findall(r"\blane ([ABC])\b", part.split("\n")[0], re.IGNORECASE)
        }
        if part.startswith("### ") and len(named) == 1:
            lanes[named.pop()].append(part)
        else:
            shared.append(part)
    moved = "\n\n".join(shared + lanes["A"] + lanes["B"] + lanes["C"])
    return text[:start] + moved + "\n\n" + text[end:]


def test_the_split_view_renders_the_original_text_with_nothing_lost(repo: Path) -> None:
    source = _source()
    assert "](../" not in source  # so undoing the moved files' ../ below is exact
    plan = _split(repo)
    rendered = _render(repo).replace("](../", "](")
    assert rendered == _expected(source, plan.dropped)
    # Line for line, as a second check that does not depend on _expected's reordering.
    lines = Counter(line for line in source.split("\n") if line.strip())
    lines.subtract(line for line in rendered.split("\n") if line.strip())
    lines.subtract(plan.dropped)
    assert +lines == Counter()
    assert -lines == Counter()


def test_each_file_is_its_section_with_the_heading_promoted(repo: Path) -> None:
    source = _source()
    plan = _split(repo)
    progress_dir = repo / "docs" / "progress"
    found = progress_entries.entries(progress_dir)
    assert [e.id for e in found if e.stage == 0][:2] == ["WP-001", "WP-002"]
    assert len(found) == len(plan.ids) >= 70
    for entry in found:
        assert entry.section.split("\n", 1)[0] in source
        heading = entry.text.split("\n", 1)[0]
        assert heading.startswith("# ")
        assert not heading.startswith("## ")
    wp014b = (progress_dir / "WP-014b.md").read_text(encoding="utf-8")
    assert "[deployment.md](../deployment.md)" in wp014b  # one folder deeper
    assert (progress_dir / "status" / "lane-b.md").read_text(encoding="utf-8").count("### ") >= 1


def test_the_page_left_behind_is_fixed_and_holds_no_entries(repo: Path) -> None:
    _split(repo)
    page = (repo / "docs" / "PROGRESS.md").read_text(encoding="utf-8")
    assert not re.search(r"^### ", page, re.MULTILINE)
    assert not re.search(r"^- \*\*|^\s*- \[[ x~]\]", page, re.MULTILINE)
    assert "## How to update progress" in page
    assert "make progress" in page
    assert re.search(r"^## Stage 0", page, re.MULTILINE)
    assert re.search(r"^## Stage 1", page, re.MULTILINE)
    assert "## Session log" in page


def test_the_docs_guards_pass_on_the_split_and_catch_a_bad_file(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The D-208 guards in test_docs_entries.py, which skip until the real split, on a copy."""
    _split(repo)
    progress_dir = repo / "docs" / "progress"
    monkeypatch.setattr(progress_entries, "PROGRESS", repo / "docs" / "PROGRESS.md")
    monkeypatch.setattr(progress_entries, "PROGRESS_DIR", progress_dir)
    test_docs_entries.test_progress_page_holds_no_work_packages_or_status_lines()
    test_docs_entries.test_every_progress_file_is_well_formed_and_named_after_its_id()
    test_docs_entries.test_the_status_folder_holds_only_the_lanes_and_the_shared_file()
    (progress_dir / "WP-999.md").write_text(
        "# [ ] WP-998 — wrong name\n\n<!-- progress: stage 1, order 5 -->\n", encoding="utf-8"
    )
    with pytest.raises(EntryError, match="the heading's ID is WP-998"):
        test_docs_entries.test_every_progress_file_is_well_formed_and_named_after_its_id()
    (progress_dir / "WP-999.md").unlink()
    (progress_dir / "status" / "lane-d.md").write_text("# Lane D\n", encoding="utf-8")
    with pytest.raises(AssertionError):
        test_docs_entries.test_the_status_folder_holds_only_the_lanes_and_the_shared_file()
    (progress_dir / "status" / "lane-d.md").unlink()
    page = repo / "docs" / "PROGRESS.md"
    page.write_text(page.read_text(encoding="utf-8") + "\n### [ ] WP-997 — here\n", "utf-8")
    with pytest.raises(AssertionError, match=re.escape("docs/progress/<ID>.md")):
        test_docs_entries.test_progress_page_holds_no_work_packages_or_status_lines()


def test_it_runs_twice_safely_and_refuses_once_split(repo: Path) -> None:
    source = _source()
    _split(repo)
    progress_md = repo / "docs" / "PROGRESS.md"
    after = {p: p.read_bytes() for p in (repo / "docs").rglob("*.md")}
    with pytest.raises(AlreadySplitError):
        plan_split(progress_md, repo / "docs" / "progress", repo)
    progress_md.write_text(source, encoding="utf-8")  # the same input again
    again = plan_split(progress_md, repo / "docs" / "progress", repo)
    assert not again.conflicts
    assert set(again.unchanged) == set(again.files)
    write(again, progress_md)
    assert {p: p.read_bytes() for p in (repo / "docs").rglob("*.md")} == after


def test_it_refuses_to_overwrite_a_file_with_other_content(repo: Path) -> None:
    progress_md = repo / "docs" / "PROGRESS.md"
    source = progress_md.read_text(encoding="utf-8")
    edited = repo / "docs" / "progress" / "WP-001.md"
    edited.parent.mkdir()
    edited.write_text("# [x] WP-001 — changed\n", encoding="utf-8")
    plan = plan_split(progress_md, repo / "docs" / "progress", repo)
    assert any("WP-001.md exists with other content" in c for c in plan.conflicts)
    with pytest.raises(EntryError, match="refusing to write"):
        write(plan, progress_md)
    assert progress_md.read_text(encoding="utf-8") == source
    assert sorted(p.name for p in edited.parent.iterdir()) == ["WP-001.md"]


def test_two_sections_with_text_and_one_id_are_refused(tmp_path: Path) -> None:
    progress_md = tmp_path / "PROGRESS.md"
    progress_md.write_text(
        "# P\n\n## Stage 0: x\n\n### [ ] WP-001 — a\nOne.\n\n### [x] WP-001 — b\nTwo.\n",
        encoding="utf-8",
    )
    plan = plan_split(progress_md, tmp_path / "progress", tmp_path)
    assert plan.conflicts == ["one ID, 2 sections: ### [ ] WP-001 — a; ### [x] WP-001 — b"]


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("### [ ] WP-059a — a", "### [x] WP-059A — b"),  # IDs differing only by case
        ("### [ ] WP-059a — a", "### wp-059a — b"),  # a slug equal to a WP ID, lower-cased
    ],
)
def test_ids_differing_only_by_case_are_one_id(tmp_path: Path, first: str, second: str) -> None:
    """Lane C's #771 review: case-insensitive file systems (APFS here) would put both in one file,
    the second silently overwriting the first, so they count as one ID and are refused."""
    progress_md = tmp_path / "PROGRESS.md"
    progress_md.write_text(
        f"# P\n\n## Stage 0: x\n\n{first}\nOne.\n\n{second}\nTwo.\n", encoding="utf-8"
    )
    plan = plan_split(progress_md, tmp_path / "progress", tmp_path)
    assert plan.conflicts == [f"one ID, 2 sections: {first}; {second}"]


def test_links_to_progress_anchors_point_at_the_new_files(repo: Path) -> None:
    source = _source()
    wp_heading = next(line for line in source.split("\n") if line.startswith("### [~] WP-014b "))
    lane_b = next(
        line for line in source.split("\n") if line.startswith("### ") and "lane B security" in line
    )
    anchor = github_anchor(wp_heading.removeprefix("### "))
    lane_anchor = github_anchor(lane_b.removeprefix("### "))
    guide = repo / "docs" / "guides" / "x.md"
    guide.parent.mkdir()
    guide.write_text(
        f"[a](../PROGRESS.md#{anchor}) [b](docs/PROGRESS.md#{lane_anchor})"
        " [c](../PROGRESS.md#current-status) [d](../PROGRESS.md#stage-1-planned-work-packages)"
        " [e](../PROGRESS.md#no-such-heading) see PROGRESS.md:12-20\n",
        encoding="utf-8",
    )
    plan = _split(repo)
    assert guide.read_text(encoding="utf-8") == (
        f"[a](../progress/WP-014b.md) [b](docs/progress/status/lane-b.md#{lane_anchor})"
        " [c](../progress/status/shared.md) [d](../PROGRESS.md#stage-1-planned-work-packages)"
        " [e](../PROGRESS.md#no-such-heading) see PROGRESS.md:12-20\n"
    )
    assert plan.links_unmappable == [
        "docs/guides/x.md: ../PROGRESS.md#no-such-heading",
        "docs/guides/x.md: PROGRESS.md:12-20 (a line number; the lines move)",
    ]
    assert len(plan.links_mapped) == 3


@pytest.mark.parametrize(
    ("label", "identifier"),
    [
        ("WP-014b — Deployment part 2 (D-038)", "WP-014b"),
        ("WP-020b-FIX — WP-020b QA findings", "WP-020b-FIX"),
        ("WP-M1..M7 — Mobile app", "WP-M1-M7"),
        ("WP-060a, WP-060b — Knowledge V1", "WP-060a"),
        ("WP-062b (surveys) — Survey admin", "WP-062b"),
        ("Survey engine (lane A, 2026-11-30)", "survey-engine"),
        ("BRAND — SupportX branding", "brand"),
        ("Release 1 audit, batch 2 (lane B)", "release-1-audit-batch-2"),
        ("Planned after WP-020 (sequence)", "planned-after-wp-020"),
    ],
)
def test_the_file_name_rule(label: str, identifier: str) -> None:
    assert entry_id(label) == identifier


@pytest.mark.parametrize(
    ("name", "text", "problem"),
    [
        ("WP-002.md", "# [x] WP-001 — a\n\nB.\n\n<!-- progress: stage 0, order 10 -->\n", "is WP"),
        ("WP-001.md", "# WP-001 — a\n\nB.\n\n<!-- progress: stage 0, order 10 -->\n", "starts"),
        ("WP-001.md", "# [x] WP-001 — a\n\nB.\n", "the last line is"),
        ("WP-001.md", "## [x] WP-001 — a\n\n<!-- progress: stage 0, order 1 -->\n", "first line"),
    ],
)
def test_a_malformed_progress_file_is_refused_with_the_reason(
    tmp_path: Path, name: str, text: str, problem: str
) -> None:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    with pytest.raises(EntryError, match=re.escape(problem)):
        parse_entry(path)


def test_the_check_runs_on_the_current_progress_page() -> None:
    """Ungated: stays runnable as main changes; once split, it says so instead."""
    if progress_entries.is_split():
        with pytest.raises(AlreadySplitError):
            plan_split()
        return
    plan = plan_split()  # reads the real files, writes nothing
    assert not plan.conflicts, plan.conflicts
    assert len(plan.ids) >= 70
    assert not plan.unchanged


def test_the_command_lines(capsys: pytest.CaptureFixture[str]) -> None:
    """--check writes nothing and exits 0 before the split (1 after it); bad usage exits 2."""
    assert progress_split.main([]) == 2
    assert progress_entries.main(["nope"]) == 2
    assert progress_entries.main(["check"]) == 0
    split = progress_entries.is_split()
    assert progress_split.main(["--check", "--page"]) == (1 if split else 0)
    out = capsys.readouterr().out
    if not split:
        assert "## How to update progress" in out
        assert "conflicts (0):" in out
