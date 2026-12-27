"""Release flags (ADR-058): one registry, settings override defaults, unknown codes are False."""

import pytest

from app.core.errors import NotFound
from app.shared import release_flags
from app.shared.release_flags.registry import BY_CODE, FLAGS
from conftest import make_settings

# ADR-058 §6: unbuilt Enterprise modules start hidden; esm (desks) is hidden for the POC (D-226).
SEEDED_OFF = {
    "esm",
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
    assert BY_CODE["esm"].default is False  # D-226: desks hidden until switched on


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


def test_a_released_route_is_not_found_while_its_flag_is_off() -> None:
    """D-226: the server hides unfinished work too; the route answers as if it didn't exist."""
    check = release_flags.released("esm")
    release_flags.configure(make_settings())
    with pytest.raises(NotFound) as refused:
        check()
    assert refused.value.code == "not_found"
    release_flags.configure(make_settings(release_flags={"esm": True}))
    check()  # on: the route runs
    release_flags.configure(make_settings())
    with pytest.raises(NotFound):
        release_flags.released("not_a_flag")()  # an unknown code is off
