"""The adapter over #647's entry point: the port's calls in, work items' keyword calls out.

No I/O: work items' three functions are replaced, so this checks only the translation (the
source, the closed note codes, refusals as the port's labelled code). The real entry point's
behaviour is #647's own tests; the handler's is tests/db/test_monitoring_problems.py.
"""

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any, Final

import pytest

from app.modules import work_items
from app.modules.monitoring_integrations.service import incident_port
from app.modules.monitoring_integrations.service.incident_adapter import (
    WorkItemsIncidentEntry,
    register,
)
from app.modules.monitoring_integrations.service.incident_port import IncidentRefused, NewIncident

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
CONNECTION = uuid.uuid4()
RECORD = uuid.uuid4()


def _ref(decision: str, *, created: bool = False) -> work_items.ExternalRecordRef:
    return work_items.ExternalRecordRef(RECORD, "INC-7", created, decision)  # type: ignore[arg-type]  # a literal in the test's hands


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    seen: list[tuple[str, dict[str, Any]]] = []

    async def create(_session: object, **kw: Any) -> work_items.ExternalRecordRef:  # noqa: ANN401 - recorded as given
        seen.append(("create", kw))
        if kw["template_id"] is None:
            code: Final = "template_unusable"
            raise work_items.ExternalProblemRefused(code)
        return _ref("created", created=True)

    async def update(_session: object, **kw: Any) -> work_items.ExternalRecordRef | None:  # noqa: ANN401 - recorded as given
        seen.append(("update", kw))
        return None

    async def recovered(_session: object, **kw: Any) -> work_items.ExternalRecordRef | None:  # noqa: ANN401 - recorded as given
        seen.append(("recovered", kw))
        return _ref("resolved" if kw["resolve"] else "noted")

    monkeypatch.setattr(work_items, "create_from_external_problem", create)
    monkeypatch.setattr(work_items, "update_from_external_problem", update)
    monkeypatch.setattr(work_items, "external_problem_recovered", recovered)
    return seen


def _incident(**over: Any) -> NewIncident:  # noqa: ANN401 - the dataclass's fields
    values: dict[str, Any] = {
        "connection_id": CONNECTION,
        "external_id": "P-1",
        "version": 2,
        "template_id": uuid.uuid4(),
        "priority": "p1",
        "group_id": None,
        "ci_ids": (uuid.uuid4(),),
        "subject": "Core switch down",
        "opened_at": NOW,
        "requester_id": None,
        "problem_code": "connectivity",
        "note_codes": ("external_problem.opened", "not.a.code"),
    }
    return NewIncident(**(values | over))


def test_create_names_the_monetx_source_and_sends_only_closed_note_codes(
    calls: list[tuple[str, dict[str, Any]]],
) -> None:
    actor: Any = object()  # passed through untouched
    ref = asyncio.run(WorkItemsIncidentEntry().create(None, actor, _incident()))  # type: ignore[arg-type]  # no session: replaced calls
    assert (ref.record_id, ref.display_id, ref.created, ref.decision) == (
        RECORD,
        "INC-7",
        True,
        "created",
    )
    [(name, sent)] = calls
    assert name == "create"
    assert sent["source"] == work_items.ExternalSource("monetx", CONNECTION)
    assert sent["note_codes"] == ["external_problem.opened"]
    assert sent["actor"] is actor
    assert (sent["external_id"], sent["version"], sent["priority"]) == ("P-1", 2, "p1")


def test_a_refusal_becomes_the_ports_labelled_code(
    calls: list[tuple[str, dict[str, Any]]],
) -> None:
    with pytest.raises(IncidentRefused) as refused:
        asyncio.run(
            WorkItemsIncidentEntry().create(None, object(), _incident(template_id=None))  # type: ignore[arg-type]  # no session: replaced calls
        )
    assert refused.value.code == "template_unusable"
    assert len(calls) == 1


def test_update_and_recovery_pass_the_key_and_the_choice(
    calls: list[tuple[str, dict[str, Any]]],
) -> None:
    entry = WorkItemsIncidentEntry()
    gone = asyncio.run(
        entry.update(
            None,  # type: ignore[arg-type]  # no session: replaced calls
            object(),  # type: ignore[arg-type]  # passed through untouched
            connection_id=CONNECTION,
            external_id="P-1",
            version=3,
            priority="p2",
            subject=None,
        )
    )
    assert gone is None  # a problem never made
    done = asyncio.run(
        entry.recovered(
            None,  # type: ignore[arg-type]  # no session: replaced calls
            object(),  # type: ignore[arg-type]  # passed through untouched
            connection_id=CONNECTION,
            external_id="P-1",
            version=4,
            recovered_at=NOW,
            resolve=True,
        )
    )
    assert done is not None
    assert done.decision == "resolved"
    assert [c[1]["resolve"] for c in calls if c[0] == "recovered"] == [True]


def test_register_wires_the_port() -> None:
    try:
        register()
        assert isinstance(incident_port.incident_entry(), WorkItemsIncidentEntry)
    finally:
        incident_port.clear_incident_entry()
