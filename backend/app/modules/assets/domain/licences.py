"""Software licences (WP-065 L2; REQ-SAM-009..011). Pure: no I/O.

A licence type says what it tracks (computer, user, or user or device) and how many uses it
allows. A licence of that type, bought in some quantity, contributes uses to its title's
compliance (L5): `allowed_uses`. An upgrade licence adds none of its own (REQ-SAM-010 AC1), and
an expired licence counts for nothing once it has expired (AC2): `in_force`.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum


class TrackedBy(StrEnum):
    """What one use of a licence is."""

    COMPUTER = "computer"
    USER = "user"
    USER_OR_DEVICE = "user_or_device"


class Allowance(StrEnum):
    """How many uses a licence of the type allows."""

    SINGLE = "single"  # one
    VOLUME = "volume"  # as bought
    UNLIMITED = "unlimited"  # any number
    OEM = "oem"  # one, tied to the machine it came with
    PER_USER = "per_user"  # one per user, whatever the number of machines (REQ-SAM-009 AC1)
    CONCURRENT = "concurrent"  # peak concurrent use (AC2)


class LicenceKind(StrEnum):
    """A standard licence, or an upgrade of another (REQ-SAM-010)."""

    STANDARD = "standard"
    UPGRADE = "upgrade"


class Renewal(StrEnum):
    """How often a licence renews; `custom` gives its months."""

    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    HALF_YEARLY = "half_yearly"
    ANNUAL = "annual"
    CUSTOM = "custom"


@dataclass(frozen=True, slots=True)
class BuiltInType:
    """One of Appendix A's licence types (seeded per tenant, labelled by its code)."""

    code: str
    tracked_by: TrackedBy
    allowance: Allowance
    perpetual: bool
    free: bool = False


# Appendix A (REQ-SAM-009): seeded the first time a tenant needs licence types.
BUILT_IN_TYPES: tuple[BuiltInType, ...] = (
    BuiltInType("single", TrackedBy.COMPUTER, Allowance.SINGLE, perpetual=True),
    BuiltInType("volume", TrackedBy.COMPUTER, Allowance.VOLUME, perpetual=True),
    BuiltInType("site_perpetual", TrackedBy.COMPUTER, Allowance.UNLIMITED, perpetual=True),
    BuiltInType("site_subscription", TrackedBy.COMPUTER, Allowance.UNLIMITED, perpetual=False),
    BuiltInType("oem", TrackedBy.COMPUTER, Allowance.OEM, perpetual=True),
    BuiltInType("client_access", TrackedBy.USER_OR_DEVICE, Allowance.VOLUME, perpetual=True),
    BuiltInType("concurrent", TrackedBy.USER, Allowance.CONCURRENT, perpetual=True),
    BuiltInType("machine_locked", TrackedBy.COMPUTER, Allowance.SINGLE, perpetual=True),
    BuiltInType("named_user", TrackedBy.USER, Allowance.PER_USER, perpetual=True),
    BuiltInType("user_subscription", TrackedBy.USER, Allowance.PER_USER, perpetual=False),
    BuiltInType("trial", TrackedBy.COMPUTER, Allowance.VOLUME, perpetual=False, free=True),
)
BUILT_IN_CODES = frozenset(t.code for t in BUILT_IN_TYPES)

MAX_KEYS = 20
KEY_MAX = 200
MAX_OPTIONS = 20
OPTION_MAX = 100
QUANTITY_MAX = 10_000_000
RENEWAL_MONTHS_MAX = 120
# Allowances where the quantity bought is how many uses the licence gives.
_COUNTED = frozenset({Allowance.VOLUME, Allowance.PER_USER, Allowance.CONCURRENT})

Problem = tuple[str, str]  # (field, code)


def allowed_uses(allowance: Allowance, kind: LicenceKind, quantity: int | None) -> int | None:
    """The uses one licence adds to its title: None for unlimited, 0 for an upgrade.

    A single, OEM or machine-locked licence gives one use whatever was typed; volume, per user
    and concurrent give what was bought (per user counts people, concurrent peak use: the counting
    side is L5's, REQ-SAM-009 AC1 and AC2).
    """
    if kind is LicenceKind.UPGRADE:
        return 0  # REQ-SAM-010 AC1: the upgraded licence keeps counting, the upgrade adds none
    if allowance is Allowance.UNLIMITED:
        return None
    if allowance in _COUNTED:
        return quantity or 0
    return 1


