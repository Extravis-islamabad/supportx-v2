"""A REST pull's settings: a closed list of keys with bounded values (WP-065 I3; ADR-059). No I/O.

A REST pull reads a JSON API page by page: the records at `items_path` of each page, the next
page's address at `next_link_path`. It is built on a publicly documented shape (Microsoft Graph's
device list) until the bank names its endpoint-management product (D-233, D-243): its contract
tests run on our own data written to that shape, not on a recording.

Its settings are stored, answered and kept in field history for good, so nothing secret may
land in them (lane B's I2 condition 4, kept for I3):
- the address takes no user info or fragment, and its query string only the OData options in
  `QUERY_KEYS`, each value bounded (lane B's I3 Q1: a closed list, never a list of names to
  refuse, since a secret's parameter name is anyone's guess);
- the API key or the OAuth client secret goes through the write-only credential.

The credential is bound to where it is sent: a new address origin, token address origin,
authentication kind or client ID clears it (lane B's I3 review, condition 7).
"""

from collections.abc import Mapping, Sequence
from urllib.parse import parse_qsl

from app.modules.discovery.domain import file_drop
from app.modules.discovery.domain.file_drop import SettingProblem

URL_MAX = file_drop.URL_MAX
QUERY_KEYS = ("$select", "$filter", "$top", "$orderby", "$count")
QUERY_VALUE_MAX = 1024
TOP_MIN, TOP_MAX = 1, 1000
PATH_PARTS_MAX = 8
PATH_PART_MAX = 128
CLIENT_ID_MAX = 256
SCOPE_MAX = 512

AUTH_KINDS = ("api_key", "oauth_client_credentials")
API_KEY_HEADERS = ("authorization_bearer", "x_api_key")
PAGING = ("next_link", "none")

KEYS = (
    "url",
    "auth",
    "api_key_header",
    "token_url",
    "client_id",
    "scope",
    "items_path",
    "paging",
    "next_link_path",
)
REQUIRED = ("url", "auth")
DEFAULTS: Mapping[str, object] = {
    "api_key_header": "authorization_bearer",
    "items_path": ["value"],
    "paging": "next_link",
    "next_link_path": ["@odata.nextLink"],
}
_API_KEY_ONLY = ("api_key_header",)
_OAUTH_ONLY = ("token_url", "client_id", "scope")
_OAUTH_REQUIRED = ("token_url", "client_id")

SETTING_INVALID = file_drop.SETTING_INVALID
SETTING_REQUIRED = file_drop.SETTING_REQUIRED
URL_INVALID = file_drop.URL_INVALID
SETTINGS_NOT_ALLOWED = file_drop.SETTINGS_NOT_ALLOWED
QUERY_NOT_ALLOWED = "import_rest_query_not_allowed"
SETTING_NOT_FOR_AUTH = "import_rest_setting_not_for_auth"
MATCH_KEY_REQUIRED = "import_rest_match_key_required"
CREDENTIAL_INVALID = "import_source_credential_invalid"


def _clean(text: str) -> bool:
    """No C0 control character, DEL or line break anywhere."""
    return not any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in text)  # noqa: PLR2004 - C0, DEL


def _query_ok(query: str) -> bool:
    """Only the listed OData options, each once, each value bounded (lane B's I3 Q1)."""
    try:
        pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        return False
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys) or any(key not in QUERY_KEYS for key in keys):
        return False
    for key, value in pairs:
        if len(value) > QUERY_VALUE_MAX or not _clean(value):
            return False
        if key == "$top" and not (
            value.isascii() and value.isdigit() and TOP_MIN <= int(value) <= TOP_MAX
        ):
            return False
        if key == "$count" and value not in {"true", "false"}:
            return False
    return True


def url_problem(url: object) -> str | None:
    """Why the API address is refused, or None: a file drop's rules, but an OData query allowed."""
    if not isinstance(url, str):
        return URL_INVALID
    base, mark, query = url.partition("?")
    if (code := file_drop.url_problem(base)) is not None:
        return code
    if not mark:
        return None
    # The whole address is checked as stored: whitespace, control characters or a fragment in
    # the query refuse the address (urlsplit would drop some of them silently).
    if len(url) > URL_MAX or "#" in query or not _clean(query) or any(c.isspace() for c in query):
        return URL_INVALID
    return None if query and _query_ok(query) else QUERY_NOT_ALLOWED


