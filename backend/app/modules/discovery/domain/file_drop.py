"""A file drop's settings: a closed list of keys with bounded values (WP-065 I2; ADR-059). No I/O.

A file drop reads one CSV or Excel file from an HTTPS address. Its settings are stored, answered
and kept in field history for good, so nothing secret may land in them: no user name or password
in the address and no query string (a signed URL's token is a secret too; lane B's I2 condition
4, refused rather than redacted). Authentication goes through the write-only credential, and
that credential is bound to the address's origin: a new scheme, host or port clears it, so a
re-pointed address never receives the old token (lane B's I2 condition 1).

The file is read by the shared sheet reader (app/shared/sheets), never a second parser: its
first sheet, and a CSV's delimiter detected (comma, semicolon or tab). So there is no sheet or
delimiter setting; the header row and the text encoding are the drop's own (lane B, 12-24).

SFTP is not offered: it needs an SSH library outside the approved stack (CLAUDE.md §3), which
waits for the product owner (coordinator, 12-24).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import SplitResult, urlsplit

URL_MAX = 2048
HEADER_ROW_MIN = 1
HEADER_ROW_MAX = 1000

FORMATS = ("csv", "xlsx")
# The encodings an export from a Windows or Arabic-locale tool arrives in; Python codec names.
ENCODINGS = ("utf-8", "utf-8-sig", "windows-1256", "iso-8859-1")

KEYS = ("url", "format", "header_row", "encoding")
REQUIRED = ("url", "format")
DEFAULTS: Mapping[str, object] = {"header_row": 1, "encoding": "utf-8"}

SETTING_INVALID = "import_source_setting_invalid"
SETTING_REQUIRED = "import_source_setting_required"
URL_INVALID = "import_source_url_invalid"
URL_QUERY_NOT_ALLOWED = "import_source_url_query_not_allowed"
SETTINGS_NOT_ALLOWED = "import_source_settings_not_allowed"  # same code as discovery's own

_HTTPS_PORT = 443


@dataclass(frozen=True)
class SettingProblem:
    """A settings key (or "settings" for an unknown one) and its labelled reason."""

    key: str
    code: str


@dataclass(frozen=True)
class Origin:
    """Where a credential may be sent: scheme, lower-cased host and the effective port."""

    scheme: str
    host: str
    port: int


def _split(url: str) -> SplitResult | None:
    try:
        parts = urlsplit(url)
        _ = parts.port  # raises ValueError on a port out of range or not a number
    except ValueError:
        return None
    return parts


def url_problem(url: object) -> str | None:
    """Why an address is refused, or None: https, a host, no user info, query or fragment."""
    # urlsplit drops tab, CR and LF silently: whitespace and control characters are refused,
    # never cleaned, so the address checked is the address stored.
    if (
        not isinstance(url, str)
        or not url
        or len(url) > URL_MAX
        or any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in url)  # noqa: PLR2004 - C0 and DEL
    ):
        return URL_INVALID
    parts = _split(url)
    if parts is None or parts.scheme != "https" or not parts.hostname:
        return URL_INVALID
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        return URL_INVALID
    if parts.fragment or url.endswith("#"):
        return URL_INVALID
    if parts.query or url.endswith("?"):
        return URL_QUERY_NOT_ALLOWED
    return None


def origin(url: object) -> Origin | None:
    """The address's origin, or None when it has none (absent or refused)."""
    if not isinstance(url, str) or url_problem(url) is not None:
        return None
    parts = _split(url)
    if parts is None or parts.hostname is None:
        return None
    return Origin(parts.scheme, parts.hostname.lower(), parts.port or _HTTPS_PORT)


def credential_cleared(before: Mapping[str, object], after: Mapping[str, object]) -> bool:
    """Whether an edit moves the address to another origin, which clears the stored credential."""
    return origin(before.get("url")) != origin(after.get("url"))


def _value_ok(key: str, value: object) -> bool:
    if key == "format":
        return value in FORMATS
    if key == "header_row":
        return (
            isinstance(value, int)
            and not isinstance(value, bool)
            and HEADER_ROW_MIN <= value <= HEADER_ROW_MAX
        )
    if key == "encoding":
        return value in ENCODINGS
    return False


def problems(settings: Mapping[str, object]) -> list[SettingProblem]:
    """Every problem with a file drop's settings: unknown keys, missing or out-of-range values."""
    found: list[SettingProblem] = []
    if any(key not in KEYS for key in settings):
        found.append(SettingProblem("settings", SETTINGS_NOT_ALLOWED))
    found += [SettingProblem(key, SETTING_REQUIRED) for key in REQUIRED if key not in settings]
    if "url" in settings and (code := url_problem(settings["url"])) is not None:
        found.append(SettingProblem("url", code))
    found += [
        SettingProblem(key, SETTING_INVALID)
        for key in KEYS
        if key != "url" and key in settings and not _value_ok(key, settings[key])
    ]
    return found


def with_defaults(settings: Mapping[str, object]) -> dict[str, object]:
    """The settings a run reads: the stored ones over the defaults."""
    return {**DEFAULTS, **settings}
