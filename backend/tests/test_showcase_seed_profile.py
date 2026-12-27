"""D-242: the seed's tenant data moved into a Profile without changing the showcase (no DB)."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime

import pytest

from app.core.config import Settings
from app.modules.identity_access.domain import quick_sign_in as quick
from app.modules.licensing import Edition, SubscriptionPlan
from conftest import make_settings
from tooling import showcase_procurement as procurement
from tooling import showcase_seed as seed


def test_showcase_profile_holds_the_values_the_constants_had() -> None:
    profile = seed.SHOWCASE
    assert profile.slug == "showcase"
    assert profile.tenant_id == uuid.UUID("01900000-0000-7000-8000-00000005ca5e")
    assert profile.name == "Showcase Company"
    assert profile.domain == "showcase.test"
    assert profile.plan == SubscriptionPlan(
        edition=Edition.ENTERPRISE, starts_at=datetime(2026, 1, 1, tzinfo=UTC)
    )
    assert profile.org_description == "Showcase tenant for demos (SupportX showcase seed)"
    assert profile.password_env == "SUPPORTX_SHOWCASE_PASSWORD"
    assert profile.totp_key_env == "SUPPORTX_SHOWCASE_TOTP_KEY"
    assert profile.keys == uuid.UUID("5ca5e5ee-d000-4000-8000-000000000000")
    assert [s.email for s in profile.sign_ins] == [
        "admin@showcase.test",
        "tech@showcase.test",
        "lead@showcase.test",
        "approver@showcase.test",
        "requester@showcase.test",
        "newstarter@showcase.test",
    ]
    assert profile.admin.email == "admin@showcase.test"
    assert profile.technician.email == "tech@showcase.test"
    assert profile.requester.email == "requester@showcase.test"
    assert profile.new_starter.email == "newstarter@showcase.test"
    assert {profile.admin, profile.technician, profile.requester, profile.new_starter} <= set(
        profile.sign_ins
    )
    assert profile.sites == (
        ("Islamabad headquarters", "Asia/Karachi"),
        ("Dubai office", "Asia/Dubai"),
    )
    assert [name for name, _ in profile.groups] == [
        "Service desk",
        "Network and access",
        "Business applications",
    ]
    assert len(profile.people) == 10
    assert {r: p.email for r, p in profile.purchasing_people.items()} == {
        procurement.BUYER: "tech@showcase.test",
        procurement.FINANCE: "lead@showcase.test",
    }
    # Every step, in the order fill runs them (the showcase leaves none out).
    # Every step but the bank's (D-242): the showcase never seeds the bank's roles or data.
    assert profile.steps == frozenset(seed.Step) - {seed.Step.BANK, seed.Step.BRANDING}
    assert [s.value for s in seed.Step] == [
        "catalog",
        "sla_policies",
        "incidents",
        "lane_a",
        "dashboard",
        "knowledge",
        "releases",
        "assets",
        "stock",
        "audit",
        "scans",
        "cmdb",
        "software",  # VMQA-85
        "po_numbering",
        "purchasing",
        "bank",
        "branding",
        "history",
        "backdate",
        "sla_from_creation",
        "freshen",
    ]


def test_the_old_names_still_equal_the_showcase_profile() -> None:
    """Other tooling and tests import these names; they must keep meaning the showcase."""
    profile = seed.SHOWCASE
    assert profile.slug == seed.SLUG
    assert profile.tenant_id == seed.TENANT_ID
    assert profile.name == seed.TENANT_NAME
    assert profile.domain == seed.DOMAIN
    assert profile.plan == seed.PLAN
    assert profile.password_env == seed.PASSWORD_ENV
    assert profile.totp_key_env == seed.TOTP_KEY_ENV
    assert profile.keys == seed.KEYS
    assert profile.sign_ins == seed.SIGN_INS
    assert profile.admin == seed.ADMIN
    assert profile.technician == seed.TECHNICIAN
    assert profile.requester == seed.REQUESTER
    assert profile.new_starter == seed.NEW_STARTER
    assert profile.sites == seed.SITES
    assert profile.groups == seed.GROUPS
    assert profile.people == seed.PEOPLE
    assert profile.sign_in_groups == seed.SIGN_IN_GROUPS
    assert profile.departments == seed.DEPARTMENTS
    assert profile.sign_in_places == seed.SIGN_IN_PLACES
    assert profile.group_leads == seed.GROUP_LEADS
    assert profile.sign_in_roles == seed.SIGN_IN_ROLES
    assert profile.session_limits == seed.SESSION_LIMITS
    assert profile.purchasing_people == seed.PURCHASING_PEOPLE
    assert {"showcase": profile, "bank": seed.BANK} == seed.PROFILES


def test_refuse_accepts_only_a_known_profile_and_never_production(
    production_settings: Callable[..., Settings],
) -> None:
    settings = make_settings()
    production = production_settings()
    assert seed.refuse("showcase", settings) is None
    assert seed.refuse("bank", settings) is None  # D-242
    assert seed.refuse("nope", settings) == (
        "this seed only fills the tenants 'showcase', 'bank', never 'nope'"
    )
    assert seed.refuse("demo", settings) is not None  # the e2e suite's tenant, never
    assert seed.refuse("bank", production) == "refusing to run against production"
    assert seed.refuse("showcase", production) == "refusing to run against production"


@pytest.mark.parametrize(
    ("parts", "expected"),
    [
        # Computed from the code before D-242's refactor: the showcase's keys never change.
        (("site", "Dubai office"), "da3cf3f3-f07a-5696-9ff0-0447b3ee66d2"),
        (("incident", "0"), "f57b20a6-ad3f-5aab-badf-87c865a55b6d"),
        (("person", "ayesha.khan@showcase.test"), "c65d0495-a289-58ad-a0e2-ff5b7e7522c1"),
        (("asset", "product", "Toner"), "42de0499-91be-5b67-bc21-7865cf902ac8"),
        ((), "ccae7d45-7a65-5dbc-82e5-f12c7b4d75fd"),
    ],
)
def test_showcase_keys_are_unchanged(parts: tuple[str, ...], expected: str) -> None:
    assert seed.key(*parts) == expected
    assert seed.SHOWCASE.key(*parts) == expected
    assert seed.key(*parts, profile=seed.SHOWCASE) == expected


# --- D-242: the bank's quick sign-in personas, enrolled from the bank's own key ----------------


def test_the_bank_quick_sign_in_personas_are_the_bank_profiles_sign_ins() -> None:
    # D-255: every bank sign-in but the admin, which keeps real two-step sign-in.
    staff = [s for s in seed.BANK.sign_ins if s != seed.BANK_ADMIN]
    assert sorted(p.email for p in quick.personas_for("bank")) == sorted(s.email for s in staff)
    assert seed._persona(seed.BANK_ADMIN, seed.BANK) is None  # noqa: SLF001
    for person in staff:
        found = seed._persona(person, seed.BANK)  # noqa: SLF001 - the seed's own rule
        assert found is not None
        assert found.enrolled
        # Never enrolled by a showcase run (the showcase's key), nor the other way round.
        assert seed._persona(person, seed.SHOWCASE) is None  # noqa: SLF001
    for person in seed.SHOWCASE.sign_ins:
        assert seed._persona(person, seed.BANK) is None  # noqa: SLF001


def test_each_profile_falls_back_to_its_own_totp_key_setting() -> None:
    settings = make_settings(profile="dev", showcase_totp_key="s" * 40, bank_totp_key="b" * 40)
    assert seed._settings_totp_key(settings, seed.SHOWCASE) == "s" * 40  # noqa: SLF001
    assert seed._settings_totp_key(settings, seed.BANK) == "b" * 40  # noqa: SLF001
    showcase_only = make_settings(profile="dev", showcase_totp_key="s" * 40)
    assert seed._settings_totp_key(showcase_only, seed.BANK) is None  # noqa: SLF001
