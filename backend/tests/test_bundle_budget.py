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
