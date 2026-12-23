"""CI's Vite dev servers listen on 127.0.0.1 and are proven there before Playwright (PLAT-e2e-1).

Vite with no host binds to whatever `localhost` resolves to first, ::1 alone on some machines. The
Playwright container pins demo.localhost to 127.0.0.1, so the tenant-address journey got
ECONNREFUSED 127.0.0.1:5173 while every other spec passed (Stack smoke 51128979138, 12-22; #1070,
12-23). Every place under .github/ that starts Vite is found by pattern, never by a hand-kept list,
so a new e2e job can't start one without the pinned host and the probe.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GITHUB = ROOT / ".github"
READY = ROOT / "deploy" / "scripts" / "ci-vite-ready.sh"

# A Vite dev server started from CI: the apps' `dev` script through pnpm, or vite directly.
STARTS = re.compile(
    r"""pnpm\b[^\n#]*?\s(?:--filter|-F)\s+\S+\s+(?:run\s+)?dev\b"""
    r"""|pnpm\b[^\n#]*?\s(?:run\s+)?dev\s*(?:--|>|&|$)"""
    r"""|(?:^|[\s;&(])(?:npx\s+|pnpm\s+exec\s+)?vite(?:\s+(?:dev|serve|preview))?(?:\s|$)""",
    re.MULTILINE,
)


def _sources() -> dict[Path, str]:
    return {
        path: path.read_text(encoding="utf-8")
        for path in sorted(GITHUB.rglob("*"))
        if path.is_file() and path.suffix in {".yml", ".yaml", ".sh"}
    }


def _code_lines(text: str) -> list[tuple[int, str]]:
    """Lines that run something: YAML/shell comments are not starts."""
    return [
        (number, line)
        for number, line in enumerate(text.splitlines(), 1)
        if not line.lstrip().startswith("#")
    ]


def _starts() -> list[tuple[Path, int, str]]:
    return [
        (path, number, line)
        for path, text in _sources().items()
        for number, line in _code_lines(text)
        if STARTS.search(line)
    ]


def test_the_pattern_finds_every_known_start() -> None:
    """Never vacuous: stack smoke (both jobs), sign-in and the visual matrix start both apps."""
    found: dict[str, int] = {}
    for path, _, _ in _starts():
        found[path.name] = found.get(path.name, 0) + 1
    assert found.get("stack-smoke.yml", 0) >= 4
    assert found.get("signin.yml", 0) >= 2
    assert found.get("visual-matrix.yml", 0) >= 2
    for line in (
        "nohup pnpm --filter @supportx/console dev > ../console.log 2>&1 &",
        "pnpm -F @supportx/portal run dev",
        "(cd frontend/apps/console && npx vite --port 5173 &)",
        "pnpm exec vite preview",
    ):
        assert STARTS.search(line), line
    for line in ("pnpm --filter @supportx/e2e exec playwright test", "Test (Vitest, part)"):
        assert not STARTS.search(line), line


def test_every_vite_start_in_ci_pins_127_0_0_1() -> None:
    unpinned = [
        f"{path.relative_to(ROOT)}:{number}"
        for path, number, line in _starts()
        if not re.search(r"--host[ =]127\.0\.0\.1\b", line)
    ]
    assert unpinned == []


def test_every_file_that_starts_vite_proves_it_before_playwright() -> None:
    """The probe runs after the last start and before the first Playwright step, in each file."""
    by_file: dict[Path, list[int]] = {}
    for path, number, _ in _starts():
        by_file.setdefault(path, []).append(number)
    for path, numbers in by_file.items():
        lines = _code_lines(_sources()[path])
        probes = [n for n, line in lines if "deploy/scripts/ci-vite-ready.sh" in line]
        assert probes, f"{path.relative_to(ROOT)} starts Vite but never runs ci-vite-ready.sh"
        action = re.compile(r"uses: \./\.github/actions/playwright-in-image")
        playwright = [n for n, line in lines if action.search(line)]
        runs = [n for n in playwright if n > max(numbers)]
        assert runs, path
        # Each start block is followed by its own probe before the next Playwright run.
        for start in numbers:
            next_run = min((n for n in playwright if n > start), default=None)
            assert next_run is not None
            assert any(start < probe < next_run for probe in probes), (
                f"{path.relative_to(ROOT)}:{start} has no probe before Playwright at {next_run}"
            )
        # The old localhost-only readiness loop is gone: localhost reached ::1 and hid the gap.
        assert not re.search(r"http://localhost:517[34]/api/v1/ready", _sources()[path])


def test_the_probe_uses_the_containers_address_and_fails_the_step() -> None:
    """demo.localhost resolved to 127.0.0.1 is the real proof (coordinator, 12-23): an error, never
    a warning."""
    text = READY.read_text(encoding="utf-8")
    # No errexit: the failure branch must still print.
    assert not re.search(r"^set -[a-z]*e", text, re.MULTILINE)
    for url in ("http://127.0.0.1:5173/api/v1/ready", "http://127.0.0.1:5174/api/v1/ready"):
        assert url in text
    assert "--resolve demo.localhost:5173:127.0.0.1" in text
    assert "http://demo.localhost:5173/api/v1/ready" in text
    tail = text[text.index("::error") :]
    assert "::warning" not in text
    assert tail.rstrip().endswith("exit 1")
    # Service logs only through ci-log-lines.sh (the repository's job logs are public).
    direct = [
        line for line in tail.splitlines() if re.search(r"\b(cat|tail|head|less)\b[^|]*\.log", line)
    ]
    assert direct == []
    assert "ci-log-lines.sh" in tail
    # The container pins the same names to 127.0.0.1, so the probe and Playwright agree.
    run_sh = (GITHUB / "actions" / "playwright-in-image" / "run.sh").read_text(encoding="utf-8")
    assert "demo.localhost" in run_sh
    assert '--add-host "$name:127.0.0.1"' in run_sh
