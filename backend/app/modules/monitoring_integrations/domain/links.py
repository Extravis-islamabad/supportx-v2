"""Links to the same item in MonetX (REQ-INT-047), pure: no I/O.

MonetX has no stable deep-link addresses yet, so each connection keeps two templates an admin
sets (the coordinator's ruling): one for a problem (`{problem_id}`) and one for a device
(`{host_id}`). Without a template no link is shown (AC2: never a dead link).

Security (blocking review condition):
- a template is an absolute http(s) address on the connection's own scheme, host and port, with no
  credentials (`user@`) and no placeholder in the scheme or host, so a link can only ever point
  at the MonetX the connection reads;
- only the template's own placeholder is allowed, and no stray braces;
- every value is percent-encoded with nothing kept (`quote(value, safe="")`) before it goes in,
  so a value can never add a path segment, a query, a fragment or change the scheme or host.
"""

import re
from typing import Final
from urllib.parse import SplitResult, quote, urlsplit

TEMPLATE_MAX: Final = 1000
PROBLEM_PLACEHOLDER: Final = "problem_id"
DEVICE_PLACEHOLDER: Final = "host_id"
TEMPLATE_INVALID: Final = "monitoring_link_template_invalid"
_SCHEMES: Final = {"https": 443, "http": 80}
_PLACEHOLDERS = re.compile(r"\{([^{}]*)\}")


def _port(parts: SplitResult) -> int | None:
    """The effective port (the scheme's default when none is named); None when invalid."""
    try:
        port = parts.port
    except ValueError:
        return None
    return port if port is not None else _SCHEMES.get(parts.scheme)


def clean_template(raw: str | None) -> str | None:
    """The stored form: trimmed, and None for empty."""
    value = (raw or "").strip()
    return value or None


def template_ok(template: str, base_url: str, placeholder: str) -> bool:
    """Whether `template` may link to this connection's MonetX (see the module docstring)."""
    if len(template) > TEMPLATE_MAX or any(c.isspace() or not c.isprintable() for c in template):
        return False
    if any(name != placeholder for name in _PLACEHOLDERS.findall(template)):
        return False
    probe = template.replace("{" + placeholder + "}", "x")
    if "{" in probe or "}" in probe:
        return False  # a stray brace: not a placeholder we know
    parts, base = urlsplit(template), urlsplit(base_url)
    if parts.scheme not in _SCHEMES or parts.scheme != base.scheme or "{" in parts.netloc:
        return False  # a placeholder in the host could point the link elsewhere
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        return False
    host = parts.hostname
    return (
        bool(host)
        and host == base.hostname
        and _port(parts) is not None
        and _port(parts) == _port(base)
    )


def render(template: str, placeholder: str, value: str) -> str:
    """The link: `value` percent-encoded (nothing kept) in place of the placeholder."""
    return template.replace("{" + placeholder + "}", quote(value, safe=""))


def problem_link(template: str | None, external_id: str) -> str | None:
    """A problem's link in MonetX, or None without a template (AC2)."""
    return None if not template else render(template, PROBLEM_PLACEHOLDER, external_id)


def device_link(template: str | None, external_id: str) -> str | None:
    """A device's link in MonetX, or None without a template (AC2)."""
    return None if not template else render(template, DEVICE_PLACEHOLDER, external_id)
