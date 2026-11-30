"""ADR-054 condition 6: the platform audit chain is read only by the integrity job and the CLI.

No HTTP route reaches it: no API module refers to its tables, its definers or its service, and no
route path names it. The screen is a PROGRESS follow-up (ADR-054).
"""

from pathlib import Path

from app.main import create_app

APP = Path(__file__).resolve().parents[1] / "app"
NAMES = ("platform_audit", "platform_chain")


def test_no_api_module_reads_the_platform_chain() -> None:
    for module in sorted(APP.glob("modules/*/api/**/*.py")):
        source = module.read_text(encoding="utf-8")
        assert not any(name in source for name in NAMES), module


def test_no_route_path_names_it() -> None:
    paths = [getattr(r, "path", "") for r in create_app().routes]
    assert not [p for p in paths if "platform-audit" in p or "platform_audit" in p]
