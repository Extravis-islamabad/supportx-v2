"""Dev-only quick sign-in (D-151): the showcase personas and the rules around them. Pure, no I/O.

One button per persona on the local console and portal (`/dev/sign-in`), so a browser-driving QA
run signs in without typing a password. The BFF still signs the persona in through Keycloak (the
password grant, then the normal session path), so sessions, MFA policy, revocation and logout
behave as usual. Every persona but one has a TOTP authenticator pre-enrolled by the showcase seed
from a dev-only key, so the server can complete the second step; the "new starter" has none, so
QA can test the real two-step setup in the browser.
"""

import hashlib
import hmac
import ipaddress
import struct
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit

SHOWCASE_SLUG = "showcase"
TOTP_PERIOD = 30  # seconds; the realm's OTP policy (deploy/helm/supportx/files/keycloak)
TOTP_DIGITS = 6
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
# F5 (lane A's QA, 2026-12-08): the showcase tenant's own dev address. PRT-032's preview opens
# the portal on the tenant host, so a quick sign-in there is what lets it find a session. Any
# `*.localhost` name always means this machine (RFC 6761), and the client must still be loopback
# with nothing forwarded; other tenant hosts have no personas and stay unanswered (404).
SHOWCASE_HOST = f"{SHOWCASE_SLUG}.localhost"


@dataclass(frozen=True, slots=True)
class Persona:
    """A showcase sign-in a QA run may use."""

    code: str  # labels: dev_persona.<code>
    email: str
    app: Literal["console", "portal"]
    enrolled: bool  # a pre-enrolled TOTP authenticator (the server completes the second step)


PERSONAS: tuple[Persona, ...] = (
    Persona("admin", "admin@showcase.test", "console", enrolled=True),
    Persona("technician", "tech@showcase.test", "console", enrolled=True),
    Persona("lead", "lead@showcase.test", "console", enrolled=True),
    Persona("approver", "approver@showcase.test", "portal", enrolled=True),
    Persona("requester", "requester@showcase.test", "portal", enrolled=True),
    # Never pre-enrolled: signs in the normal way and sets up two-step sign-in (Haider, D-151).
    Persona("new_starter", "newstarter@showcase.test", "portal", enrolled=False),
)


# D-200: the quick sign-in has its own dev-only Keycloak client; the console and portal never
# allow the password grant. A session's tokens from that client carry this marker
# (`Session.oidc_client`), so its refresh and sign-out go back to the client that issued them.
QUICK_SIGN_IN_CLIENT = "quick_sign_in"


def accepted_client_id(
    issued_by: str | None,
    *,
    app_client_id: str,
    quick_client_id: str,
    dev_quick_sign_in: bool,
) -> str | None:
    """The client ID a session's tokens must name (`aud`, `azp`), or None: refuse them.

    `issued_by` None: the console's or portal's own client, always. The quick-sign-in client's
    tokens are accepted ONLY while the dev-only setting is on (dev profile only, D-200); with it
    off they are never accepted, whatever the token says. Any other marker is refused.
    """
    if issued_by is None:
        return app_client_id
    if issued_by == QUICK_SIGN_IN_CLIENT and dev_quick_sign_in:
        return quick_client_id
    return None


def persona_by_email(email: str) -> Persona | None:
    """The persona with this sign-in, or None."""
    return next((p for p in PERSONAS if p.email == email.lower()), None)


def persona(code: str) -> Persona | None:
    """The persona with this code, or None."""
    return next((p for p in PERSONAS if p.code == code), None)


def totp_value(key: bytes, email: str) -> str:
    """The persona's authenticator secret, derived from the dev-only key (never stored in git).

    Keycloak keeps an OTP credential's secret as a string and keys its HMAC with that string's
    bytes, so the value is a hex string, the same on both sides.
    """
    return hmac.new(key, f"supportx-dev-totp:{email.lower()}".encode(), hashlib.sha256).hexdigest()[
        :40
    ]


def time_step(at: datetime) -> int:
    """The TOTP time step of an instant (RFC 6238)."""
    return int(at.timestamp()) // TOTP_PERIOD


