"""The first-load budget check (REQ-PRT-023): what it counts and when it fails."""

from pathlib import Path

import pytest

from tooling import bundle_budget


def _dist(tmp_path: Path, big: int) -> Path:
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "index-a.js").write_bytes(b"x" * 10)
    (tmp_path / "assets" / "vendor-b.js").write_bytes(bytes(range(256)) * big)
    (tmp_path / "assets" / "Later-c.js").write_bytes(bytes(range(256)) * 999)  # a route chunk
    (tmp_path / "theme-boot.js").write_bytes(b"y")
    (tmp_path / "index.html").write_text(
        '<script src="/portal/theme-boot.js"></script>'
        '<script type="module" src="/portal/assets/index-a.js"></script>'
        '<link rel="modulepreload" href="/portal/assets/vendor-b.js">',
        encoding="utf-8",
    )
    return tmp_path


def test_it_counts_what_index_html_loads_and_preloads_never_route_chunks(tmp_path: Path) -> None:
    sizes = bundle_budget.first_load(_dist(tmp_path, 4))
    assert set(sizes) == {
        "/portal/theme-boot.js",
        "/portal/assets/index-a.js",
        "/portal/assets/vendor-b.js",
    }


def test_it_fails_over_the_budget_and_passes_within(tmp_path: Path) -> None:
    dist = _dist(tmp_path, 4)
    total = sum(bundle_budget.first_load(dist).values())
    assert bundle_budget.check(dist, total)[0]
    ok, report = bundle_budget.check(dist, total - 1)
    assert not ok
    assert "OVER" in report


def test_a_file_named_but_missing_stops_it(tmp_path: Path) -> None:
    dist = _dist(tmp_path, 1)
    (dist / "assets" / "vendor-b.js").unlink()
    with pytest.raises(SystemExit, match="not in the build"):
        bundle_budget.first_load(dist)


def test_arabic_or_urdu_labels_in_the_first_load_are_named(tmp_path: Path) -> None:
    """REQ-PRT-023 (lane C's labels split): Arabic and Urdu load on demand, never up front."""
    dist = _dist(tmp_path, 1)
    assert bundle_budget.forbidden_in(dist, "portal") == []
    arabic = bundle_budget.FORBIDDEN["portal"][0][1]
    (dist / "assets" / "vendor-b.js").write_text(f"const ar = {{x: '{arabic}'}}", encoding="utf-8")
    assert bundle_budget.forbidden_in(dist, "portal") == ["Arabic labels"]
    # A route chunk may carry them: it is not part of the first load.
    (dist / "assets" / "vendor-b.js").write_text("const en = 1", encoding="utf-8")
    (dist / "assets" / "Later-c.js").write_text(arabic, encoding="utf-8")
    assert bundle_budget.forbidden_in(dist, "portal") == []


def test_the_markers_are_real_labels() -> None:
    """The markers must stay labels the build would carry, or the check could never fail."""
    root = Path(__file__).resolve().parents[2] / "frontend/packages/labels/src/resources/shared"
    ar = (root / "ar.ts").read_text(encoding="utf-8")
    ur = (root / "ur.ts").read_text(encoding="utf-8")
    (_, arabic), (_, urdu), (_, console_only) = bundle_budget.FORBIDDEN["portal"]
    assert arabic in ar
    assert urdu in ur
    # WP-066 S2a: an English label of a console-only module (audit), never in the portal's first.
    audit = Path(__file__).resolve().parents[2] / "frontend/packages/labels/src/resources/audit"
    assert console_only in (audit / "en.ts").read_text(encoding="utf-8")
