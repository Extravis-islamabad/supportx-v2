"""The pure rules of MonetX problems into incidents (WP-053 S7a). No I/O."""

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any, ClassVar

import pytest

from app.modules.monitoring_integrations.domain import problems as rules
from app.modules.monitoring_integrations.domain.problems import (
    Decision,
    Policy,
    ProblemKind,
    ProblemState,
    Severity,
)
from app.modules.monitoring_integrations.service.problems import MemoryReplay
from app.shared.crypto import signing

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def _item(**over: object) -> dict[str, object]:
    return {
        "id": "P-1",
        "version": 3,
        "state": "open",
        "severity": "major",
        "category": "Ping",
        "title": "Core switch down",
        "device_ids": ["d1", "d2", "d1"],
        "groups": ["dc-1"],
        "opened_at": "2026-12-01T11:55:00+00:00",
    } | over


def test_a_problem_is_read_with_ids_and_codes() -> None:
    found = rules.parse(_item())
    assert (found.external_id, found.version, found.state, found.severity) == (
        "P-1",
        3,
        ProblemState.OPEN,
        Severity.MAJOR,
    )
    assert found.device_ids == ("d1", "d2")  # repeats dropped
    assert found.opened_at == datetime(2026, 12, 1, 11, 55, tzinfo=UTC)


@pytest.mark.parametrize(
    ("over", "field"),
    [
        ({"version": -1}, "version"),
        ({"version": True}, "version"),
        ({"version": "3"}, "version"),
        ({"state": "gone"}, "state"),
        ({"severity": "apocalyptic"}, "severity"),
        ({"id": ""}, "id"),
        ({"id": "x" * 201}, "id"),
        ({"id": "bad\nid"}, "id"),
    ],
)
def test_an_unreadable_problem_is_refused_by_field(over: dict[str, object], field: str) -> None:
    with pytest.raises(rules.ProblemInvalid) as refused:
        rules.parse(_item(**over))
    assert refused.value.field == field


def test_a_naive_time_is_not_trusted() -> None:
    assert rules.parse(_item(opened_at="2026-12-01T11:55:00")).opened_at is None


def test_only_a_strictly_newer_version_is_handled() -> None:
    assert rules.is_newer(4, 3)
    assert not rules.is_newer(3, 3)
    assert not rules.is_newer(2, 3)
    assert rules.is_newer(0, None)


def test_the_policy_screens_by_severity_kind_group_and_ci_type() -> None:
    problem = rules.parse(_item())
    server = uuid.uuid4()
    assert rules.screen(None, problem, []) is Decision.NO_POLICY
    assert rules.screen(Policy(min_severity=Severity.CRITICAL), problem, []) is (
        Decision.IGNORED_SEVERITY
    )
    assert rules.screen(Policy(kinds=frozenset({ProblemKind.HARDWARE})), problem, []) is (
        Decision.IGNORED_KIND
    )
    mapped = Policy(
        kinds=frozenset({ProblemKind.CONNECTIVITY}),
        category_kinds={"ping": ProblemKind.CONNECTIVITY},
    )
    assert rules.screen(mapped, problem, []) is None
    assert rules.screen(Policy(groups=frozenset({"dc-2"})), problem, []) is Decision.IGNORED_GROUP
    typed = Policy(ci_type_ids=frozenset({server}))
    assert rules.screen(typed, problem, [uuid.uuid4()]) is Decision.IGNORED_CI_TYPE
    assert rules.screen(typed, problem, [server]) is None
    assert rules.screen(Policy(), problem, []) is None  # major meets the default minimum


def test_an_unmapped_category_reads_other() -> None:
    assert Policy().kind_of(rules.parse(_item(category="Weird"))) is ProblemKind.OTHER
    assert Policy().kind_of(rules.parse(_item(category=None))) is ProblemKind.OTHER


def test_severity_maps_to_priority_by_policy_then_default() -> None:
    assert Policy().priority_of(Severity.CRITICAL) == "p1"
    assert Policy().priority_of(Severity.WARNING) == "p4"
    assert Policy(priorities={Severity.MAJOR: "p1"}).priority_of(Severity.MAJOR) == "p1"


def test_simulate_counts_by_decision_and_writes_nothing() -> None:
    stored: list[tuple[rules.Problem, list[uuid.UUID]]] = [
        (rules.parse(_item(id=f"P{i}", severity=s)), [])
        for i, s in enumerate(["critical", "major", "minor", "warning", "minor"])
    ]
    assert rules.simulate(Policy(min_severity=Severity.MAJOR), stored) == {
        "created": 2,
        "ignored_severity": 3,
    }


