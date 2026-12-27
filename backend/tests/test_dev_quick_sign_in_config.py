"""The dev-only quick sign-in can't be switched on outside the local dev stack (D-151)."""

import uuid
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.main import create_app
from app.modules.identity_access.service.auth import quick_sign_in_secrets
from conftest import make_settings

ON = {
    "dev_quick_sign_in": True,
    "showcase_password": "Showcase-Dev-2026!",
    "showcase_totp_key": "k" * 40,
}


@pytest.mark.parametrize("profile", ["test", "production"])
def test_any_profile_but_dev_refuses_to_start_with_it(profile: str) -> None:
    with pytest.raises((ValidationError, ValueError), match="D-151"):
        Settings(profile=profile, **ON)  # type: ignore[arg-type]  # pydantic-settings init kwargs


@pytest.mark.parametrize("field", ["showcase_password", "showcase_totp_key"])
def test_the_persona_secrets_are_refused_outside_dev_too(field: str) -> None:
    with pytest.raises((ValidationError, ValueError), match="dev stack only"):
        Settings(profile="test", **{field: ON[field]})  # type: ignore[arg-type]


def test_on_in_dev_needs_both_secrets() -> None:
    with pytest.raises((ValidationError, ValueError), match="SHOWCASE_TOTP_KEY"):
        Settings(profile="dev", dev_quick_sign_in=True, showcase_password="x" * 16)  # type: ignore[arg-type]


def test_the_dev_profile_with_everything_starts() -> None:
    settings = make_settings(profile="dev", **ON)
    assert settings.dev_quick_sign_in
    create_app(settings)  # starts; the routes still answer 404 off the local address


# --- its own client (D-200) ----------------------------------------------------------------------


@pytest.mark.parametrize("profile", ["test", "production"])
@pytest.mark.parametrize(
    "field",
    [
        {"dev_quick_sign_in_client_secret": "quick-secret-" + "q" * 20},
        {"dev_quick_sign_in_client_id": "another-client"},
    ],
)
def test_the_quick_sign_in_client_is_refused_outside_dev(
    profile: str, field: dict[str, str]
) -> None:
    with pytest.raises((ValidationError, ValueError), match="D-200"):
        Settings(profile=profile, **field)  # type: ignore[arg-type]  # pydantic-settings init kwargs


@pytest.mark.parametrize("client_id", ["supportx-console", "supportx-portal"])
def test_the_quick_sign_in_client_is_never_the_console_or_portal(client_id: str) -> None:
    with pytest.raises((ValidationError, ValueError), match="D-200"):
        Settings(profile="dev", dev_quick_sign_in_client_id=client_id)


def test_the_quick_sign_in_client_has_its_own_id_by_default() -> None:
    settings = make_settings(
        profile="dev", **ON, dev_quick_sign_in_client_secret="quick-secret-" + "q" * 20
    )
    assert settings.dev_quick_sign_in_client_id == "supportx-quick-sign-in"
    assert settings.dev_quick_sign_in_client_id not in {
        settings.oidc_console_client_id,
        settings.oidc_portal_client_id,
    }
    production_default = Settings(profile="test")
    assert production_default.dev_quick_sign_in_client_secret is None


# --- the bank's own persona secrets (D-242) ------------------------------------------------------

BANK = {"bank_password": "Northwind-Dev-2026!", "bank_totp_key": "b" * 40}


@pytest.mark.parametrize("profile", ["test", "production"])
@pytest.mark.parametrize("field", ["bank_password", "bank_totp_key"])
def test_the_bank_secrets_are_refused_outside_dev(profile: str, field: str) -> None:
    with pytest.raises((ValidationError, ValueError), match="SUPPORTX_BANK_TOTP_KEY"):
        Settings(profile=profile, **{field: BANK[field]})  # type: ignore[arg-type]  # pydantic-settings init kwargs


def test_the_bank_secrets_are_optional_with_the_quick_sign_in_on() -> None:
    settings = make_settings(profile="dev", **ON)
    assert settings.bank_password is None
    assert settings.bank_totp_key is None
    # Not offered: never the showcase's secrets for the bank's personas.
    assert quick_sign_in_secrets(settings, "bank") is None
    assert quick_sign_in_secrets(settings, "showcase") is not None
    one_only = make_settings(profile="dev", **ON, bank_password=BANK["bank_password"])
    assert quick_sign_in_secrets(one_only, "bank") is None


def test_each_tenant_gets_its_own_secrets() -> None:
    settings = make_settings(profile="dev", **ON, **BANK)
    bank = quick_sign_in_secrets(settings, "bank")
    showcase = quick_sign_in_secrets(settings, "showcase")
    assert bank is not None
    assert showcase is not None
    assert [s.get_secret_value() for s in bank] == [BANK["bank_password"], BANK["bank_totp_key"]]
    assert [s.get_secret_value() for s in showcase] == [
        ON["showcase_password"],
        ON["showcase_totp_key"],
    ]
    assert quick_sign_in_secrets(settings, "demo") is None
    # SecretStr: never in a repr or a log line.
    assert BANK["bank_totp_key"] not in repr(settings)
    assert BANK["bank_password"] not in repr(settings)


def test_the_charts_guard_names_every_dev_only_secret() -> None:
    """Condition 5 without Helm (the render test needs it): the chart refuses every one."""
    guard = (
        Path(__file__).resolve().parents[2] / "deploy/helm/supportx/templates/_helpers.tpl"
    ).read_text(encoding="utf-8")
    listed = guard[guard.index('"SUPPORTX_DEV_QUICK_SIGN_IN"') :].split("}}", 1)[0]
    for name in (
        "dev_quick_sign_in",
        "showcase_password",
        "showcase_totp_key",
        "bank_password",
        "bank_totp_key",
        "dev_quick_sign_in_client_id",
        "dev_quick_sign_in_client_secret",
    ):
        assert name in Settings.model_fields
        assert f'"SUPPORTX_{name.upper()}"' in listed


QA_TENANT = uuid.UUID("0193f0a0-0000-7000-8000-0000000000a1")


@pytest.mark.parametrize("profile", ["test", "production"])
def test_the_qa_tenant_list_is_refused_outside_dev(profile: str) -> None:
    """D-245: the non-production list is the dev stack's; no customer install can name one."""
    with pytest.raises(ValidationError, match="SUPPORTX_QA_TENANT_IDS"):
        Settings(profile=profile, qa_tenant_ids=[QA_TENANT])  # type: ignore[arg-type]  # pydantic-settings init kwargs


def test_the_dev_profile_takes_qa_tenants_by_id_only() -> None:
    settings = Settings(profile="dev", qa_tenant_ids=[QA_TENANT])
    assert settings.qa_tenant_ids == [QA_TENANT]
    by_name: dict[str, object] = {"qa_tenant_ids": ["showcase"]}  # as the env would give a name
    with pytest.raises(ValidationError):
        Settings(profile="dev", **by_name)  # type: ignore[arg-type]  # a name, never
