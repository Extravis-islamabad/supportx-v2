"""Contract service targets (B8, D-229, 9014): the fields, the scorecard and the contract panel.

The incident world, as tests/db/test_contracts_api.py (whose helpers it reuses): org A's admin
holds every right; technicians read contracts. work_items' ticket-times read is replaced by a
fake registered through procurement's own port, so these tests pin procurement's side; work_items'
read is pinned by tests/db/test_ticket_times_for_contracts.py.
"""

import json
import uuid
from collections.abc import Iterator, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import TenantContext
from app.modules.procurement.service import scorecards as scorecard_service
from app.modules.procurement.service import ticket_times_port as port
from app.modules.procurement.service.ticket_times_port import TicketTimes
from app.shared.events import EventEnvelope
from tests.db import test_incidents_api
from tests.db.test_contract_renewals_api import _active
from tests.db.test_contracts_api import _add, _type, _vendor
from tests.db.test_incidents_api import World, field_codes, problem
from tests.db.test_knowledge_api import _match

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

BASE = "/procurement/contracts"
H = timedelta(hours=1)
LINKED: dict[uuid.UUID, list[TicketTimes]] = {}  # what the fake read answers, by contract


def _ticket(created: datetime, resolved: datetime | None, *, n: int | None = None) -> TicketTimes:
    return TicketTimes(
        id=uuid.UUID(int=n) if n is not None else uuid.uuid4(),
        type="incident",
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


async def _fake_times(
    session: AsyncSession,
    contract_ids: Sequence[uuid.UUID],
    *,
    since: datetime,
    until: datetime,
) -> Mapping[uuid.UUID, Sequence[TicketTimes]]:
    del session
    return {
        c: [t for t in LINKED.get(c, []) if since <= t.created_at < until] for c in contract_ids
    }


@pytest.fixture
def fake_times() -> Iterator[None]:
    """work_items' read replaced for the test, the real one put back after (never left off)."""
    real = port.ticket_times()
    port.register_ticket_times(_fake_times)
    LINKED.clear()
    try:
        yield
    finally:
        LINKED.clear()
        port.register_ticket_times(real)


async def test_targets_are_set_read_changed_cleared_and_kept_in_history(world: World) -> None:
    a = world.a
    vendor, kind = await _vendor(world, a, "Targets Ltd"), await _type(world, a)
    made = await _add(
        world, a, vendor=vendor, type_id=kind,
        response_target_hours=4, resolution_target_hours=24,
    )  # fmt: skip
    assert made.status_code == 201, made.text
    contract = made.json()
    assert (contract["response_target_hours"], contract["resolution_target_hours"]) == (4, 24)
    changed = await world.call(
        "PATCH", f"{BASE}/{contract['id']}", a, a.admin,
        json={"response_target_hours": None, "resolution_target_hours": 48},
        headers=_match(contract["version"]),
    )  # fmt: skip
    assert changed.status_code == 200, changed.text
    assert (changed.json()["response_target_hours"], changed.json()["resolution_target_hours"]) == (
        None,
        48,
    )
    history = await world.sql(
        "SELECT DISTINCT field FROM field_changes WHERE tenant_id = $1 AND record_id = $2"
        " AND field LIKE '%target_hours' ORDER BY field",
        a.tenant, uuid.UUID(contract["id"]),
    )  # fmt: skip
    assert [r["field"] for r in history] == ["resolution_target_hours", "response_target_hours"]
    event = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1 AND event_type"
        " = 'procurement.contract.changed' ORDER BY created_at DESC LIMIT 1",
        a.tenant,
    )  # fmt: skip
    payload = EventEnvelope.model_validate(json.loads(event[0]["envelope"])).payload
    assert set(payload["changed_fields"]) >= {"response_target_hours", "resolution_target_hours"}


async def test_targets_out_of_range_or_in_the_wrong_order_are_refused(world: World) -> None:
    a = world.a
    vendor, kind = await _vendor(world, a, "Order Ltd"), await _type(world, a)
    late = await _add(
        world, a, vendor=vendor, type_id=kind,
        response_target_hours=48, resolution_target_hours=24,
    )  # fmt: skip
    assert problem(late)[0] == 422
    assert field_codes(late) == {"response_target_hours": "contract_targets_order"}
    made = await _add(world, a, vendor=vendor, type_id=kind, resolution_target_hours=24)
    assert made.status_code == 201, made.text
    # Only the response sent: still checked against the stored resolution target.
    patched = await world.call(
        "PATCH", f"{BASE}/{made.json()['id']}", a, a.admin,
        json={"response_target_hours": 25}, headers=_match(made.json()["version"]),
    )  # fmt: skip
    assert field_codes(patched) == {"response_target_hours": "contract_targets_order"}
    for hours in (0, 8761):
        bad = await _add(world, a, vendor=vendor, type_id=kind, resolution_target_hours=hours)
        assert bad.status_code == 422, bad.text  # never stored, never read as 0
    rows = await world.sql(
        "SELECT count(*) AS n FROM contracts WHERE tenant_id = $1"
        " AND (resolution_target_hours = 0 OR resolution_target_hours > 8760)",
        a.tenant,
    )  # fmt: skip
    assert rows[0]["n"] == 0


