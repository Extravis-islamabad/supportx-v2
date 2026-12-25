"""A file drop's settings rules (WP-065 I2; lane B's I2 conditions 1, 3 and 4). No I/O."""

import pytest

from app.modules.discovery.domain import file_drop as fd
from app.modules.discovery.domain import sources as rules

GOOD = {"url": "https://epm.example.com/export/assets.csv", "format": "csv"}


def test_a_good_drop_passes_and_reads_with_defaults() -> None:
    assert fd.problems(GOOD) == []
    full = {**GOOD, "format": "xlsx", "header_row": 3, "encoding": "windows-1256"}
    assert fd.problems(full) == []
    assert fd.with_defaults(GOOD) == {**GOOD, "header_row": 1, "encoding": "utf-8"}


def test_url_and_format_are_required() -> None:
    assert fd.problems({}) == [
        fd.SettingProblem("url", fd.SETTING_REQUIRED),
        fd.SettingProblem("format", fd.SETTING_REQUIRED),
    ]


def test_an_unknown_key_is_refused_once() -> None:
    sneaky = {**GOOD, "headers": {"Authorization": "Bearer abc"}, "token": "x"}
    assert fd.problems(sneaky) == [fd.SettingProblem("settings", fd.SETTINGS_NOT_ALLOWED)]
    # The shared reader reads the first sheet and detects the delimiter: no keys for them.
    for key, value in (("sheet", "Assets"), ("delimiter", ";")):
        assert fd.problems({**GOOD, key: value}) == [
            fd.SettingProblem("settings", fd.SETTINGS_NOT_ALLOWED)
        ]


@pytest.mark.parametrize(
    "url",
    [
        "http://epm.example.com/a.csv",  # https only
        "ftp://epm.example.com/a.csv",
        "sftp://epm.example.com/a.csv",  # not offered (12-24)
        "https://user:pass@epm.example.com/a.csv",  # no user info
        "https://token@epm.example.com/a.csv",
        "https://epm.example.com/a.csv#frag",
        "https://epm.example.com/a.csv#",
        "https:///a.csv",  # no host
        "https://epm.example.com:99999/a.csv",  # port out of range
        " https://epm.example.com/a.csv",
        "https://epm.exa\tmple.com/a.csv",  # urlsplit would drop the tab
        "https://epm.example.com/a\r\n.csv",
        "https://epm.example.com/a b.csv",
        "https://epm.example.com/a\x00.csv",
        "https://epm.example.com/a\x7f.csv",
        "https://epm.example.com/" + "a" * fd.URL_MAX,
        "",
        42,
    ],
)
def test_a_bad_address_is_refused(url: object) -> None:
    assert fd.url_problem(url) == fd.URL_INVALID
    assert fd.SettingProblem("url", fd.URL_INVALID) in fd.problems({**GOOD, "url": url})


@pytest.mark.parametrize(
    "url", ["https://h.example.com/a.csv?sig=abc", "https://h.example.com/a.csv?"]
)
def test_a_query_string_is_refused_not_stored(url: str) -> None:
    """Condition 4: a signed URL's token is a secret; refused rather than redacted."""
    assert fd.problems({**GOOD, "url": url}) == [fd.SettingProblem("url", fd.URL_QUERY_NOT_ALLOWED)]


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("format", "json"),
        ("format", "CSV"),
        ("header_row", 0),
        ("header_row", fd.HEADER_ROW_MAX + 1),
        ("header_row", True),
        ("header_row", "1"),
        ("encoding", "utf-16"),
        ("encoding", "UTF-8"),
    ],
)
def test_values_are_bounded(key: str, value: object) -> None:
    """Condition 3: every value from a closed list or a range, not only the keys."""
    assert fd.SettingProblem(key, fd.SETTING_INVALID) in fd.problems({**GOOD, key: value})


def test_bounds_are_inclusive() -> None:
    for row in (fd.HEADER_ROW_MIN, fd.HEADER_ROW_MAX):
        assert fd.problems({**GOOD, "header_row": row}) == []
    for encoding in fd.ENCODINGS:
        assert fd.problems({**GOOD, "encoding": encoding}) == []


def test_a_new_origin_clears_the_credential() -> None:
    """Condition 1: a re-pointed address never receives the old token."""
    before = {"url": "https://epm.example.com/export/a.csv"}
    same = [
        "https://epm.example.com/other/b.xlsx",  # another path on the same origin
        "https://EPM.example.com/export/a.csv",  # hosts are case-insensitive
        "https://epm.example.com:443/export/a.csv",  # the default port written out
    ]
    for url in same:
        assert not fd.credential_cleared(before, {"url": url}), url
    moved = [
        "https://attacker.example.net/export/a.csv",
        "https://epm.example.com:8443/export/a.csv",
        "https://epm.example.com.attacker.example.net/a.csv",
    ]
    for url in moved:
        assert fd.credential_cleared(before, {"url": url}), url
    assert fd.credential_cleared(before, {})  # an address removed
    assert fd.credential_cleared({}, before)  # set for the first time: nothing stored to keep


def test_shape_problems_routes_by_connector_with_dotted_fields() -> None:
    assert rules.shape_problems({}, GOOD, "file_drop") == []
    assert rules.shape_problems({}, {**GOOD, "header_row": 0}, "file_drop") == [
        rules.FieldProblem("settings.header_row", fd.SETTING_INVALID)
    ]
    # A REST pull has its own closed list (I3): a file drop's keys are unknown to it.
    assert rules.FieldProblem("settings", rules.SETTINGS_NOT_ALLOWED) in rules.shape_problems(
        {}, GOOD, "rest"
    )
    assert rules.shape_problems({}, GOOD, "mystery") == [
        rules.FieldProblem("settings", rules.SETTINGS_NOT_ALLOWED)
    ]


def test_a_source_edit_clears_the_credential_on_a_new_connector_or_origin() -> None:
    drop = {"connector": "file_drop", "settings": GOOD}
    moved = {**GOOD, "url": "https://attacker.example.net/a.csv"}
    assert not rules.credential_cleared(drop, drop)
    assert not rules.credential_cleared(drop, {**drop, "settings": {**GOOD, "format": "xlsx"}})
    assert rules.credential_cleared(drop, {**drop, "settings": moved})
    assert rules.credential_cleared(drop, {"connector": "rest", "settings": {}})
    rest = {"connector": "rest", "settings": {}}
    assert not rules.credential_cleared(rest, rest)
