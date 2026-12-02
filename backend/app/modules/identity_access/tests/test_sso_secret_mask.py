"""A typed secret that is Keycloak's mask is refused (the coordinator's #657 note).

On update, Keycloak's masked secret means "keep the stored one"; typed in as a new secret it
would set nothing new while looking saved, so validation refuses it with a labelled code.
"""

import pytest

from app.modules.identity_access.service import sso


def _oidc(secret: str | None) -> sso.SsoInput:
    return sso.SsoInput(
        preset="oidc",
        display_name="Corp",
        domains=["corp.example.test"],
        issuer="https://idp.example.test/realms/corp",
        client_id="supportx",
        client_secret=secret,
    )


@pytest.mark.parametrize("secret", ["**********", "*", "  ****  "])
@pytest.mark.parametrize("creating", [True, False])
def test_the_mask_typed_as_a_secret_is_refused(secret: str, *, creating: bool) -> None:
    codes = {p.code for p in sso._validate_oidc(_oidc(secret), creating=creating)}  # noqa: SLF001
    assert "sso_client_secret_masked" in codes


@pytest.mark.parametrize("secret", ["s3cret-*-value", "a*b", "**x**"])
def test_a_real_secret_with_asterisks_is_kept(secret: str) -> None:
    codes = {p.code for p in sso._validate_oidc(_oidc(secret), creating=False)}  # noqa: SLF001
    assert "sso_client_secret_masked" not in codes


def test_no_secret_on_update_keeps_the_stored_one() -> None:
    codes = {p.code for p in sso._validate_oidc(_oidc(None), creating=False)}  # noqa: SLF001
    assert not codes & {"sso_client_secret_masked", "sso_client_secret_required"}