def totp(value: str, step: int) -> str:
    """The six-digit code of a time step (RFC 6238 with HMAC-SHA1, as the realm's policy)."""
    mac = hmac.new(value.encode(), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    number = struct.unpack(">I", mac[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{number % 10**TOTP_DIGITS:0{TOTP_DIGITS}d}"


def candidate_steps(now_step: int) -> tuple[int, int]:
    """The steps a code may be sent for, now and next.

    Keycloak refuses a code used before and looks one step ahead, so a second sign-in inside the
    same 30 s takes the next step's code.
    """
    return (now_step, now_step + 1)


def refusal(error: str, description: str | None) -> str:
    """Keycloak's refusal of the password grant as a reason code the page names (labelled)."""
    text = (description or "").lower()
    if "not fully set up" in text:
        return "mfa_setup_required"
    if "disabled" in text:
        return "account_locked"  # the realm's brute-force lock, or a disabled account
    if error in {"unauthorized_client", "invalid_client"}:
        return "grant_not_allowed"  # not the dev realm: the password grant is off
    if "invalid user credentials" in text:
        return "credentials_refused"  # the .env password or authenticator key is not the seed's
    return "keycloak_refused"


def _loopback(address: str | None) -> bool:
    if not address:
        return False
    try:
        return ipaddress.ip_address(address.strip("[]")).is_loopback
    except ValueError:
        return False


def _local_name(name: str) -> bool:
    """A host name quick sign-in answers on: localhost itself, or the showcase tenant's host."""
    return name in LOCAL_HOSTS or name == SHOWCASE_HOST


def app_origin_on(app_origin: str, host: str | None) -> str:
    """The app's origin on the host the quick sign-in came from (its scheme and port kept).

    Signed in on the showcase tenant's host, the browser lands there too, where its cookie is
    (cookies are per host, shared by the console's and the portal's ports); else unchanged.
    """
    if _host_name(host).lower() != SHOWCASE_HOST:
        return app_origin
    parts = urlsplit(app_origin)
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{SHOWCASE_HOST}{port}"


def _host_name(host: str | None) -> str:
    if not host:
        return ""
    if host.startswith("["):  # [::1]:5173
        return host[1 : host.find("]")] if "]" in host else host
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


# Headers a proxy or tunnel adds to say where a request really came from, or for which host.
# Any of them naming something not local means the request is not local (fail closed).
FORWARDED_ADDRESS_HEADERS = (
    "x-forwarded-for",
    "forwarded",
    "x-real-ip",
    "cf-connecting-ip",
    "true-client-ip",
    "x-original-forwarded-for",
)
FORWARDED_HOST_HEADERS = ("x-forwarded-host", "x-original-host")


def is_local(
    client_address: str | None,
    host: str | None,
    forwarded: list[str],
    forwarded_hosts: list[str] | None = None,
) -> bool:
    """Loopback client AND a localhost Host header, and nothing forwarded from elsewhere."""
    if not _loopback(client_address) or not _local_name(_host_name(host).lower()):
        return False
    for value in forwarded_hosts or []:
        for item in value.split(","):
            if not _local_name(_host_name(item.strip()).lower()):
                return False
    for value in forwarded:  # X-Forwarded-For / Forwarded from a proxy: every hop local
        for part in value.replace(";", ",").split(","):
            item = part.strip()
            if item.lower().startswith("for="):
                item = item[4:].strip('"')
            if (
                item
                and "=" not in item
                and not _loopback(item.rsplit(":", 1)[0] if item.count(":") == 1 else item)
            ):
                return False
    return True


def sign_in_time(auth_time: int | None, now: datetime) -> int:
    """When a quick sign-in's person proved who they are, for recent auth (REQ-SEC-027).

    Keycloak puts no `auth_time` in a password grant's ID token (proven on Keycloak 26 with a
    private container, 2026-12-08: no session note carries it either, so no client mapper can).
    The grant was made with the persona's password and TOTP code in the same request, so the
    server's time at that request is the sign-in time. A token that does carry `auth_time` keeps
    it. Only `AuthService.quick_sign_in` calls this, for the session's recorded sign-in time
    only (never the identity the MFA rules judge): the dev-only path (D-151, D-200), never a
    code-flow sign-in, whose missing `auth_time` stays "not recent".
    """
    return auth_time if auth_time is not None else int(now.timestamp())
