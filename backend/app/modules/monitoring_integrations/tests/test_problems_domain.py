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
    Screen,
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


def test_the_dormant_screen_still_screens_by_severity_kind_group_and_ci_type() -> None:
    # Outside D-194's basic scope: unreachable from the API and the handler, kept for later.
    problem = rules.parse(_item(category="connectivity"))
    server = uuid.uuid4()
    assert rules.screen(None, problem, []) is Decision.NO_POLICY
    assert rules.screen(Screen(min_severity=Severity.CRITICAL), problem, []) is (
        Decision.IGNORED_SEVERITY
    )
    assert rules.screen(Screen(kinds=frozenset({ProblemKind.HARDWARE})), problem, []) is (
        Decision.IGNORED_KIND
    )
    assert rules.screen(Screen(kinds=frozenset({ProblemKind.CONNECTIVITY})), problem, []) is None
    assert rules.screen(Screen(groups=frozenset({"dc-2"})), problem, []) is Decision.IGNORED_GROUP
    typed = Screen(ci_type_ids=frozenset({server}))
    assert rules.screen(typed, problem, [uuid.uuid4()]) is Decision.IGNORED_CI_TYPE
    assert rules.screen(typed, problem, [server]) is None
    stored: list[tuple[rules.Problem, list[uuid.UUID]]] = [
        (rules.parse(_item(id=f"P{i}", severity=s)), [])
        for i, s in enumerate(["critical", "major", "minor", "warning", "minor"])
    ]
    assert rules.simulate(Screen(), stored) == {"created": 2, "ignored_severity": 3}


def test_a_category_names_a_kind_or_reads_other() -> None:
    assert rules.kind_of(rules.parse(_item(category="Hardware"))) is ProblemKind.HARDWARE
    assert rules.kind_of(rules.parse(_item(category="Weird"))) is ProblemKind.OTHER
    assert rules.kind_of(rules.parse(_item(category=None))) is ProblemKind.OTHER


def test_severity_maps_to_priority_by_policy_then_default() -> None:
    assert Policy().priority_of(Severity.CRITICAL) == "p1"
    assert Policy().priority_of(Severity.WARNING) == "p4"
    assert Policy(priorities={Severity.MAJOR: "p1"}).priority_of(Severity.MAJOR) == "p1"
    assert Policy(priorities={Severity.MAJOR: "p1"}).priority_of(Severity.MINOR) == "p3"


def test_the_first_mapped_host_group_picks_the_group_else_the_fallback() -> None:
    network, servers, fallback = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    policy = Policy(group_map={"dc-1": network, "srv": servers}, fallback_group_id=fallback)
    assert policy.group_of(["edge", "srv", "dc-1"]) == servers  # the first one the map names
    assert policy.group_of(["edge"]) == fallback
    assert policy.group_of([]) == fallback
    assert Policy().group_of(["dc-1"]) is None  # no map, no fallback: the template's group


def test_missing_rights_are_named_in_a_stable_order() -> None:
    assert rules.missing_rights(rules.REQUIRED_RIGHTS) == []
    assert rules.missing_rights(["incidents.view", "cmdb.view"]) == [
        "incidents.create",
        "incidents.edit",
        "incidents.assign",
        "incidents.change_priority",
        "incidents.resolve",
    ]


def test_rules_hold_exactly_the_basic_scope() -> None:
    group, template = str(uuid.uuid4()), str(uuid.uuid4())
    good = {
        "priorities": {"critical": "p1", "warning": "p3"},
        "group_map": {"dc-1": group},
        "fallback_group_id": group,
        "template_id": template,
        "resolve_on_recovery": False,
    }
    assert rules.rule_problems(good) == []
    policy = rules.policy_from(good)
    assert policy.priorities == {Severity.CRITICAL: "p1", Severity.WARNING: "p3"}
    assert policy.group_map == {"dc-1": uuid.UUID(group)}
    assert policy.template_id == uuid.UUID(template)
    assert not policy.resolve_on_recovery
    assert rules.group_ids(good) == {uuid.UUID(group)}


@pytest.mark.parametrize(
    ("rules_in", "field"),
    [
        ({"min_severity": "minor"}, "min_severity"),  # D-194: screening is out of scope
        ({"kinds": ["hardware"]}, "kinds"),
        ({"groups": ["dc-1"]}, "groups"),
        ({"ci_type_ids": [str(uuid.uuid4())]}, "ci_type_ids"),
        ({"category_kinds": {"Ping": "connectivity"}}, "category_kinds"),
        ({"title": "free text"}, "title"),
        ({"priorities": {"critical": "p9"}}, "priorities"),
        ({"priorities": {"critical": "high"}}, "priorities"),
        ({"priorities": {"apocalyptic": "p1"}}, "priorities"),
        ({"priorities": ["p1"]}, "priorities"),
        ({"group_map": {"dc-1": "nope"}}, "group_map"),
        ({"group_map": {"": str(uuid.uuid4())}}, "group_map"),
        ({"group_map": {f"g{i}": str(uuid.uuid4()) for i in range(201)}}, "group_map"),
        ({"fallback_group_id": "nope"}, "fallback_group_id"),
        ({"template_id": "nope"}, "template_id"),
        ({"resolve_on_recovery": "yes"}, "resolve_on_recovery"),
    ],
)
def test_anything_else_is_refused_by_field(rules_in: dict[str, Any], field: str) -> None:
    assert [f for f, _ in rules.rule_problems(rules_in)] == [field]


