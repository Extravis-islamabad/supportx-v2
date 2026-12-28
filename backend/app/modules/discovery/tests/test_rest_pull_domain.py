"""A REST pull's settings rules (WP-065 I3; lane B's I3 review: Q1, conditions 1 and 7). No I/O."""

import pytest

from app.modules.discovery.domain import rest_pull as rp
from app.modules.discovery.domain import sources as rules
from app.modules.discovery.domain.file_drop import SettingProblem

HOST = "https://graph.example.test"
KEYED = {"url": f"{HOST}/v1/deviceManagement/managedDevices", "auth": "api_key"}
OAUTH = {
    "url": f"{HOST}/v1/deviceManagement/managedDevices",
    "auth": "oauth_client_credentials",
    "token_url": "https://login.example.test/tenant-for-tests/oauth2/token",
    "client_id": "client-for-tests",
    "scope": f"{HOST}/.default",
}


def test_good_settings_pass_and_read_with_defaults() -> None:
    assert rp.problems(KEYED) == []
    assert rp.problems(OAUTH) == []
    assert rp.with_defaults(KEYED) == {
        **KEYED,
        "api_key_header": "authorization_bearer",
        "items_path": ["value"],
        "paging": "next_link",
        "next_link_path": ["@odata.nextLink"],
    }
    full = {
        **KEYED,
        "api_key_header": "x_api_key",
        "items_path": ["data", "items"],
        "paging": "none",
    }
    assert rp.problems(full) == []


def test_url_and_auth_are_required_and_oauth_needs_its_token_address_and_client() -> None:
    assert rp.problems({}) == [
        SettingProblem("url", rp.SETTING_REQUIRED),
        SettingProblem("auth", rp.SETTING_REQUIRED),
    ]
    bare = {"url": KEYED["url"], "auth": "oauth_client_credentials"}
    assert rp.problems(bare) == [
        SettingProblem("token_url", rp.SETTING_REQUIRED),
        SettingProblem("client_id", rp.SETTING_REQUIRED),
    ]


def test_settings_for_the_other_auth_kind_are_refused() -> None:
    assert rp.problems({**KEYED, "client_id": "x"}) == [
        SettingProblem("client_id", rp.SETTING_NOT_FOR_AUTH)
    ]
    assert rp.problems({**OAUTH, "api_key_header": "x_api_key"}) == [
        SettingProblem("api_key_header", rp.SETTING_NOT_FOR_AUTH)
    ]


def test_an_unknown_key_is_refused_once() -> None:
    sneaky = {**KEYED, "headers": {"Authorization": "Bearer abc"}, "client_secret": "x"}
    assert rp.problems(sneaky) == [SettingProblem("settings", rp.SETTINGS_NOT_ALLOWED)]


@pytest.mark.parametrize(
    "query",
    [
        "$select=id,deviceName,serialNumber",
        "$filter=operatingSystem eq 'Windows'".replace(" ", "%20"),
        "$top=1000",
        "$top=1",
        "$orderby=deviceName",
        "$count=true",
        "$select=id&$top=50&$count=false",
    ],
)
def test_the_listed_odata_options_are_allowed(query: str) -> None:
    assert rp.url_problem(f"{KEYED['url']}?{query}") is None


@pytest.mark.parametrize(
    "query",
    [
        "sig=abc",  # an Azure SAS signature
        "sv=2024-01-01&se=2027-01-01&sp=r&sig=abc",
        "X-Amz-Signature=abc",
        "apikey=abc",
        "api_key=abc",
        "access_token=abc",
        "code=abc",
        "k=abc",
        "$expand=detectedApps",  # multiplies a page's size
        "$skip=100",  # paging belongs to the next link
        "$skiptoken=abc",
        "$top=0",
        "$top=1001",
        "$top=ten",
        "$top=١٠",  # Arabic-Indic digits are digits to str.isdigit, not to us  # noqa: RUF001
        "$count=yes",
        "$select=a&$select=b",  # each option once
        "$select=" + "a" * (rp.QUERY_VALUE_MAX + 1),
        "$filter=a%0Ab",  # a decoded line break
        "$select",  # strict parsing: no bare key
        "",  # a bare "?"
    ],
)
def test_anything_else_in_the_query_is_refused_and_never_stored(query: str) -> None:
    """Lane B's I3 Q1: a closed list, so a secret under a name nobody listed still can't land."""
    url = f"{KEYED['url']}?{query}"
    assert rp.url_problem(url) == rp.QUERY_NOT_ALLOWED
    assert SettingProblem("url", rp.QUERY_NOT_ALLOWED) in rp.problems({**KEYED, "url": url})