def next_link_problem(link: object) -> str | None:
    """Whether a server's next link is an address we may follow (lane B's I3 condition 1).

    The same address rules as the configured one, but its query is the server's own paging
    state (a skip token), so the closed list does not apply; it is never stored or shown.
    """
    if not isinstance(link, str):
        return URL_INVALID
    base, _, query = link.partition("?")
    if len(link) > URL_MAX or file_drop.url_problem(base) is not None:
        return URL_INVALID
    if "#" in query or not _clean(query) or any(ch.isspace() for ch in query):
        return URL_INVALID
    return None


def origin(url: object) -> file_drop.Origin | None:
    """The origin of an address, its query ignored (None when absent or refused)."""
    if not isinstance(url, str):
        return None
    return file_drop.origin(url.partition("?")[0])


def same_origin(configured: str, link: str) -> bool:
    """Whether a next link stays on the configured address's scheme, host and port."""
    there = origin(link)
    return there is not None and there == origin(configured)


def _path_ok(value: object) -> bool:
    return (
        isinstance(value, list)
        and 1 <= len(value) <= PATH_PARTS_MAX
        and all(
            isinstance(part, str) and 1 <= len(part) <= PATH_PART_MAX and _clean(part)
            for part in value
        )
    )


def _text_ok(value: object, limit: int) -> bool:
    return isinstance(value, str) and 1 <= len(value) <= limit and _clean(value)


def _value_problem(key: str, value: object) -> str | None:  # noqa: PLR0911 - one rule per key
    if key == "auth":
        return None if value in AUTH_KINDS else SETTING_INVALID
    if key == "api_key_header":
        return None if value in API_KEY_HEADERS else SETTING_INVALID
    if key == "token_url":
        return file_drop.url_problem(value)  # no query: a token address carries no options
    if key == "client_id":
        return None if _text_ok(value, CLIENT_ID_MAX) else SETTING_INVALID
    if key == "scope":
        return None if _text_ok(value, SCOPE_MAX) else SETTING_INVALID
    if key in {"items_path", "next_link_path"}:
        return None if _path_ok(value) else SETTING_INVALID
    if key == "paging":
        return None if value in PAGING else SETTING_INVALID
    return SETTING_INVALID


def problems(settings: Mapping[str, object]) -> list[SettingProblem]:
    """Every problem with a REST pull's settings: unknown keys, missing or out-of-range values."""
    found: list[SettingProblem] = []
    if any(key not in KEYS for key in settings):
        found.append(SettingProblem("settings", SETTINGS_NOT_ALLOWED))
    found += [SettingProblem(key, SETTING_REQUIRED) for key in REQUIRED if key not in settings]
    if "url" in settings and (code := url_problem(settings["url"])) is not None:
        found.append(SettingProblem("url", code))
    for key in KEYS:
        if key != "url" and key in settings:
            code = _value_problem(key, settings[key])
            if code is not None:
                found.append(SettingProblem(key, code))
    auth = settings.get("auth")
    if auth == "oauth_client_credentials":
        found += [
            SettingProblem(key, SETTING_REQUIRED) for key in _OAUTH_REQUIRED if key not in settings
        ]
        found += [
            SettingProblem(key, SETTING_NOT_FOR_AUTH) for key in _API_KEY_ONLY if key in settings
        ]
    elif auth == "api_key":
        found += [
            SettingProblem(key, SETTING_NOT_FOR_AUTH) for key in _OAUTH_ONLY if key in settings
        ]
    return found


def with_defaults(settings: Mapping[str, object]) -> dict[str, object]:
    """The settings a run reads: the stored ones over the defaults."""
    return {**DEFAULTS, **settings}


def credential_cleared(before: Mapping[str, object], after: Mapping[str, object]) -> bool:
    """Whether an edit clears the stored credential (lane B's I3 condition 7).

    A new address origin, token address origin, authentication kind or client ID clears it.
    """
    return (
        origin(before.get("url")) != origin(after.get("url"))
        or origin(before.get("token_url")) != origin(after.get("token_url"))
        or before.get("auth") != after.get("auth")
        or before.get("client_id") != after.get("client_id")
    )


def credential_problem(value: str) -> str | None:
    """A credential sent in a header must hold no CR, LF or NUL (lane B's I3 condition 7).

    Egress refuses such a header when sending too; this refuses it when saved, with a label.
    """
    return CREDENTIAL_INVALID if any(ch in value for ch in "\r\n\x00") else None


def path_value(document: object, path: Sequence[str]) -> object:
    """The value at `path` in a parsed JSON object, or None when any step is missing."""
    here = document
    for part in path:
        if not isinstance(here, Mapping):
            return None
        here = here.get(part)
    return here