def test_missing_rights_are_named_in_a_stable_order() -> None:
    assert rules.missing_rights(rules.REQUIRED_RIGHTS) == []
    assert rules.missing_rights(["incidents.view", "cmdb.view"]) == [
        "incidents.create",
        "incidents.edit",
        "incidents.assign",
        "incidents.change_priority",
        "incidents.resolve",
    ]


def test_rules_are_codes_and_ids_only() -> None:
    good = {
        "min_severity": "minor",
        "kinds": ["hardware"],
        "groups": ["dc-1"],
        "ci_type_ids": [str(uuid.uuid4())],
        "category_kinds": {"Ping": "connectivity"},
        "priorities": {"critical": "p1"},
        "template_id": str(uuid.uuid4()),
        "resolve_on_recovery": True,
    }
    assert rules.rule_problems(good) == []
    policy = rules.policy_from(good)
    assert policy.resolve_on_recovery
    assert policy.category_kinds == {"ping": ProblemKind.CONNECTIVITY}
    bad = {
        "min_severity": "huge",
        "kinds": ["weather"],
        "groups": "dc-1",
        "ci_type_ids": ["nope"],
        "category_kinds": {"x": "weather"},
        "priorities": {"critical": ""},
        "template_id": "nope",
        "resolve_on_recovery": "yes",
        "title": "free text",
    }
    assert {f for f, _ in rules.rule_problems(bad)} == {
        "min_severity",
        "kinds",
        "groups",
        "ci_type_ids",
        "category_kinds",
        "priorities",
        "template_id",
        "resolve_on_recovery",
        "title",
    }


def test_the_default_is_note_only_on_recovery() -> None:
    assert not Policy().resolve_on_recovery
    assert not rules.policy_from({}).resolve_on_recovery


def test_the_closed_lists() -> None:
    assert [k.value for k in ProblemKind] == [
        "availability",
        "performance",
        "capacity",
        "connectivity",
        "hardware",
        "security",
        "other",
    ]
    assert [s.value for s in Severity] == ["critical", "major", "minor", "warning"]


def test_the_kept_row_never_holds_the_title() -> None:
    kept = rules.kept(rules.parse(_item()), Decision.CREATED)
    assert "title" not in kept
    assert "Core switch down" not in str(kept)


def test_the_shared_signer_takes_two_secrets_and_a_five_minute_window() -> None:
    body = b'{"problems": []}'
    old, new = b"old-secret", b"new-secret"
    headers = signing.sign([old], int(NOW.timestamp()), body)
    now = int(NOW.timestamp())
    assert signing.verify([new, old], headers, body, now=now)  # during a rotation
    assert not signing.verify([new], headers, body, now=now)  # the old secret retired
    assert not signing.verify([old], headers, body + b" ", now=now)  # the body changed
    assert not signing.verify([old], headers, body, now=now + 301)  # outside the window
    assert signing.verify([old], headers, body, now=now + 299)


def test_a_delivery_id_is_remembered() -> None:
    replay = MemoryReplay()

    async def run() -> tuple[bool, bool]:
        before = await replay.seen("c:d1")
        await replay.remember("c:d1", 60)
        return before, await replay.seen("c:d1")

    assert asyncio.run(run()) == (False, True)


# --- the webhook's refusal does the same HMAC work (the coordinator's #660 ruling) --------------


def test_with_no_secret_the_hmac_is_still_computed_with_the_dummy_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.modules.monitoring_integrations.service import problems  # noqa: PLC0415

    asked: list[list[bytes]] = []
    real = signing.verify

    def spy(secrets: list[bytes], *args: object, **kwargs: object) -> bool:
        asked.append(list(secrets))
        return real(secrets, *args, **kwargs)  # type: ignore[arg-type]  # the real check, passed through

    monkeypatch.setattr(signing, "verify", spy)  # the module the service calls through
    body = b'{"problems": []}'
    headers = signing.sign([problems.DUMMY_KEY], int(NOW.timestamp()), body)
    # Even a body signed with the (published) dummy key is refused when no secret is set.
    assert problems._verified([], headers, body, NOW) is False  # noqa: SLF001
    assert asked == [[problems.DUMMY_KEY]]


