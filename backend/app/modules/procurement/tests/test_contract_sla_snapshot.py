"""Contract service targets into the scorecard snapshot, and live on the contract (B8, 9014)."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from app.modules.procurement.domain.contract_sla import Targets
from app.modules.procurement.domain.scorecards import Window
from app.modules.procurement.service import realtime
from app.modules.procurement.service.scorecards import service_targets
from app.modules.procurement.service.ticket_times_port import TicketTimes

T0 = datetime(2027, 1, 4, 9, 0, tzinfo=UTC)
H = timedelta(hours=1)
WINDOW = Window(T0 - 10 * H, T0 + 100 * H)
NOW = T0 + 99 * H
A, B = uuid.UUID(int=10), uuid.UUID(int=11)


def times(
    n: int, *, created: datetime = T0, resolved: datetime | None = None, kind: str = "incident"
) -> TicketTimes:
    """A linked ticket as work_items' port returns it (no SLA policy)."""
    return TicketTimes(
        id=uuid.UUID(int=n),
        type=kind,
        created_at=created,
        first_responded_at=None,
        resolved_at=resolved,
        status_category="resolved" if resolved else "open",
        ended_at=None,
        ended_unresolved=False,
        response_sla_state=None,
        resolution_sla_state=None,
        response_breached=False,
        resolution_breached=False,
    )


def test_the_snapshot_counts_each_ticket_once_per_vendor_against_the_stricter_target() -> None:
    shared = times(1, resolved=T0 + 6 * H)  # on both contracts: 6 h against the stricter 4 h
    found = service_targets(
        [(A, Targets(None, 8)), (B, Targets(None, 4))],
        {A: [shared, times(2, resolved=T0 + H)], B: [shared]},
        WINDOW,
        NOW,
    )
    resolution = found["resolution"]
    assert resolution["met"] == {"contract": 1, "policy": 0}
    assert resolution["missed"] == {"contract": 1, "policy": 0}
    assert resolution["share"] == "50.0"
    # No response target and no SLA policy: both tickets left out of that measure.
    assert found["response"]["left_out"] == 2
    assert found["response"]["share"] is None


def test_only_tickets_raised_in_the_window_and_incidents_or_requests_count() -> None:
    before = times(1, created=WINDOW.start - H, resolved=T0)
    at_end = times(2, created=WINDOW.end, resolved=T0)  # half-open: the end is outside
    change = times(3, resolved=T0 + H, kind="change")
    request = times(4, resolved=T0 + H, kind="service_request")
    found = service_targets(
        [(A, Targets(1, 4))], {A: [before, at_end, change, request]}, WINDOW, NOW
    )
    assert found["resolution"]["met"]["contract"] == 1  # the request only
    assert found["resolution"]["left_out"] == 0


def test_the_snapshot_carries_counts_only_never_a_ticket() -> None:
    found = service_targets([(A, Targets(2, 4))], {A: [times(1, resolved=T0 + H)]}, WINDOW, NOW)
    assert set(found) == {"response", "resolution"}
    assert set(found["response"]) == {"share", "met", "missed", "open", "left_out"}
    assert str(uuid.UUID(int=1)) not in repr(found)


class _Actor:
    type = "user"
    id = "a0000000-0000-7000-8000-000000000001"


class _Envelope:
    def __init__(self, contract: uuid.UUID) -> None:
        self.tenant_id = uuid.uuid4()
        self.payload: dict[str, Any] = {
            "work_item_id": str(uuid.uuid4()),
            "contract_id": str(contract),
            "change": "added",
        }
        self.aggregate_version = 3
        self.actor = _Actor()


def test_a_link_change_refreshes_the_contract_page_with_the_contract_id_only() -> None:
    contract = uuid.uuid4()
    envelope = _Envelope(contract)
    route = realtime._contract_link_changed  # noqa: SLF001 - the route under test
    effects = asyncio.run(route(envelope, None))  # type: ignore[arg-type]  # a minimal envelope
    [publication] = effects.publications
    assert publication.type == realtime.CONTRACT_WORK_CHANGED
    assert publication.channel.kind == realtime.CONTRACT_KIND
    assert publication.ids == (str(contract),)
    assert envelope.payload["work_item_id"] not in repr(publication)  # never the ticket
    assert publication.fields == ()
