"""Licence rules (WP-065 L2; REQ-SAM-009..011). Pure: no I/O."""

from datetime import date

from app.modules.assets.domain.licences import (
    BUILT_IN_CODES,
    BUILT_IN_TYPES,
    MAX_KEYS,
    Allowance,
    LicenceKind,
    TrackedBy,
    allowed_uses,
    clean_keys,
    clean_options,
    in_force,
    licence_problems,
)


def test_appendix_a_has_eleven_types_with_unique_codes() -> None:
    assert len(BUILT_IN_TYPES) == 11 == len(BUILT_IN_CODES)
    named = {t.code: t for t in BUILT_IN_TYPES}
    assert (named["named_user"].tracked_by, named["named_user"].allowance) == (
        TrackedBy.USER,
        Allowance.PER_USER,
    )
    assert named["site_subscription"].perpetual is False
    assert named["trial"].free is True


def test_what_a_licence_adds_to_its_title() -> None:
    """REQ-SAM-009 AC1 (per user counts what was bought), REQ-SAM-010 AC1 (upgrades add none)."""
    standard = LicenceKind.STANDARD
    assert allowed_uses(Allowance.VOLUME, standard, 50) == 50
    assert allowed_uses(Allowance.PER_USER, standard, 30) == 30
    assert allowed_uses(Allowance.CONCURRENT, standard, 10) == 10
    assert allowed_uses(Allowance.SINGLE, standard, 7) == 1  # one, whatever was typed
    assert allowed_uses(Allowance.OEM, standard, None) == 1
    assert allowed_uses(Allowance.UNLIMITED, standard, None) is None
    assert allowed_uses(Allowance.VOLUME, LicenceKind.UPGRADE, 50) == 0


def test_an_expired_licence_stops_counting_after_its_last_day() -> None:
    """REQ-SAM-010 AC2."""
    ends = date(2027, 3, 31)
    assert in_force(ends, date(2027, 3, 31))
    assert not in_force(ends, date(2027, 4, 1))
    assert in_force(None, date(2099, 1, 1))  # perpetual


def test_keys_are_trimmed_kept_once_and_capped() -> None:
    kept, problems = clean_keys([" AAAA-1111 ", "", "AAAA-1111", "BBBB-2222"])
    assert (kept, problems) == (["AAAA-1111", "BBBB-2222"], [])
    assert clean_keys("AAAA")[1] == [("keys", "invalid_type")]
    assert clean_keys(["x" * 201])[1] == [("keys.0", "too_long")]
    assert clean_keys([f"K-{i}" for i in range(MAX_KEYS + 1)])[1] == [("keys", "too_many_keys")]


def test_options_are_short_texts_once_each() -> None:
    assert clean_options(["Retail", "Retail", " Volume agreement "]) == (
        ["Retail", "Volume agreement"],
        [],
    )
    assert clean_options([""])[1] == [("options", "invalid_value")]


def test_licence_rules_upgrade_quantity_renewal_and_dates() -> None:
    assert licence_problems({"kind": "upgrade"}, Allowance.VOLUME) == [("upgrades_id", "required")]
    assert licence_problems({"kind": "standard"}, Allowance.VOLUME) == [("quantity", "required")]
    assert licence_problems({"kind": "standard"}, Allowance.UNLIMITED) == []
    assert licence_problems({"quantity": 0}, Allowance.SINGLE) == [("quantity", "out_of_range")]
    assert licence_problems({"renewal": "custom"}, Allowance.SINGLE) == [
        ("renewal_months", "required")
    ]
    assert licence_problems({"renewal": "annual", "renewal_months": 3}, Allowance.SINGLE) == [
        ("renewal_months", "not_allowed")
    ]
    assert licence_problems(
        {"acquired_on": date(2027, 1, 2), "expires_on": date(2027, 1, 1)}, Allowance.SINGLE
    ) == [("expires_on", "before_acquired")]
