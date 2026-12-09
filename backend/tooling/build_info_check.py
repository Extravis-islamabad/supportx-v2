"""`python -m tooling.build_info_check onprem|saas`: a built image's build constants are right.

The release pipeline (WP-014c) runs it inside every image it builds, before signing:
- an on-prem bundle image must carry LICENCE_FILE_REQUIRED and a RELEASE_DATE, so it always
  reads its signed licence file and is never a dev build (lane C: a flag without a date would
  otherwise have opened the unsigned path);
- a SaaS image must never carry LICENCE_FILE_REQUIRED (it reads the subscription plans).
Exit code 1, with one line saying what is wrong, refuses the build.
"""

import sys
from collections.abc import Sequence

from app import build_info

KINDS = ("onprem", "saas")


def problems(kind: str) -> list[str]:
    """What is wrong with this build for `kind` (empty: it is right)."""
    found: list[str] = []
    if kind == "onprem":
        if not build_info.LICENCE_FILE_REQUIRED:
            found.append("an on-prem image must set LICENCE_FILE_REQUIRED")
        if build_info.RELEASE_DATE is None:
            found.append("an on-prem image must set RELEASE_DATE")
        if build_info.is_dev_build():
            found.append("an on-prem image must never be a dev build")
    elif kind == "saas":
        if build_info.LICENCE_FILE_REQUIRED:
            found.append("a SaaS image must not set LICENCE_FILE_REQUIRED")
    else:
        found.append(f"kind must be one of {', '.join(KINDS)}")
    return found


def main(argv: Sequence[str]) -> int:
    """Print each problem; exit 1 if there is any."""
    if len(argv) != 1:
        sys.stderr.write(f"usage: python -m tooling.build_info_check {'|'.join(KINDS)}\n")
        return 2
    found = problems(argv[0])
    for problem in found:
        sys.stderr.write(f"build_info_check: {problem}\n")
    if not found:
        sys.stdout.write(f"build_info_check: {argv[0]} image ok\n")
    return 1 if found else 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    sys.exit(main(sys.argv[1:]))
