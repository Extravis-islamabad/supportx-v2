"""Facts fixed when the image is built, never read from the environment (WP-013).

`RELEASE_DATE` is this release's date (YYYY-MM-DD). Release images get it from the Dockerfile's
RELEASE_DATE build argument, which rewrites this file before compiling (Nuitka compiles it in);
in a source checkout and in dev images it is None. It is deliberately not a setting: the chart
lets an operator set any SUPPORTX_* variable (app.extraEnv), so a setting could move the date
the licence's maintenance_until is held against (lane C's #833 review).
"""

from datetime import date

RELEASE_DATE: str | None = None


def release_date() -> date | None:
    """The release's date, or None in a dev build. A malformed value fails loudly at import."""
    return None if RELEASE_DATE is None else date.fromisoformat(RELEASE_DATE)
