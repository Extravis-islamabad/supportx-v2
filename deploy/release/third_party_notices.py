# ruff: noqa: INP001 - a standalone script (`make notices` runs it by path)
r"""The offline bundle's THIRD-PARTY-NOTICES (WP-014c S3; lane B's review of #867).

    uv run --project backend python deploy/release/third_party_notices.py > \\
        deploy/release/THIRD-PARTY-NOTICES

What our own images ship that asks for its notice to travel with it:
- the DB-IP Lite city database's CC BY 4.0 attribution (D-170);
- the SIL Open Font License text of each bundled font package (D-137);
- every NOTICE file of the backend's runtime (non-dev) Python dependencies (Apache-2.0 asks
  for these).

The third-party container images carry their own notices inside them. The file is committed;
`tests/test_third_party_notices.py` fails when it is out of date (a dependency added or bumped).
Standard library only, run in the backend's environment (it reads installed packages).
"""

import os
import subprocess
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UV = os.environ.get("UV", "uv")  # `make notices` runs under uv, so it is on PATH
FONTS = ("inter", "noto-sans-arabic", "noto-nastaliq-urdu")
DB_IP = (
    "IP geolocation by DB-IP (https://db-ip.com): the DB-IP Lite city database, licensed\n"
    "under the Creative Commons Attribution 4.0 International License\n"
    "(https://creativecommons.org/licenses/by/4.0/). Used to show an approximate sign-in place."
)


def _runtime_packages() -> set[str]:
    out = subprocess.run(  # noqa: S603 - uv, our arguments
        [UV, "export", "--no-dev", "--format", "requirements-txt", "--no-hashes"],
        cwd=ROOT / "backend", check=True, capture_output=True, text=True,
    ).stdout  # fmt: skip
    return {
        line.split("==", 1)[0].strip().lower().replace("_", "-")
        for line in out.splitlines()
        if "==" in line and not line.startswith(("#", " "))
    }


def _python_notices() -> list[tuple[str, str]]:
    wanted = _runtime_packages()
    found: list[tuple[str, str]] = []
    for dist in metadata.distributions():
        name = dist.metadata["Name"].lower().replace("_", "-")
        if name not in wanted:
            continue
        for file in sorted(dist.files or [], key=str):
            if file.name.upper().startswith("NOTICE"):
                text = file.read_text(encoding="utf-8").strip()
                found.append((f"{name} {dist.version}", text))
    return sorted(found)


def _font_licences() -> list[tuple[str, str]]:
    store = ROOT / "frontend" / "node_modules" / ".pnpm"
    found = []
    for font in FONTS:
        matches = sorted(
            store.glob(f"@fontsource+{font}@*/node_modules/@fontsource/{font}/LICENSE")
        )
        if not matches:
            msg = f"third_party_notices: @fontsource/{font} is not installed (pnpm install)"
            raise SystemExit(msg)
        version = matches[-1].parents[3].name.rsplit("@", 1)[-1]
        found.append(
            (f"@fontsource/{font} {version}", matches[-1].read_text(encoding="utf-8").strip())
        )
    return found


def notices() -> str:
    """The whole file."""
    parts = [
        "THIRD-PARTY NOTICES for SupportX (Extravis)",
        "",
        (
            "SupportX itself is proprietary (LicenseRef-Extravis-Proprietary). It includes the "
            "third-party components below, whose notices are reproduced here as their licences "
            "ask. The third-party container images in this bundle carry their own notices "
            "inside them."
        ),
    ]

    def section(title: str, body: str) -> None:
        parts.extend(["", "=" * 78, title, "=" * 78, "", body])

    section("DB-IP Lite (CC BY 4.0)", DB_IP)
    for name, text in _font_licences():
        section(f"{name} (SIL Open Font License 1.1)", text)
    for name, text in _python_notices():
        section(f"{name} (NOTICE)", text)
    return "\n".join(parts) + "\n"


if __name__ == "__main__":
    sys.stdout.write(notices())