def in_force(expires_on: date | None, on: date) -> bool:
    """Whether a licence counts on `on` (REQ-SAM-010 AC2): until and including its expiry day."""
    return expires_on is None or on <= expires_on


def clean_keys(keys: object) -> tuple[list[str], list[Problem]]:
    """The keys as stored: trimmed, blanks dropped, duplicates kept once, in the order given."""
    if not isinstance(keys, Sequence) or isinstance(keys, str):
        return [], [("keys", "invalid_type")]
    kept: list[str] = []
    problems: list[Problem] = []
    for i, key in enumerate(keys):
        if not isinstance(key, str):
            problems.append((f"keys.{i}", "invalid_type"))
            continue
        value = key.strip()
        if not value:
            continue
        if len(value) > KEY_MAX:
            problems.append((f"keys.{i}", "too_long"))
            continue
        if value not in kept:
            kept.append(value)
    if len(kept) > MAX_KEYS:
        problems.append(("keys", "too_many_keys"))
    return kept, problems


def clean_options(options: object) -> tuple[list[str], list[Problem]]:
    """A type's options (retail, volume agreement, ...): short texts, once each."""
    if not isinstance(options, Sequence) or isinstance(options, str):
        return [], [("options", "invalid_type")]
    kept: list[str] = []
    for option in options:
        if not isinstance(option, str) or not option.strip():
            return [], [("options", "invalid_value")]
        value = option.strip()
        if len(value) > OPTION_MAX:
            return [], [("options", "too_long")]
        if value not in kept:
            kept.append(value)
    if len(kept) > MAX_OPTIONS:
        return [], [("options", "too_many_options")]
    return kept, []


def licence_problems(values: Mapping[str, object], allowance: Allowance) -> list[Problem]:
    """The licence's own rules, given its type's allowance (references are the service's)."""
    problems: list[Problem] = []
    kind = values.get("kind", LicenceKind.STANDARD.value)
    if kind not in {k.value for k in LicenceKind}:
        problems.append(("kind", "invalid_choice"))
    upgrades = values.get("upgrades_id")
    if kind == LicenceKind.UPGRADE.value and upgrades is None:
        problems.append(("upgrades_id", "required"))
    if kind == LicenceKind.STANDARD.value and upgrades is not None:
        problems.append(("upgrades_id", "not_allowed"))
    quantity = values.get("quantity")
    if quantity is not None and (
        not isinstance(quantity, int)
        or isinstance(quantity, bool)
        or not 1 <= quantity <= QUANTITY_MAX
    ):
        problems.append(("quantity", "out_of_range"))
    elif allowance in _COUNTED and kind == LicenceKind.STANDARD.value and quantity is None:
        problems.append(("quantity", "required"))  # what was bought is the whole point
    renewal = values.get("renewal")
    months = values.get("renewal_months")
    if renewal is not None and renewal not in {r.value for r in Renewal}:
        problems.append(("renewal", "invalid_choice"))
    if (renewal == Renewal.CUSTOM.value) != (months is not None):
        problems.append(("renewal_months", "required" if months is None else "not_allowed"))
    elif months is not None and (
        not isinstance(months, int)
        or isinstance(months, bool)
        or not 1 <= months <= RENEWAL_MONTHS_MAX
    ):
        problems.append(("renewal_months", "out_of_range"))
    acquired, expires = values.get("acquired_on"), values.get("expires_on")
    if isinstance(acquired, date) and isinstance(expires, date) and expires < acquired:
        problems.append(("expires_on", "before_acquired"))
    return problems


__all__ = [
    "BUILT_IN_CODES",
    "BUILT_IN_TYPES",
    "KEY_MAX",
    "MAX_KEYS",
    "Allowance",
    "BuiltInType",
    "LicenceKind",
    "Renewal",
    "TrackedBy",
    "allowed_uses",
    "clean_keys",
    "clean_options",
    "in_force",
    "licence_problems",
]