@pytest.mark.parametrize(
    "url",
    [
        "http://graph.example.test/v1/devices",
        "https://user:pass@graph.example.test/v1/devices",
        "https://graph.example.test/v1/devices#frag",
        "https://graph.example.test/v1/devices?$top=5#frag",
        "https://graph.example.test/v1/devices?$top=5 ",
        "https://graph.example.test/v1/devices?$select=a\tb",
        "https://graph.example.test/v1/devices?$select=a\r\nb",
        "https://graph.example.test/v1/devices?$select=" + "a" * rp.URL_MAX,
        "https:///v1/devices",
        "",
        42,
    ],
)
def test_a_bad_address_is_refused(url: object) -> None:
    assert rp.url_problem(url) == rp.URL_INVALID


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("auth", "basic"),
        ("auth", "none"),
        ("api_key_header", "X-Custom"),
        ("token_url", "https://login.example.test/token?client_secret=x"),
        ("token_url", "http://login.example.test/token"),
        ("client_id", ""),
        ("client_id", "a" * (rp.CLIENT_ID_MAX + 1)),
        ("client_id", "a\nb"),
        ("scope", "a" * (rp.SCOPE_MAX + 1)),
        ("items_path", "value"),  # a list of keys, never a dotted string
        ("items_path", []),
        ("items_path", ["a"] * (rp.PATH_PARTS_MAX + 1)),
        ("items_path", [""]),
        ("items_path", ["a\x00"]),
        ("next_link_path", [1]),
        ("paging", "offset"),  # lane B's I3 Q2: next link only for now
    ],
)
def test_values_are_bounded(key: str, value: object) -> None:
    base = OAUTH if key in {"token_url", "client_id", "scope"} else KEYED
    found = rp.problems({**base, key: value})
    assert any(p.key == key for p in found), found


def test_a_next_link_follows_the_address_rules_and_the_origin() -> None:
    """Lane B's I3 condition 1: the server's own query is allowed, the origin must not move."""
    configured = f"{KEYED['url']}?$top=100"
    following = f"{KEYED['url']}?$top=100&$skiptoken=opaque-for-tests"
    assert rp.next_link_problem(following) is None
    assert rp.same_origin(configured, following)
    assert rp.same_origin(configured, "https://GRAPH.example.test:443/v1/other?x=1")
    for elsewhere in (
        "https://attacker.example.net/v1/devices",
        "https://graph.example.test:8443/v1/devices",
        "https://graph.example.test.attacker.example.net/v1/devices",
    ):
        assert not rp.same_origin(configured, elsewhere), elsewhere
    bad: object
    for bad in (
        "http://graph.example.test/v1/devices",
        "https://u:p@graph.example.test/v1/devices",
        "https://graph.example.test/v1/devices?a=1#frag",
        "https://graph.example.test/v1/devices?a=1\r\nX: y",
        "https://graph.example.test/v1/devices?a=1 2",
        "https://graph.example.test/" + "a" * rp.URL_MAX,
        None,
        {},
    ):
        assert rp.next_link_problem(bad) == rp.URL_INVALID, bad


def test_the_credential_clears_on_a_new_origin_auth_kind_or_client() -> None:
    """Lane B's I3 condition 7."""
    assert not rp.credential_cleared(OAUTH, OAUTH)
    kept = [
        {**OAUTH, "url": f"{HOST}/beta/deviceManagement/managedDevices?$top=10"},
        {**OAUTH, "scope": "another-scope"},
        {**OAUTH, "token_url": "https://login.example.test/tenant-for-tests/v2/token"},
    ]
    for after in kept:
        assert not rp.credential_cleared(OAUTH, after), after
    cleared = [
        {**OAUTH, "url": "https://attacker.example.net/v1/devices"},
        {**OAUTH, "token_url": "https://attacker.example.net/token"},
        {**OAUTH, "client_id": "another-client"},
        {**KEYED},  # oauth → api_key
    ]
    for after in cleared:
        assert rp.credential_cleared(OAUTH, after), after


def test_a_credential_with_a_line_break_or_nul_is_refused() -> None:
    assert rp.credential_problem("fake-token-for-tests") is None
    for bad in ("a\rb", "a\nb", "a\r\nX-Injected: 1", "a\x00b"):
        assert rp.credential_problem(bad) == rp.CREDENTIAL_INVALID


def test_path_value_walks_objects_only() -> None:
    page = {"value": [{"id": "1"}], "@odata.nextLink": f"{HOST}/next", "data": {"items": []}}
    assert rp.path_value(page, ["value"]) == [{"id": "1"}]
    assert rp.path_value(page, ["@odata.nextLink"]) == f"{HOST}/next"
    assert rp.path_value(page, ["data", "items"]) == []
    assert rp.path_value(page, ["missing"]) is None
    assert rp.path_value(page, ["value", "0"]) is None  # never indexes into a list
    assert rp.path_value([1], ["value"]) is None


def test_shape_problems_and_credential_clearing_route_rest_pulls() -> None:
    assert rules.shape_problems({}, KEYED, "rest") == []
    assert rules.shape_problems({}, {**KEYED, "url": KEYED["url"] + "?sig=x"}, "rest") == [
        rules.FieldProblem("settings.url", rp.QUERY_NOT_ALLOWED)
    ]
    rest = {"connector": "rest", "settings": OAUTH}
    assert not rules.credential_cleared(rest, rest)
    assert rules.credential_cleared(rest, {**rest, "settings": {**OAUTH, "client_id": "other"}})