async def test_a_renewed_contract_keeps_its_targets(world: World) -> None:
    a = world.a
    ends = date(2027, 2, 10)
    contract = await _active(world, ends, response_target_hours=2, resolution_target_hours=8)
    renewed = await world.call(
        "POST", f"{BASE}/{contract['id']}/renew", a, a.admin,
        json={"ends_on": (ends + timedelta(days=365)).isoformat()},
        headers=_match(contract["version"]),
    )  # fmt: skip
    assert renewed.status_code == 201, renewed.text
    assert (renewed.json()["response_target_hours"], renewed.json()["resolution_target_hours"]) == (
        2,
        8,
    )


@pytest.mark.usefixtures("fake_times")
async def test_the_scorecard_counts_linked_tickets_once_against_the_stricter_target(
    world: World,
) -> None:
    a = world.a
    vendor, kind = await _vendor(world, a, "Stricter Ltd"), await _type(world, a)
    loose = (await _add(world, a, vendor=vendor, type_id=kind, resolution_target_hours=8)).json()
    strict = (await _add(world, a, vendor=vendor, type_id=kind, resolution_target_hours=4)).json()
    now = datetime.now(UTC)
    shared = _ticket(now - 30 * H, now - 24 * H, n=1)  # 6 h: met under 8, missed under 4
    quick = _ticket(now - 30 * H, now - 29 * H, n=2)
    LINKED[uuid.UUID(loose["id"])] = [shared, quick]
    LINKED[uuid.UUID(strict["id"])] = [shared]
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        await scorecard_service.compute_scorecards(session, now, [uuid.UUID(vendor)])
    card = await world.call("GET", f"/procurement/vendors/{vendor}/scorecard", a, a.admin)
    assert card.status_code == 200, card.text
    last_90 = next(p for p in card.json()["periods"] if p["period"] == "last_90_days")
    resolution = last_90["service_targets"]["resolution"]
    assert (resolution["met"]["contract"], resolution["missed"]["contract"]) == (1, 1)
    assert resolution["pct"] == 50.0
    assert last_90["service_targets"]["response"]["pct"] is None  # nothing measured: never 0%
    assert str(shared.id) not in card.text  # counts only, never a ticket


@pytest.mark.usefixtures("fake_times")
async def test_the_contract_panel_shows_its_last_90_days_to_contract_readers(world: World) -> None:
    a = world.a
    vendor, kind = await _vendor(world, a, "Panel Ltd"), await _type(world, a)
    contract = (await _add(world, a, vendor=vendor, type_id=kind, response_target_hours=1)).json()
    now = datetime.now(UTC)
    LINKED[uuid.UUID(contract["id"])] = [
        _ticket(now - 5 * H, None),  # unresolved, past its 1 h: missed at once
        _ticket(now - 100 * 24 * H, None),  # raised before the 90 days: not counted
    ]
    panel = await world.call("GET", f"{BASE}/{contract['id']}/service-targets", a, a.tech_a)
    assert panel.status_code == 200, panel.text
    assert panel.json()["response"]["missed"] == {"contract": 1, "policy": 0}
    assert panel.json()["resolution"]["left_out"] == 1  # no target, no SLA policy
    gone = await world.call("GET", f"{BASE}/{uuid.uuid4()}/service-targets", a, a.tech_a)
    assert problem(gone)[0] == 404


async def test_without_work_items_read_the_panel_fails_closed_never_a_zero(world: World) -> None:
    a = world.a
    vendor, kind = await _vendor(world, a, "Closed Ltd"), await _type(world, a)
    contract = (await _add(world, a, vendor=vendor, type_id=kind)).json()
    real = port.ticket_times()
    port._TIMES.clear()  # noqa: SLF001 - the port unregistered, as before work_items imports
    try:
        panel = await world.call("GET", f"{BASE}/{contract['id']}/service-targets", a, a.admin)
    finally:
        port.register_ticket_times(real)
    assert problem(panel) == (409, "vendor_scorecard_unavailable")
