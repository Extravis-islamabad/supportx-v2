"""work_items' `approvers_of` (B3 receiving's separation of duties; lane C's review). Real Postgres.

Who approved a subject in its latest round: the deciding person of every APPROVED vote across
all its stages, plus the person a delegate decided for, plus the admin who decided an
administrators' row. Never a rejecter, never an older round, never a deleted row, never another
subject's or another kind's. Empty for a subject never asked.
"""

import uuid
from typing import Any

import pytest

from app.core.tenancy import TenantContext
from app.modules.work_items import approval_approvers_of
from tests.db import test_incidents_api
from tests.db.test_incidents_api import Org, World

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

KIND = "purchase_order"


async def _vote(world: World, org: Org, subject: uuid.UUID, **row: Any) -> None:  # noqa: ANN401 - the row's columns
    values = {
        "kind": KIND,
        "decided_by": None,
        "approver": None,  # the person the row asks; defaults to the one who decided
        "on_behalf_of": None,
        "administrators": False,
        "state": "approved",
        "round_": 1,
        "stage": 1,
        "deleted": False,
        **row,
    }
    await world.sql(
        "INSERT INTO work_item_approvals (id, tenant_id, subject_kind, subject_id, origin,"
        " approver_id, on_behalf_of_id, state, decided_by, decided_at, round, stage, deleted_at)"
        " VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, now(), $10, $11,"
        " CASE WHEN $12 THEN now() END)",
        uuid.uuid4(),
        org.tenant,
        values["kind"],
        subject,
        "administrators" if values["administrators"] else "named",
        None if values["administrators"] else (values["approver"] or values["decided_by"]),
        values["on_behalf_of"],
        values["state"],
        values["decided_by"],
        values["round_"],
        values["stage"],
        values["deleted"],
    )


async def _approvers(
    world: World, org: Org, subject: uuid.UUID, kind: str = KIND
) -> set[uuid.UUID]:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        return set(await approval_approvers_of(session, kind, subject))


async def test_the_latest_rounds_approvers_with_delegators_and_deciding_admins(
    world: World,
) -> None:
    a = world.a
    po = uuid.uuid4()
    # Round 1 (older): the lead approved. Round 2: stage 1 tech_a approved for the requester
    # (a delegate); stage 2 the admin decided the administrators' row; tech_b rejected; tech_c's
    # approval was deleted.
    await _vote(world, a, po, decided_by=a.lead, round_=1)
    await _vote(world, a, po, decided_by=a.tech_a, on_behalf_of=a.requester, round_=2)
    await _vote(world, a, po, decided_by=a.admin, administrators=True, round_=2, stage=2)
    await _vote(world, a, po, decided_by=a.tech_b, state="rejected", round_=2, stage=2)
    await _vote(world, a, po, decided_by=a.tech_c, round_=2, stage=2, deleted=True)
    assert await _approvers(world, a, po) == {a.tech_a, a.requester, a.admin}


async def test_a_pending_round_still_names_its_approvers_so_far(world: World) -> None:
    a = world.a
    po = uuid.uuid4()
    await _vote(world, a, po, decided_by=a.lead)
    await _vote(world, a, po, state="pending", approver=a.tech_a, stage=2)
    assert await _approvers(world, a, po) == {a.lead}


async def test_never_another_subjects_another_kinds_or_another_tenants(world: World) -> None:
    a, b = world.a, world.b
    po, other = uuid.uuid4(), uuid.uuid4()
    await _vote(world, a, other, decided_by=a.lead)
    await _vote(world, a, po, kind="asset_disposal", decided_by=a.tech_a)
    await _vote(world, b, po, decided_by=b.admin)
    assert await _approvers(world, a, po) == set()  # never asked as a purchase order here
    assert await _approvers(world, a, other) == {a.lead}
