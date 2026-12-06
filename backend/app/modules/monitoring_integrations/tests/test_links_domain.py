"""REQ-INT-047: link templates are checked and values encoded (no I/O)."""

from urllib.parse import urlsplit

import pytest

from app.modules.monitoring_integrations.domain.links import (
    DEVICE_PLACEHOLDER,
    PROBLEM_PLACEHOLDER,
    TEMPLATE_MAX,
    clean_template,
    device_link,
    problem_link,
    render,
    template_ok,
)

BASE = "https://monetx.example.com"


@pytest.mark.parametrize(
    ("template", "base", "ok"),
    [
        ("https://monetx.example.com/problems/{problem_id}", BASE, True),
        ("https://MONETX.example.com/p?id={problem_id}#top", BASE, True),
        ("https://monetx.example.com:443/p/{problem_id}", BASE, True),  # the default port
        ("https://monetx.example.com/p", BASE, True),  # no placeholder: a fixed page
        ("http://monetx.local:8080/p/{problem_id}", "http://monetx.local:8080", True),
        ("https://other.example.com/p/{problem_id}", BASE, False),  # wrong host
        ("https://monetx.example.com.evil.io/p/{problem_id}", BASE, False),
        ("https://monetx.example.com:8443/p/{problem_id}", BASE, False),  # other port
        ("http://monetx.example.com/p/{problem_id}", BASE, False),  # other (default) port
        ("http://monetx.example.com:443/p/{problem_id}", BASE, False),  # other scheme (lane C)
        ("https://monetx.local:8080/p/{problem_id}", "http://monetx.local:8080", False),
        ("javascript:alert(1)//monetx.example.com/{problem_id}", BASE, False),
        ("ftp://monetx.example.com/{problem_id}", BASE, False),
        ("/problems/{problem_id}", BASE, False),  # relative
        ("//monetx.example.com/p/{problem_id}", BASE, False),  # scheme-relative
        ("https://user@monetx.example.com/p/{problem_id}", BASE, False),  # userinfo
        ("https://u:p@monetx.example.com/p/{problem_id}", BASE, False),
        ("https://monetx.example.com/p/{host_id}", BASE, False),  # the device's placeholder
        ("https://monetx.example.com/p/{other}", BASE, False),  # unknown placeholder
        ("https://monetx.example.com/p/{problem_id", BASE, False),  # stray brace
        ("https://{problem_id}.example.com/p", BASE, False),  # placeholder in the host
        ("https://monetx.example.com{problem_id}", BASE, False),  # placeholder in the netloc
        ("https://monetx.example.com/p /{problem_id}", BASE, False),  # whitespace
        ("https://monetx.example.com/p/\n{problem_id}", BASE, False),  # control character
        ("https://monetx.example.com:99999/p/{problem_id}", BASE, False),  # invalid port
        ("https://monetx.example.com/" + "a" * TEMPLATE_MAX, BASE, False),  # too long
    ],
)
def test_problem_template(template: str, base: str, ok: bool) -> None:
    assert template_ok(template, base, PROBLEM_PLACEHOLDER) is ok


def test_device_template_takes_only_host_id() -> None:
    assert template_ok(f"{BASE}/hosts/{{host_id}}", BASE, DEVICE_PLACEHOLDER)
    assert not template_ok(f"{BASE}/hosts/{{problem_id}}", BASE, DEVICE_PLACEHOLDER)


@pytest.mark.parametrize(("raw", "stored"), [(None, None), ("", None), ("  ", None), (" x ", "x")])
def test_empty_is_none(raw: str | None, stored: str | None) -> None:
    assert clean_template(raw) == stored


@pytest.mark.parametrize("value", ["a/b?c=d#e", "javascript:alert(1)", "../../admin", "@evil.io"])
def test_values_are_encoded(value: str) -> None:
    template = f"{BASE}/problems/{{problem_id}}"
    link = render(template, PROBLEM_PLACEHOLDER, value)
    parts = urlsplit(link)
    assert (parts.scheme, parts.hostname, parts.query, parts.fragment) == (
        "https",
        "monetx.example.com",
        "",
        "",
    )
    # One path segment under /problems/, whatever the value held.
    assert parts.path.count("/") == 2
    assert parts.path.startswith("/problems/")
    for raw in "/?#:@":
        assert raw not in parts.path.removeprefix("/problems/")


def test_encoding_of_a_known_value() -> None:
    assert render(f"{BASE}/p/{{problem_id}}", PROBLEM_PLACEHOLDER, "a/b?c=d#e") == (
        f"{BASE}/p/a%2Fb%3Fc%3Dd%23e"
    )
    assert render(f"{BASE}/p/{{problem_id}}", PROBLEM_PLACEHOLDER, "javascript:alert(1)") == (
        f"{BASE}/p/javascript%3Aalert%281%29"
    )


def test_no_template_no_link() -> None:
    assert problem_link(None, "42") is None
    assert device_link(None, "7") is None
    assert problem_link(f"{BASE}/p/{{problem_id}}", "42") == f"{BASE}/p/42"
    assert device_link(f"{BASE}/h/{{host_id}}", "7") == f"{BASE}/h/7"
