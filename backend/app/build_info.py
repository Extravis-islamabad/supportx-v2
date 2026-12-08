"""Facts fixed when the image is built, never read from the environment (WP-013).

`RELEASE_DATE` is this release's date (YYYY-MM-DD). Release images get it from the Dockerfile's
RELEASE_DATE build argument, which rewrites this file before compiling (Nuitka compiles it in);
in a source checkout and in dev images it is None. It is deliberately not a setting: the chart
lets an operator set any SUPPORTX_* variable (app.extraEnv), so a setting could move the date
the licence's maintenance_until is held against (lane C's #833 review).
"""

from datetime import date

RELEASE_DATE: str | None = None


def is_dev_build() -> bool:
    """A build without a release date: a source checkout or an internal dev image.

    Only a dev build may accept unsigned licences or a dev build of the licence core, whatever
    the profile says: the profile is an operator's chart value (lane C's #833 review). The release
    pipeline (WP-014c) always sets RELEASE_DATE, so a release image is never a dev build.
    """
    return RELEASE_DATE is None


def release_date() -> date | None:
    """The release's date, or None in a dev build. A malformed value fails loudly at import."""
    return None if RELEASE_DATE is None else date.fromisoformat(RELEASE_DATE)
