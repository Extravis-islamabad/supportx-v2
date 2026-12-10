"""Facts fixed when the image is built, never read from the environment (WP-013).

`RELEASE_DATE` is this release's date (YYYY-MM-DD). Release images get it from the Dockerfile's
RELEASE_DATE build argument, which rewrites this file before compiling (Nuitka compiles it in);
in a source checkout and in dev images it is None. It is deliberately not a setting: the chart
lets an operator set any SUPPORTX_* variable (app.extraEnv), so a setting could move the date
the licence's maintenance_until is held against (lane C's #833 review).

`LICENCE_FILE_REQUIRED` is set by the on-prem bundle build only (WP-014c's release blocker,
ADR-057): the installation then always reads its signed licence file, whatever an operator
configures, so it can never switch to the subscription provider and write its own plan rows.
SaaS images leave it False.
"""

from datetime import date

RELEASE_DATE: str | None = None
LICENCE_FILE_REQUIRED: bool = False


def is_dev_build() -> bool:
    """A build without a release date: a source checkout or an internal dev image.

    Only a dev build may accept unsigned licences or a dev build of the licence core, whatever
    the profile says: the profile is an operator's chart value (lane C's #833 review). The release
    pipeline (WP-014c) always sets RELEASE_DATE, so a release image is never a dev build. An
    on-prem build is never one either, whatever its date (lane C): without this, a bundle built
    with the flag but no date would open the unsigned path again.
    """
    return RELEASE_DATE is None and not LICENCE_FILE_REQUIRED


def licence_file_required() -> bool:
    """Whether this build must use its signed licence file (the on-prem bundle)."""
    return LICENCE_FILE_REQUIRED


def release_date() -> date | None:
    """The release's date, or None in a dev build. A malformed value fails loudly at import."""
    return None if RELEASE_DATE is None else date.fromisoformat(RELEASE_DATE)
