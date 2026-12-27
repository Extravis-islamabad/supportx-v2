"""Release flags through OpenFeature, read from settings (ADR-058).

`configure(settings)` builds the in-process provider at start-up; `values()` gives every
registered flag's value; `enabled(code)` one flag's. A code the registry doesn't know is False.
There is no flag service and no network call, so SaaS, on-prem and air-gapped behave alike.

Only the API process configures the provider (the system module's start). A worker that reads a
flag must call `configure(settings)` in its own start first; until then every flag reads as its
registry default (lane B's #932 review).
"""

from collections.abc import Callable

from openfeature import api
from openfeature.provider.in_memory_provider import InMemoryFlag, InMemoryProvider

from app.core.config import Settings
from app.core.errors import NotFound
from app.core.logging import get_logger
from app.shared.release_flags.registry import BY_CODE, FLAGS, ReleaseFlag

__all__ = ["FLAGS", "ReleaseFlag", "configure", "enabled", "released", "values"]

# Our own OpenFeature domain, so nothing else in the process can swap this provider.
DOMAIN = "supportx-release-flags"
_log = get_logger(__name__)


def _flag(value: bool) -> InMemoryFlag[bool]:  # noqa: FBT001 - a flag's value
    return InMemoryFlag("on" if value else "off", {"on": True, "off": False})


def configure(settings: Settings) -> None:
    """Build the provider from settings: the registry's defaults, overridden by the setting."""
    unknown = sorted(set(settings.release_flags) - set(BY_CODE))
    if unknown:
        # Ignored, never an error: a value for a flag that was removed (its work shipped).
        _log.warning("release_flags_unknown_codes", codes=unknown)
    flags = {
        flag.code: _flag(settings.release_flags.get(flag.code, flag.default)) for flag in FLAGS
    }
    api.set_provider(InMemoryProvider(flags), domain=DOMAIN)


def enabled(code: str) -> bool:
    """One flag's value; False for a code the registry doesn't know, or before `configure`."""
    flag = BY_CODE.get(code)
    if flag is None:
        return False
    return api.get_client(domain=DOMAIN).get_boolean_value(code, flag.default)


def values() -> dict[str, bool]:
    """Every registered flag's value, by code."""
    return {flag.code: enabled(flag.code) for flag in FLAGS}


def released(code: str) -> Callable[[], None]:
    """A route dependency: the route answers 404 `not_found` while flag `code` is off.

    Unfinished work is hidden on the server too, not only in the UI (ADR-058: "the server can
    hide an API"): to a caller the route doesn't exist yet. It is a release check, never a
    licence one; entitlements keep their own guard beside it (rule 5f).
    """

    def check() -> None:
        if not enabled(code):
            raise NotFound

    return check
