"""An asset's device identity: hostname, MAC address and IP address (BID-007). Pure, no I/O.

Each value is normalised the one way the asset keeps it, so the same device reads the same
wherever it was typed or imported from:
- a MAC address as `aa:bb:cc:dd:ee:ff` (EUI-48), from `AA-BB-CC-DD-EE-FF`, `aabb.ccdd.eeff`,
  `aabbccddeeff` or colons; the all-zero and broadcast addresses are refused (never a device);
- an IP address as Python's compressed text of one host address, v4 or v6 (no prefix);
- a hostname lower-case, without a trailing dot, by RFC 1123 (labels of letters, digits and
  hyphens, 1..63 each, 253 in all).
An empty value clears the field. A problem is a stable code the console labels (rule 5d).
"""

import ipaddress
import re

HOSTNAME_MAX = 253
_LABEL = re.compile(r"(?!-)[a-z0-9-]{1,63}(?<!-)")
_HEX = re.compile(r"[0-9a-f]{12}")
_MAC_FORMS = (
    re.compile(r"[0-9a-f]{2}([:-])[0-9a-f]{2}(\1[0-9a-f]{2}){4}"),  # aa:bb:.. or aa-bb-..
    re.compile(r"[0-9a-f]{4}\.[0-9a-f]{4}\.[0-9a-f]{4}"),  # aabb.ccdd.eeff (Cisco)
    _HEX,  # aabbccddeeff
)
_NOT_A_DEVICE = frozenset({"000000000000", "ffffffffffff"})

INVALID_MAC = "invalid_mac_address"
INVALID_IP = "invalid_ip_address"
INVALID_HOSTNAME = "invalid_hostname"


def _blank(raw: object) -> str:
    return "" if raw is None else str(raw).strip()


def mac_address(raw: object) -> tuple[str | None, str | None]:
    """(the MAC as `aa:bb:cc:dd:ee:ff`, None), (None, None) when empty, or (None, its problem)."""
    text = _blank(raw).lower()
    if not text:
        return None, None
    if not any(form.fullmatch(text) for form in _MAC_FORMS):
        return None, INVALID_MAC
    digits = re.sub(r"[^0-9a-f]", "", text)
    if not _HEX.fullmatch(digits) or digits in _NOT_A_DEVICE:
        return None, INVALID_MAC
    return ":".join(digits[i : i + 2] for i in range(0, 12, 2)), None


def ip_address(raw: object) -> tuple[str | None, str | None]:
    """(one host address as compressed text, None), (None, None) when empty, or its problem."""
    text = _blank(raw)
    if not text:
        return None, None
    try:
        return str(ipaddress.ip_address(text)), None
    except ValueError:
        return None, INVALID_IP


def hostname(raw: object) -> tuple[str | None, str | None]:
    """(the hostname lower-case, None), (None, None) when empty, or (None, its problem)."""
    text = _blank(raw).lower().removesuffix(".")
    if not text:
        return None, None
    if len(text) > HOSTNAME_MAX or not all(_LABEL.fullmatch(x) for x in text.split(".")):
        return None, INVALID_HOSTNAME
    return text, None
