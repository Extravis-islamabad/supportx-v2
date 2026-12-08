"""The pre-upgrade licence check (architecture.md §13.5, upgrade row; WP-013, WP-014b).

Helm runs it as a pre-upgrade hook in the NEW release's image, before anything changes: a release
dated after the licence's `maintenance_until` stops the upgrade with a plain message, and nothing
is changed. Recovery: import a renewed licence (a new licence file in the licence Secret), then
run the upgrade again (docs/deployment.md, "Upgrading: the licence check").

    python -m app.modules.licensing.upgrade_check

It reads the release date from `app.build_info` (fixed when the image is built, never from the
environment: lane C's #833 review), and only this from its environment, not the app's full
settings (a hook has no database or Keycloak): SUPPORTX_LICENCE_FILE, SUPPORTX_PROFILE and the
dev-core pair (dev and test profiles only, as in the app).

It passes, with a message saying why, when there is nothing it can hold the release against: no
licence file (subscription installs), no release date (dev images), or a licence the core refuses
(the installation is read-only either way, D-212, and an upgrade never makes that worse).
"""

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from app.build_info import is_dev_build, release_date
from app.modules.licensing.domain.licence import LicenceRejectedError, parse_licence
from app.modules.licensing.infra.onprem import LicenceCore, LicenceCoreVerifier, load_core

DEV_PROFILES = frozenset({"dev", "test"})


@dataclass(frozen=True)
class Outcome:
    """Whether the upgrade may go ahead, and the one line that says why."""

    allowed: bool
    message: str


def check(licence: Path | None, release: date | None, verifier: LicenceCoreVerifier) -> Outcome:
    """The decision for one licence file and one release date."""
    if licence is None or not licence.is_file():
        return Outcome(
            allowed=True,
            message="No licence file: the licence check is skipped. If this release is dated "
            "after the licence's maintenance_until, SupportX runs read-only once a licence is in "
            "place (maintenance_expired).",
        )
    if release is None:
        return Outcome(
            allowed=True, message="No release date in this image (a dev build): check skipped."
        )
    try:
        document = parse_licence(verifier.verify(licence.read_bytes()))
    except LicenceRejectedError as exc:
        return Outcome(
            allowed=True,
            message=f"The licence could not be verified ({exc.reason}). SupportX stays "
            "read-only after the upgrade, as before it, until a valid licence is imported; a "
            "release dated after that licence's maintenance_until stays read-only "
            "(maintenance_expired).",
        )
    release_day = datetime.combine(release, datetime.min.time(), tzinfo=UTC)
    term = document.entitlement.term
    until = None if term is None or term.maintenance_until is None else term.maintenance_until
    if document.entitlement.upgrade_allowed(release_day):
        named = "no end date" if until is None else f"until {_last_day(until)}"
        return Outcome(
            allowed=True, message=f"Release dated {release} is within maintenance ({named})."
        )
    assert until is not None  # noqa: S101 - upgrade_allowed is True without an end date
    return Outcome(
        allowed=False,
        message=f"This release is dated {release}, after the licence's maintenance_until "
        f"({_last_day(until)}). Nothing has been changed. Import a renewed licence, then run "
        "the upgrade again.",
    )


def _last_day(end: datetime) -> date:
    # The domain stores the instant after the last valid day.
    return (end - timedelta(days=1)).date()


def verifier_from(env: Mapping[str, str], core: LicenceCore | None) -> LicenceCoreVerifier:
    """The app's verifier, from the hook's environment (the dev core in dev and test only)."""
    # A dev BUILD and a dev profile: the profile alone is an operator's value (ADR-057).
    dev = is_dev_build() and env.get("SUPPORTX_PROFILE", "production") in DEV_PROFILES
    return LicenceCoreVerifier(
        core,
        allow_unsigned=dev,
        allow_dev_core=dev and env.get("SUPPORTX_LICENCE_ALLOW_DEV_CORE", "").lower() == "true",
        dev_public_key=env.get("SUPPORTX_LICENCE_DEV_PUBLIC_KEY") if dev else None,
    )


def run(env: Mapping[str, str], core: LicenceCore | None, release: date | None) -> Outcome:
    """Decide for this environment's licence file and the build's release date."""
    licence = env.get("SUPPORTX_LICENCE_FILE")
    return check(Path(licence) if licence else None, release, verifier_from(env, core))


def main() -> int:  # pragma: no cover - thin CLI over `run`
    """Print the outcome; exit 1 stops the Helm upgrade before any change."""
    outcome = run(os.environ, load_core(), release_date())
    stream = sys.stdout if outcome.allowed else sys.stderr
    stream.write(f"licence check: {outcome.message}\n")
    return 0 if outcome.allowed else 1


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    sys.exit(main())
