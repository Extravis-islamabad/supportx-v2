"""Import sources' pure rules (WP-065 I1)."""

from datetime import UTC, datetime, timedelta

from app.modules.discovery.domain import sources as rules

NOW = datetime(2027, 1, 4, 9, 0, tzinfo=UTC)


def test_a_source_needs_a_name_and_a_sane_schedule() -> None:
    assert rules.problems("Bank EPM", 60) == []
    assert rules.problems("Bank EPM", None) == []  # manual only
    assert rules.problems("  ", 60) == [rules.FieldProblem("name", rules.NAME_REQUIRED)]
    assert rules.problems("x", 59) == [rules.FieldProblem("schedule_minutes", rules.SCHEDULE_RANGE)]
    assert rules.problems("x", rules.MAX_SCHEDULE_MINUTES + 1) == [
        rules.FieldProblem("schedule_minutes", rules.SCHEDULE_RANGE)
    ]


def test_the_next_run_follows_the_schedule_and_never_when_paused_or_manual() -> None:
    assert rules.next_run_at(NOW, 60, enabled=True) == NOW + timedelta(hours=1)
    assert rules.next_run_at(NOW, 60, enabled=False) is None
    assert rules.next_run_at(NOW, None, enabled=True) is None
    assert rules.is_due(NOW, NOW)
    assert not rules.is_due(NOW + timedelta(seconds=1), NOW)
    assert not rules.is_due(None, NOW)


def test_the_run_as_identity_is_named_after_its_source() -> None:
    assert rules.identity_name(" Bank EPM ") == "Import: Bank EPM"
    assert len(rules.identity_name("x" * 500)) == rules.NAME_MAX


def test_steering_changes_name_fields_never_values() -> None:
    before = {"mapping": ["serial"], "schedule_minutes": 60, "name": "a"}
    after = {"mapping": ["serial", "name"], "schedule_minutes": 60, "name": "b"}
    assert list(rules.steering_changes(before, after)) == ["mapping"]  # a rename is not steering


def test_connector_kinds_are_the_cores_source_kinds() -> None:
    assert {k.value for k in rules.ConnectorKind} == {"file_drop", "rest", "folder"}


def test_settings_stay_closed_and_scope_stays_small() -> None:
    """Lane B's #1069 review: settings are each connector's closed list (I2, I3); scope bounded."""
    rest = {"url": "https://graph.example.test/v1/devices", "auth": "api_key"}
    assert rules.shape_problems({}, rest, "rest") == []
    assert rules.shape_problems({"site": "HQ", "tags": ["a", "b"]}, rest, "rest") == []
    token = {**rest, "headers": {"Authorization": "Bearer abc"}}
    assert rules.shape_problems({}, token, "rest") == [
        rules.FieldProblem("settings", rules.SETTINGS_NOT_ALLOWED)
    ]
    big = {"x": "y" * rules.SCOPE_MAX_CHARS}
    deep: dict[str, object] = {"a": {"b": {"c": {"d": {"e": 1}}}}}
    assert rules._depth({"a": {"b": {"c": {"d": 1}}}}) == rules.SCOPE_MAX_DEPTH  # noqa: SLF001
    for scope in (big, deep):
        assert rules.shape_problems(scope, rest, "rest") == [
            rules.FieldProblem("scope", rules.SCOPE_TOO_LARGE)
        ]
