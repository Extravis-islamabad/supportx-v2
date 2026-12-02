"""MFA policy rules, pure (WP-039 session 3; REQ-SEC-022, 024, 025; D-089 D5, D7; D-104).

Keycloak keeps the authenticator and recovery-code credentials and asks for them at sign-in
(its built-in conditional second step: anyone with a code generator configured is asked). What
SupportX decides is who must enrol, and when:

- a mode per role and tenant: off, optional or required. Appendix A defaults: required for the
  tenant administrator, security administrator, auditor and technician roles; optional for the
  requester and for custom roles. A person's mode is the strictest of their roles here;
- required MFA gives a grace period (Appendix A: 7 days, at most 30) from the moment it first
  became required for the person; after it, a person who has not enrolled can only enrol:
  Keycloak's own required action makes them, at their next sign-in, before anything else;
- one Keycloak user serves all of a person's tenants, so the strictest tenant wins (D-089): any
  tenant that requires MFA makes the person enrol.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from app.modules.identity_access.domain.permissions import (
    AUDITOR,
    KNOWLEDGE_MANAGER,
    REPORT_VIEWER,
    REQUESTER,
    SECURITY_ADMIN,
    SERVICE_DESK_MANAGER,
    SITE_ADMIN,
    TECHNICIAN,
    TENANT_ADMIN,
)

Mode = Literal["off", "optional", "required"]
MODES: tuple[Mode, ...] = ("off", "optional", "required")
_RANK: dict[Mode, int] = {"off": 0, "optional": 1, "required": 2}
DEFAULT_MODES: dict[str, Mode] = {
    TENANT_ADMIN: "required",
    SECURITY_ADMIN: "required",
    AUDITOR: "required",
    TECHNICIAN: "required",
    # Publishes to every requester: an elevated staff role like the ones above (D-104 extended).
    KNOWLEDGE_MANAGER: "required",
    REQUESTER: "optional",
    # WP-042 (lane B): the two that configure things are required; reading reports is optional.
    SERVICE_DESK_MANAGER: "required",
    SITE_ADMIN: "required",
    REPORT_VIEWER: "optional",
}
CUSTOM_ROLE_DEFAULT: Mode = "optional"
GRACE_DAYS_DEFAULT, MAX_GRACE_DAYS = 7, 30
# Keycloak's required actions an enrolment runs: a code generator, then recovery codes.
ENROL_ACTIONS = ("CONFIGURE_TOTP", "CONFIGURE_RECOVERY_AUTHN_CODES")
# Keycloak's credential types SupportX looks for and an admin reset removes.
MFA_CREDENTIALS = frozenset({"otp", "recovery-authn-codes"})
# The credentials that are a second factor (WP-057 S6a): an authenticator app, or a security key
# registered for the second step (`webauthn`). Never a passkey for password-free sign-in
# (`webauthn-passwordless`): Keycloak 26.8.1's conditional second step does not count it, so its
# holder signs in with a password alone (the #653 pair runs, 2026-11-30). Holding one is not MFA.
SECOND_FACTORS = frozenset({"otp", "webauthn"})
# What the verified ID token's `amr` says when a second factor was used at this sign-in (the
# realm's AMR mapper, #653): a code (`otp`) or a security key (`hwk`). Holding a factor proves
# nothing; only the token of this sign-in does.
MFA_AMR = frozenset({"otp", "hwk"})
MFA_NOT_USED = "mfa_not_used"  # the refusal's code (labelled)


def default_mode(role_key: str | None) -> Mode:
    """A role's mode before any admin chose one (system roles by key; custom roles optional)."""
    if role_key is None:
        return CUSTOM_ROLE_DEFAULT
    return DEFAULT_MODES.get(role_key, CUSTOM_ROLE_DEFAULT)


def strictest(modes: list[Mode]) -> Mode:
    """The strictest of several modes (a person with no roles: off)."""
    return max(modes, key=lambda mode: _RANK[mode], default="off")


@dataclass(frozen=True)
class MfaStatus:
    """A person's MFA situation in one tenant, as their screens show it."""

    mode: Mode
    enrolled: bool
    due_at: datetime | None  # required and not enrolled: enrol by then

    def must_enrol(self, now: datetime) -> bool:
        """Past the grace period without an authenticator: enrolling is all they may do."""
        return self.due_at is not None and now >= self.due_at


def status(
    mode: Mode,
    *,
    enrolled: bool,
    required_since: datetime | None,
    grace_days: int,
) -> MfaStatus:
    """The person's status from their mode, enrolment and when MFA became required."""
    if mode != "required" or enrolled or required_since is None:
        return MfaStatus(mode, enrolled, None)
    return MfaStatus(mode, enrolled, required_since + timedelta(days=grace_days))


def mfa_used(amr: Iterable[str]) -> bool:
    """Whether this sign-in's verified token shows a second factor (`otp` or `hwk` in `amr`)."""
    return not MFA_AMR.isdisjoint(amr)


# How long a sign-in's own steps may take: the password, Keycloak's enrol actions (a code
# generator, recovery codes) and the browser round SupportX sends it on when enrolment is due.
# Reproduced on Keycloak 26.8.1 (2026-12-01, plans/spikes/repro_659.py): on a fresh sign-in that
# runs the enrol actions, `auth_time` is stamped when the flow ends, after the code generator it
# made (otp created 03:57:55.462, auth_time 03:57:56); on a second round in the same browser
# (SSO), `auth_time` keeps the first round's. So a factor made after `auth_time`, or within
# this window before it, belongs to this sign-in. The coordinator ruled the window (12-01).
DURING_SIGN_IN_MS = 10 * 60 * 1000


def set_up_before(created_ms: Sequence[int | None], auth_time: int | None) -> bool:
    """Whether any second factor plainly existed before this sign-in (`auth_time`, seconds).

    A factor set up during this sign-in (Keycloak's enrol action after the password) leaves no
    `amr` entry, so it is not held against it; one made after `auth_time`, or within
    `DURING_SIGN_IN_MS` before it, counts as this sign-in's. An unknown time counts as before. The
    caller also counts SupportX's own record from before this sign-in (`enrolled_before`), so a
    factor it already knew of is never excused by the window.
    """
    return any(
        made is None or auth_time is None or made < auth_time * 1000 - DURING_SIGN_IN_MS
        for made in created_ms
    )


def second_factor_refusal(*, required: bool, had_factor: bool, used: bool) -> str | None:
    """Why this sign-in may not go on (`mfa_not_used`), or None.

    MFA is required here and the person held a second factor before this sign-in, yet the
    verified token shows none was used (`used`, from `mfa_used`): Keycloak's second step was
    skipped (a flow changed, a password-free passkey). Someone with no factor yet follows the
    grace and enrol rules instead.
    """
    if required and had_factor and not used:
        return MFA_NOT_USED
    return None


def added_beside_another(
    credentials: Sequence[tuple[str, int | None]], auth_time: int | None
) -> bool:
    """Whether a second factor came at this sign-in beside another credential held before it.

    Another credential is any but the password (the coordinator's ruling (b), 2026-12-01). The
    person is then told by a security notice and it is audited: whoever had only the password
    could otherwise choose a second factor unseen. `credentials` are (Keycloak type, createdDate).
    """
    new = any(
        kind in SECOND_FACTORS and not set_up_before([made], auth_time)
        for kind, made in credentials
    )
    other = any(
        kind != "password" and set_up_before([made], auth_time) for kind, made in credentials
    )
    return new and other
