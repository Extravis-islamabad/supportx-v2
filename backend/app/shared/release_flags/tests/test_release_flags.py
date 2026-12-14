"""Release flags (ADR-058): one registry, settings override defaults, unknown codes are False."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.shared import release_flags
from app.shared.release_flags.registry import BY_CODE, FLAGS
from conftest import make_settings

# ADR-058 §6: unbuilt Enterprise modules start hidden; esm waits for the product owner.
SEEDED_OFF = {
    "projects",
    "msp",
    "sandbox",
    "config_as_code",
    "custom_functions",
    "compliance_packs",
}


def test_the_registry_holds_each_code_once_with_an_owner_and_a_label() -> None:
    assert len(BY_CODE) == len(FLAGS)
    for flag in FLAGS:
        assert flag.code == flag.code.strip().lower()
        assert flag.owner
        assert flag.label.startswith("feature.")


def test_the_seed_is_the_adr_list_all_off() -> None:
    assert {f.code for f in FLAGS} == SEEDED_OFF
    assert not any(f.default for f in FLAGS)
    assert "esm" not in BY_CODE  # waits for Haider (desks)


def test_settings_override_defaults_and_unknown_codes_are_ignored() -> None:
    release_flags.configure(make_settings(release_flags={"projects": True, "removed_flag": True}))
    values = release_flags.values()
    assert set(values) == SEEDED_OFF  # the registry's codes only, never "removed_flag"
    assert values["projects"] is True
    assert values["msp"] is False
    assert release_flags.enabled("removed_flag") is False
    assert release_flags.enabled("not_a_flag") is False


def test_no_setting_means_every_default() -> None:
    release_flags.configure(make_settings())
    assert release_flags.values() == {f.code: f.default for f in FLAGS}


def test_a_malformed_setting_fails_like_any_setting() -> None:
    with pytest.raises(ValueError, match="release_flags"):
        make_settings(release_flags={"projects": "maybe"})


def test_the_route_needs_a_signed_in_session() -> None:
    with TestClient(create_app(make_settings())) as client:
        response = client.get("/api/v1/release-flags")
    assert response.status_code == 401
