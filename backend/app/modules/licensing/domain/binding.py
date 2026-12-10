"""The installation binding's decision (WP-013 S2b-3; D-212, D-213; lane C's conditions). Pure.

The licence core decides from the licence, the installation ID, the cluster's identity
(`k8s-v1`), `mismatch_since` and the clock (`Licence.evaluate`): active, grace or read-only, with
its reasons. Two keystore rules sit on top, from the seal Secret's read:

- **The seal Secret is gone after activation** (`missing`): read-only at once
  (`keystore_missing`). Deleting it would otherwise remove the anchor outside the database, and an
  old database restore would pass on the database's own seal alone (lane C, plan r2 condition 1).
- **The seal Secret couldn't be read** (a timeout, forbidden, a bad answer): nothing changes but an
  alert reason (`keystore_unverified`). An API blip never makes an install read-only.
- **The key Secret holds another key** than the one recorded at activation (`key_matches` False:
  the worker derives the public key from the key it read and compares): read-only at once
  (`key_mismatch`, lane C's condition on #870). A key that could not be read is not a mismatch
  (None: nothing known), so an API blip again changes nothing.

Transitions, never repetitions (lane C): `transitions` compares a decision with the previous one,
so the platform audit chain gets one `licensing.cluster_changed` or `licensing.keystore_missing`
entry when the state appears, not one per 15-minute check, and the live update fires only on a
change.
"""

from dataclasses import dataclass, field
from enum import StrEnum

READ_ONLY_AT_ONCE = "keystore_missing"
KEY_MISMATCH = "key_mismatch"
UNVERIFIED_KEYSTORE = "keystore_unverified"
SEAL_GONE = "missing"


class State(StrEnum):
    """The licence core's states (D-212: read-only, never a lock-out)."""

    ACTIVE = "active"
    GRACE = "grace"
    READ_ONLY = "read_only"


@dataclass(frozen=True)
class CoreVerdict:
    """What `Licence.evaluate()` answered."""

    state: State
    reasons: tuple[str, ...]
    grace_ends: int | None = None  # seconds since the epoch, while in grace


@dataclass(frozen=True)
class Decision:
    """The installation's licence state after the keystore rules."""

    state: State
    reasons: tuple[str, ...]
    grace_ends: int | None = None
    cluster_hash: str | None = None  # the salted hash read now (None: unread)

    @property
    def writable(self) -> bool:
        """Anything but read-only (grace still writes, with the banner)."""
        return self.state is not State.READ_ONLY


@dataclass(frozen=True)
class Transition:
    """One change worth a platform audit entry (codes and hashes only)."""

    code: str
    details: dict[str, str] = field(default_factory=dict)


def decide(
    verdict: CoreVerdict,
    *,
    activated: bool,
    seal_error: str | None,
    cluster_hash: str | None,
    key_matches: bool | None = None,
) -> Decision:
    """The core's verdict with the keystore rules applied."""
    state, reasons = verdict.state, list(verdict.reasons)
    grace_ends = verdict.grace_ends
    if activated and seal_error == SEAL_GONE:
        state, grace_ends = State.READ_ONLY, None
        reasons.append(READ_ONLY_AT_ONCE)
    elif seal_error is not None:
        reasons.append(UNVERIFIED_KEYSTORE)  # an alert, never a state change
    if activated and key_matches is False:
        state, grace_ends = State.READ_ONLY, None
        reasons.append(KEY_MISMATCH)
    return Decision(state, tuple(dict.fromkeys(reasons)), grace_ends, cluster_hash)


def transitions(
    previous: Decision | None,
    current: Decision,
    *,
    installation_id: str,
    activated_cluster_hash: str | None,
) -> list[Transition]:
    """The audit entries this decision adds: only what became true since the previous one."""
    before = set(previous.reasons) if previous else set()
    found: list[Transition] = []
    if "cluster_changed" in current.reasons and "cluster_changed" not in before:
        # The core reports cluster_changed only for a UID read and different, and activation
        # records the hash it was bound to: both are known, or something is wrong upstream. Never
        # a silent skip (lane C's note 2 on #882): the audit entry needs both hashes.
        if not activated_cluster_hash or not current.cluster_hash:
            msg = "cluster_changed without both hashes"
            raise ValueError(msg)
        found.append(
            Transition(
                "licensing.cluster_changed",
                {
                    "installation_id": installation_id,
                    "from_hash": activated_cluster_hash,
                    "to_hash": current.cluster_hash,
                },
            )
        )
    if READ_ONLY_AT_ONCE in current.reasons and READ_ONLY_AT_ONCE not in before:
        found.append(Transition("licensing.keystore_missing", {"installation_id": installation_id}))
    if KEY_MISMATCH in current.reasons and KEY_MISMATCH not in before:
        found.append(Transition("licensing.key_mismatch", {"installation_id": installation_id}))
    return found


def changed(previous: Decision | None, current: Decision) -> bool:
    """Whether screens must update (`licensing.entitlement.changed`): state or reasons moved."""
    if previous is None:
        return True
    return (previous.state, previous.reasons) != (current.state, current.reasons)
