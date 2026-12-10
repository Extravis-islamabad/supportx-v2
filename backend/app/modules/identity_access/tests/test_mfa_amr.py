"""MFA from the verified token's `amr`, never from what the person holds (WP-057 S6a). Pure."""

from typing import Any

import pytest

from app.modules.identity_access.domain.identity import identity_from
from app.modules.identity_access.domain.mfa import (
    DURING_SIGN_IN_MS,
    MFA_NOT_USED,
    SECOND_FACTORS,
    added_beside_another,
    mfa_used,
    second_factor_refusal,
    set_up_before,
)

BASE: dict[str, Any] = {"sub": "s", "email": "p@demo.test"}


@pytest.mark.parametrize(
    ("amr", "used"),
    [
        (["hwk"], True),  # password and security key (the #653 pair run)
        (["otp"], True),
        (["pwd", "otp"], True),
        ([], False),  # a password alone, and a passkey-only holder signing in with a password
        (["pwd"], False),
        (["swk"], False),  # not one of the realm's step references
    ],
)
def test_mfa_is_otp_or_hwk_in_amr(amr: list[str], *, used: bool) -> None:
    assert mfa_used(identity_from({**BASE, "amr": amr}).amr) is used


@pytest.mark.parametrize("value", [None, "hwk", {"hwk": 1}, [1, None], [""], ["x" * 21]])
def test_a_malformed_amr_proves_nothing(value: object) -> None:
    assert identity_from({**BASE, "amr": value}).amr == ()


@pytest.mark.parametrize(
    ("value", "kept"),
    [("1", "1"), ("2", "2"), (None, None), (2, None), ("", None), ("x" * 21, None)],
)
def test_acr_is_kept_as_a_short_code_for_the_log(value: object, kept: str | None) -> None:
    """Only logged at an `mfa_not_used` refusal (the recovery-code watch); never decides."""
    assert identity_from({**BASE, "acr": value}).acr == kept


def test_a_password_free_passkey_is_not_a_second_factor() -> None:
    assert "webauthn" in SECOND_FACTORS
    assert "otp" in SECOND_FACTORS
    assert "webauthn-passwordless" not in SECOND_FACTORS


def test_a_factor_counts_as_held_before_the_sign_in_unless_made_during_it() -> None:
    auth_time = 1_800_000_000
    window = DURING_SIGN_IN_MS
    assert set_up_before([auth_time * 1000 - window - 1], auth_time)  # plainly older
    # Made in this sign-in's flow: after auth_time, or just before it when Keycloak stamps
    # auth_time at the flow's end, after the factor it enrolled (#659's e2e).
    assert not set_up_before([auth_time * 1000 + 5000], auth_time)
    assert not set_up_before([auth_time * 1000 - 3000], auth_time)
    assert set_up_before([None], auth_time)  # unknown: the strict side
    assert set_up_before([auth_time * 1000 + 5], None)
    assert not set_up_before([], auth_time)


@pytest.mark.parametrize(
    ("required", "had_factor", "used", "refusal"),
    [
        (True, True, False, MFA_NOT_USED),
        (True, True, True, None),
        (True, False, False, None),  # no factor yet: the grace and enrol rules decide
        (False, True, False, None),  # optional here
    ],
)
def test_the_refusal(*, required: bool, had_factor: bool, used: bool, refusal: str | None) -> None:
    assert second_factor_refusal(required=required, had_factor=had_factor, used=used) == refusal


def test_a_factor_held_before_is_not_excused_by_a_new_one() -> None:
    auth_time = 1_800_000_000
    old = auth_time * 1000 - DURING_SIGN_IN_MS - 1
    assert set_up_before([old, auth_time * 1000 + 5000], auth_time)


def test_a_factor_added_beside_another_credential_is_noticed() -> None:
    auth_time = 1_800_000_000
    before, during = auth_time * 1000 - DURING_SIGN_IN_MS - 1, (auth_time + 1) * 1000
    assert added_beside_another(
        [("password", before), ("webauthn-passwordless", before), ("otp", during)], auth_time
    )
    assert not added_beside_another([("password", before), ("otp", during)], auth_time)
    assert not added_beside_another([("webauthn-passwordless", before)], auth_time)