def test_recovery_resolves_an_untouched_incident_by_default() -> None:
    # D-194: on by default; a worked incident stays open with a note (the entry point decides).
    assert Policy().resolve_on_recovery
    assert rules.policy_from({}).resolve_on_recovery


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


# --- the licence (D-201, ADR-055): problems are intake, topology pauses --------------------------


def _licensed(monkeypatch: pytest.MonkeyPatch, *, licensed: bool) -> None:
    from app.modules import licensing  # noqa: PLC0415

    async def has_feature(_tenant: uuid.UUID, _feature: object) -> bool:
        return licensed

    monkeypatch.setattr(licensing, "has_feature", has_feature)


def test_an_unlicensed_tenants_delivery_gets_the_same_refusal_after_the_hmac(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.modules.monitoring_integrations.service import problems  # noqa: PLC0415

    _licensed(monkeypatch, licensed=False)
    asked: list[list[bytes]] = []

    def spy(secrets: list[bytes], *args: object, **kwargs: object) -> bool:
        del args, kwargs
        asked.append(list(secrets))
        return False

    monkeypatch.setattr(signing, "verify", spy)
    with pytest.raises(problems.WebhookRefused):
        # The plan is read before any database: None proves nothing is looked up or written.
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


class _Reached(Exception):
    """The catch-up got past the licence and opened its tenant session."""


def test_a_read_only_licence_still_catches_up_problems(monkeypatch: pytest.MonkeyPatch) -> None:
    """D-201: MonetX alerts are intake: the catch-up never asks the read-only state."""
    from app.modules import licensing  # noqa: PLC0415
    from app.modules.monitoring_integrations.service import problems  # noqa: PLC0415

    async def never(*_args: object, **_kwargs: object) -> object:
        msg = "problems must not depend on the read-only state (D-201: intake keeps running)"
        raise AssertionError(msg)

    class _Database:
        def tenant_session(self, _context: object) -> object:
            raise _Reached

    _licensed(monkeypatch, licensed=True)
    for name in ("current_state", "writable_state", "may_write", "require_writable"):
        monkeypatch.setattr(licensing, name, never)
    with pytest.raises(_Reached):
        asyncio.run(problems.catch_up(_Database(), None, uuid.uuid4(), uuid.uuid4()))  # type: ignore[arg-type]  # stand-ins


def test_an_unlicensed_tenant_gets_no_topology_import(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.modules.monitoring_integrations.service import topology  # noqa: PLC0415

    _licensed(monkeypatch, licensed=False)

    class _Session:
        info: ClassVar[dict[str, Any]] = {}

    monkeypatch.setattr(topology, "_tenant", lambda _session: uuid.uuid4())
    monkeypatch.setattr(topology, "_due", _fail_if_read)
    assert asyncio.run(topology.run_tenant(_Session(), None)) == 0  # type: ignore[arg-type]  # a stand-in session


def test_a_read_only_tenants_topology_is_skipped_by_the_walk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Topology changes CIs in the background: paused while read-only (the coordinator)."""
    from app.modules.monitoring_integrations import module  # noqa: PLC0415 - the wired spec
    from app.modules.monitoring_integrations.service import topology  # noqa: PLC0415
    from app.shared import tenants  # noqa: PLC0415
    from app.shared.schedules import ScheduleSpec  # noqa: PLC0415

    writable, read_only = uuid.uuid4(), uuid.uuid4()

    async def all_tenants(_database: object) -> list[uuid.UUID]:
        return [writable, read_only]

    async def state(tenant: uuid.UUID, _session: object) -> tenants.WriteState:
        return tenants.WriteState(
            tenant == writable, "active" if tenant == writable else "read_only"
        )

    ran: list[uuid.UUID] = []

    class _Database:
        def tenant_session(self, context: Any) -> Any:  # noqa: ANN401 - a stand-in
            ran.append(context.tenant_id)
            return _NoSession()

    class _NoSession:
        async def __aenter__(self) -> object:
            return object()

        async def __aexit__(self, *_exc: object) -> None:
            return None

    async def run_tenant(_session: object, _settings: object) -> int:
        return 0

    monkeypatch.setattr(tenants, "tenant_ids", all_tenants)
    monkeypatch.setattr(topology, "run_tenant", run_tenant)
    monkeypatch.setattr(tenants, "_write_state", [state])
    asyncio.run(topology.topology_schedule(_Database(), None))  # type: ignore[arg-type]  # stand-ins
    assert ran == [writable]
    [spec] = [
        s
        for s in module.schedules
        if isinstance(s, ScheduleSpec) and s.name == "monitoring_integrations__topology"
    ]
    assert spec.when_read_only == tenants.Skip(tenants.PausedCategory.TOPOLOGY_IMPORT)


async def _fail_if_read(_session: object) -> list[Any]:
    """An unlicensed tenant's run must stop before looking for due connections."""
    msg = "unlicensed tenant: nothing may be read or written"
    raise AssertionError(msg)


def test_the_problems_catch_up_runs_every_five_minutes() -> None:
    # The approved and documented period (docs/architecture/monitoring.md): pinned here.
    from app.modules.monitoring_integrations import module  # noqa: PLC0415 - the wired spec
    from app.shared.schedules import ScheduleSpec  # noqa: PLC0415 - beside the spec it reads

    specs = [s for s in module.schedules if isinstance(s, ScheduleSpec)]
    [spec] = [s for s in specs if s.name == "monitoring_integrations__problems"]
    assert spec.every_seconds == 300
