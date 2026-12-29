"""The visual matrix's step summary (deploy/scripts/visual-matrix-summary.py; lane C, 12-29).

A hand-made index.json in the spec's shape: three screens, English and Arabic, overlap, clipped,
sideways scroll and axe findings. The run page is public: the elements' own text never appears.
"""

import importlib.util
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "deploy" / "scripts"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), SCRIPTS / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


vm = _load("visual-matrix-summary")


def _shot(screen: str, lang: str, width: int, *warnings: str, axe: bool = False) -> dict[str, Any]:
    return {
        "file": f"{screen}__side__light__{lang}__{width}.jpg",
        "screen": screen,
        "layout": "side",
        "theme": "light",
        "lang": lang,
        "width": width,
        "url": f"/{screen}",
        "warnings": list(warnings),
        "axe": ["color-contrast"] if axe else [],
    }


INDEX = {
    "summary": {},
    "shots": [
        _shot("incidents", "en", 1440),
        _shot("incidents", "ar", 1280, "overlap:inc-save:Save secret|inc-cancel:Cancel"),
        _shot("incidents", "ar", 1440, "overlap:inc-save:Save secret|inc-cancel:Cancel"),
        _shot("dashboard", "en", 375, "clipped:dash-title:Quarterly numbers", "horizontal_scroll"),
        _shot("reports", "ar", 1440, axe=True),
        _shot("assets", "en", 1440),
    ],
}


def test_screens_with_findings_are_counted_worst_first() -> None:
    text = vm.summary(INDEX)
    table = text.split("#### Overlap")[0]
    assert "#### Screens with findings (3)" in table
    rows = [line for line in table.splitlines() if line.startswith("| `")]
    assert rows == [
        "| `incidents` | 3 | 2 | 2 | 0 | 0 | 0 |",
        "| `dashboard` | 1 | 1 | 0 | 1 | 1 | 0 |",
        "| `reports` | 1 | 0 | 0 | 0 | 0 | 1 |",
    ]
    assert "`assets`" not in text  # a clean screen is left out


def test_each_finding_names_its_elements_languages_and_widths_rtl_first() -> None:
    text = vm.summary(INDEX)
    assert "#### Overlap and clipped text (2; right to left: 1)" in text
    after = text.split("#### Overlap")[1].splitlines()
    rows = [line for line in after if line.startswith(("| overlap", "| clipped"))]
    assert rows == [
        "| overlap | `inc-save ↔ inc-cancel` | `incidents` | **ar** | side | 1280, 1440 |",
        "| clipped | `dash-title` | `dashboard` | en | side | 375 |",
    ]


def test_the_pages_own_text_never_reaches_the_public_summary() -> None:
    text = vm.summary(INDEX)
    for words in ("Save secret", "Cancel", "Quarterly", "numbers"):
        assert words not in text
    # A `|` inside an element's text never surfaces as a name.
    assert vm.finding("overlap:a:x|leak|b:y") == ("overlap", "a ↔ b")


def test_a_clean_run_says_so_and_long_lists_are_capped() -> None:
    clean = {"shots": [_shot("incidents", "en", 1440)]}
    assert vm.summary(clean).strip() == (
        "No overlap, clipped text, sideways scroll or accessibility finding."
    )
    many = {
        "shots": [
            _shot(f"s{n:03}", "en", 1440, f"clipped:el-{n}:t") for n in range(vm.ROWS_MAX + 5)
        ]
    }
    text = vm.summary(many)
    assert "…and 5 more rows: see index.json in the artifact." in text


def test_the_script_prints_the_summary_of_a_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "index.json"
    path.write_text(json.dumps(INDEX), encoding="utf-8")
    assert vm.main(["visual-matrix-summary.py", str(path)]) == 0
    assert "#### Screens with findings (3)" in capsys.readouterr().out
    assert vm.main(["visual-matrix-summary.py"]) == 2
