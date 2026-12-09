# ruff: noqa: INP001 - a standalone script (release.yml runs it by path)
"""Check the release workflow's inputs and print them as step outputs (WP-014c S2).

    VERSION=1.2.3 RELEASE_DATE_INPUT=2026-12-09 python3 deploy/release/release_inputs.py

The inputs arrive through the environment, never through `${{ }}` inside a script, and leave
only after this check: `version` is x.y.z (it names image tags and bundle files),
`release_date` is a real YYYY-MM-DD or empty (today, UTC; it becomes the image's RELEASE_DATE,
held against the licence's maintenance date). Anything else fails the run. Standard library only.
"""

import os
import re
import sys
from datetime import UTC, date, datetime

VERSION = re.compile(r"^(0|[1-9]\d{0,3})\.(0|[1-9]\d{0,3})\.(0|[1-9]\d{0,3})$")
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def outputs(version: str, release_date: str, today: date | None = None) -> dict[str, str]:
    """The checked inputs; raises SystemExit with one line on a bad one."""
    if not VERSION.fullmatch(version):
        msg = "release: version must be x.y.z"
        raise SystemExit(msg)
    if not release_date:
        release_date = (today or datetime.now(UTC).date()).isoformat()
    if not DAY.fullmatch(release_date):
        msg = "release: release_date must be YYYY-MM-DD"
        raise SystemExit(msg)
    try:
        date.fromisoformat(release_date)
    except ValueError:
        msg = "release: release_date is not a real date"
        raise SystemExit(msg) from None
    return {"version": version, "release_date": release_date}


if __name__ == "__main__":
    found = outputs(os.environ.get("VERSION", ""), os.environ.get("RELEASE_DATE_INPUT", ""))
    sys.stdout.write("".join(f"{key}={value}\n" for key, value in found.items()))