def test_a_malformed_id_still_reaches_the_hmac_and_gets_the_same_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.modules.monitoring_integrations.service import problems  # noqa: PLC0415

    asked: list[list[bytes]] = []

    def spy(secrets: list[bytes], *args: object, **kwargs: object) -> bool:
        del args, kwargs
        asked.append(list(secrets))
        return False

    monkeypatch.setattr(signing, "verify", spy)  # the module the service calls through
    body = b'{"problems": []}'
    for tenant, connection in (("nope", str(uuid.uuid4())), (str(uuid.uuid4()), "nope")):
        with pytest.raises(problems.WebhookRefused):
            # No database is needed: a malformed ID never looks anything up (None would fail).
            asyncio.run(problems.receive(None, None, tenant, connection, {}, body, now=NOW))  # type: ignore[arg-type]  # see above
    assert asked == [[problems.DUMMY_KEY], [problems.DUMMY_KEY]]


# --- a read-only (suspended) licence makes no incidents (the coordinator's #660 note) ----------


def _read_only(monkeypatch: pytest.MonkeyPatch, state: str = "read_only") -> None:
    from app.modules import licensing  # noqa: PLC0415
    from app.modules.licensing import EntitlementState, Status  # noqa: PLC0415

    async def licensed(_tenant: uuid.UUID, _feature: object) -> bool:
        return True

    async def status(_tenant: uuid.UUID) -> Status:
        return Status(EntitlementState(state))

    monkeypatch.setattr(licensing, "has_feature", licensed)
    monkeypatch.setattr(licensing, "current_state", status)


@pytest.mark.parametrize("state", ["read_only", "invalid"])
def test_a_read_only_tenants_delivery_gets_the_same_refusal_after_the_hmac(
    monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    from app.modules.monitoring_integrations.service import problems  # noqa: PLC0415

    _read_only(monkeypatch, state)
    asked: list[list[bytes]] = []

    def spy(secrets: list[bytes], *args: object, **kwargs: object) -> bool:
        del args, kwargs
        asked.append(list(secrets))
        return False

    monkeypatch.setattr(signing, "verify", spy)
    with pytest.raises(problems.WebhookRefused):
        # The licence is read before any database: None proves nothing is looked up or written.
        asyncio.run(
            problems.receive(
                None,  # type: ignore[arg-type]  # see above
                None,  # type: ignore[arg-type]  # see above
                str(uuid.uuid4()),
                str(uuid.uuid4()),
                {},
                b"{}",
                now=NOW,
            )
        )
    assert asked == [[problems.DUMMY_KEY]]


@pytest.mark.parametrize(
    ("state", "writable"),
    [("active", True), ("grace", True), ("read_only", False), ("invalid", False)],
)
def test_only_an_active_or_grace_licence_may_write(
    monkeypatch: pytest.MonkeyPatch, state: str, *, writable: bool
) -> None:
    from app.modules.monitoring_integrations.service import writable as w  # noqa: PLC0415

    _read_only(monkeypatch, state)
    assert asyncio.run(w.may_write(uuid.uuid4())) is writable


@pytest.mark.parametrize("state", ["read_only", "invalid"])
def test_a_read_only_tenant_gets_no_topology_import(
    monkeypatch: pytest.MonkeyPatch, state: str
) -> None:
    """S6's import writes CIs: never for a tenant whose licence refuses writes (§13)."""
    from app.modules.monitoring_integrations.service import topology  # noqa: PLC0415

    _read_only(monkeypatch, state)

    class _Session:
        info: ClassVar[dict[str, Any]] = {}

    monkeypatch.setattr(topology, "_tenant", lambda _session: uuid.uuid4())
    monkeypatch.setattr(topology, "_due", _fail_if_read)
    assert asyncio.run(topology.run_tenant(_Session(), None)) == 0  # type: ignore[arg-type]  # a stand-in session


def test_catch_up_skips_a_read_only_tenant_without_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.modules.monitoring_integrations.service import problems  # noqa: PLC0415

    _read_only(monkeypatch)
    # No database (None): a skipped tenant reads nothing, writes nothing, raises nothing.
    found = asyncio.run(problems.catch_up(None, None, uuid.uuid4(), uuid.uuid4()))  # type: ignore[arg-type]  # see above
    assert found == {}


async def _fail_if_read(_session: object) -> list[Any]:
    """A read-only tenant's run must stop before looking for due connections."""
    msg = "read-only tenant: nothing may be read or written"
    raise AssertionError(msg)
