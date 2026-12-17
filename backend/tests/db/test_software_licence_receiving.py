"""Licences received from a purchase order line (WP-065 L3; REQ-SAM-010 AC3; 0275). Real Postgres.

The port procurement's receiving calls in its own transaction: one licence per receipt line,
with the received quantity, the line's cost and currency, the order, the vendor and the
received date; the built-in volume type. The same receipt again makes nothing new. A line with
no title, or a quantity below one, is refused. The order's page lists its licences, the cost
only for the money right; a reader without software.view is refused.
"""

import uuid
from decimal import Decimal
from typing import Any

import pytest

from app.core.errors import AppError
from app.core.tenancy import TenantContext
from app.modules import assets
from app.modules.assets.service import licence_receiving
from app.modules.identity_access import subject_for
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import CONSOLE, Org, World

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used


async def _title(world: World, org: Org) -> uuid.UUID:
    made = await world.call(
        "POST", "/software/titles", org, org.admin,
        json={"name": f"Received {uuid.uuid4().hex[:6]}"},
        headers={"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
    )  # fmt: skip
    assert made.status_code == 201, made.text
    return uuid.UUID(made.json()["id"])


async def _receive(world: World, org: Org, **receipt: Any) -> Any:  # noqa: ANN401 - the port's answer
    """The port, as procurement's receiving calls it: in one tenant transaction, as the admin."""
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        by = await subject_for(session, org.tenant, org.admin)
        return await assets.receive_licences(session, by, **receipt)


def _receipt(title: uuid.UUID | None, **changes: Any) -> dict[str, Any]:  # noqa: ANN401 - fields
    return {
        "receipt_id": uuid.uuid4(),
        "purchase_order_id": uuid.uuid4(),
        "line_id": uuid.uuid4(),
        "title_id": title,
        "vendor_id": None,
        "quantity": 20,
        "unit_cost": Decimal("12.50"),
        "currency": "PKR",
        **changes,
    }


async def test_a_receipt_makes_one_licence_with_the_lines_cost_and_order(world: World) -> None:
    a = world.a
    title = await _title(world, a)
    receipt = _receipt(title)
    [made] = await _receive(world, a, **receipt)
    assert made.quantity == 20
    assert made.display_id.startswith("LIC-")
    seen = await world.call("GET", f"/software/licences/{made.id}", a, a.admin)
    body = seen.json()
    assert (body["quantity"], body["purchase_cost"], body["currency"]) == (20, "250.00", "PKR")
    assert body["purchase_order_id"] == str(receipt["purchase_order_id"])
    assert body["purchase_order_line_id"] == str(receipt["line_id"])
    types = (await world.call("GET", "/software/licence-types", a, a.admin)).json()
    volume = next(t for t in types if t["code"] == "volume")
    assert body["licence_type_id"] == volume["id"]
    events = await world.sql(
        "SELECT event_type FROM outbox_events WHERE aggregate_id = $1", str(made.id)
    )
    assert [e["event_type"] for e in events] == ["assets.software_licence.changed"]


async def test_the_same_receipt_again_makes_nothing_new(world: World) -> None:
    """Belt and braces under lane B's Idempotency-Key: receipt_key is unique per tenant."""
    a = world.a
    receipt = _receipt(await _title(world, a))
    [first] = await _receive(world, a, **receipt)
    [again] = await _receive(world, a, **receipt)
    assert again.id == first.id
    # The coordinator's case: the same receipt with another quantity returns the original
    # licence as it was, never a changed one, and no error.
    [changed] = await _receive(world, a, **{**receipt, "quantity": 99})
    assert (changed.id, changed.quantity) == (first.id, first.quantity)
    kept = await world.call("GET", f"/software/licences/{first.id}", a, a.admin)
    assert kept.json()["quantity"] == 20
    rows = await world.sql(
        "SELECT count(*) AS n FROM software_licences WHERE tenant_id = $1 AND receipt_key = $2",
        a.tenant,
        str(receipt["receipt_id"]),
    )
    assert rows[0]["n"] == 1


async def test_a_second_partial_receipt_of_a_line_is_a_new_licence(world: World) -> None:
    a = world.a
    title = await _title(world, a)
    line, order = uuid.uuid4(), uuid.uuid4()
    [first] = await _receive(
        world, a, **_receipt(title, line_id=line, purchase_order_id=order, quantity=20)
    )
    [second] = await _receive(
        world, a, **_receipt(title, line_id=line, purchase_order_id=order, quantity=10)
    )
    assert first.id != second.id
    assert (first.quantity, second.quantity) == (20, 10)


async def test_a_line_with_no_title_or_no_quantity_is_refused(world: World) -> None:
    a = world.a
    with pytest.raises(AppError) as untitled:
        await _receive(world, a, **_receipt(None))
    assert untitled.value.errors[0].code == "software_licence_line_no_title"
    with pytest.raises(AppError) as empty:
        await _receive(world, a, **_receipt(await _title(world, a), quantity=0))
    assert empty.value.errors[0].code == "out_of_range"


async def test_the_orders_page_lists_its_licences_cost_for_the_money_right_only(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = world.a
    title, order = await _title(world, a), uuid.uuid4()
    for _ in range(2):
        await _receive(world, a, **_receipt(title, purchase_order_id=order))
    monkeypatch.setattr(licence_receiving, "FOR_PO_CAP", 1)
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        admin = await subject_for(session, a.tenant, a.admin)
        tech = await subject_for(session, a.tenant, a.tech_a)
        shown = await assets.licences_for_po(session, admin, order)
        assert (len(shown.items), shown.more, shown.cost) == (1, True, True)
        row, names = shown.items[0]
        assert row.purchase_order_id == order
        assert names.title is not None
        assert (await assets.licences_for_po(session, tech, order)).cost is False
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        requester = await subject_for(session, a.tenant, a.requester)
        with pytest.raises(AppError):  # no software.view
            await assets.licences_for_po(session, requester, order)


async def test_procurements_registry_reaches_assets_receiver(world: World) -> None:
    """Procurement can't import assets (a cycle): it calls the receiver assets registered."""
    from app.modules import procurement  # noqa: PLC0415 - the registry, as receiving reads it

    a = world.a
    title = await _title(world, a)
    receiver = procurement.licence_receiver()
    assert receiver is not None
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        by = await subject_for(session, a.tenant, a.admin)
        [made] = await receiver(
            session,
            by,
            procurement.LicenceReceipt(
                receipt_id=uuid.uuid4(),
                purchase_order_id=uuid.uuid4(),
                purchase_order_display_id="PO-77",
                line_id=uuid.uuid4(),
                title_id=title,
                vendor_id=None,
                quantity=3,
                unit_cost=Decimal(100),
                currency="PKR",
            ),
        )
    assert made.quantity == 3
    assert made.display_id.startswith("LIC-")


async def test_two_lines_of_one_receipt_make_two_licences_and_each_repeat_its_own(
    world: World,
) -> None:
    """Lane B's #1006 review: one delivery can hold Microsoft 365 x50 and Acrobat x10; the key
    is the receipt AND the line, so neither line ever gets the other's licence."""
    a = world.a
    office, acrobat = await _title(world, a), await _title(world, a)
    receipt_id, order = uuid.uuid4(), uuid.uuid4()
    first_line = _receipt(office, receipt_id=receipt_id, purchase_order_id=order, quantity=50)
    second_line = _receipt(acrobat, receipt_id=receipt_id, purchase_order_id=order, quantity=10)
    [m365] = await _receive(world, a, **first_line)
    [pdf] = await _receive(world, a, **second_line)
    assert m365.id != pdf.id
    assert (m365.quantity, pdf.quantity) == (50, 10)
    [m365_again] = await _receive(world, a, **first_line)
    [pdf_again] = await _receive(world, a, **second_line)
    assert (m365_again.id, pdf_again.id) == (m365.id, pdf.id)
