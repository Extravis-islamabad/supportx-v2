"""D-244 link-only approval (Haider 12-25): an item an admin marks, refused unless low-risk.

Real PostgreSQL with RLS. The catalogue refuses the mark on an item that issues an asset, grants
access (any fulfilment task or workflow), costs anything, or whose approvers aren't each one
person the requester doesn't choose; the link re-checks the request's own version and the live
item when it is used; the approval mail says which the link asks for.
"""

import uuid
from typing import Any

import pytest

from app.core.tenancy import TenantContext
from app.modules.service_catalog.service.catalog import item_at
from app.modules.work_items.service.approvals import ApprovalLinkHandler
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_approval_notifications import _mails
from tests.db.test_approvals_api import MANAGER, fresh, manager_of
from tests.db.test_catalog_api import add as add_item
from tests.db.test_incidents_api import CONSOLE, Org, World, problem
from tests.db.test_notifications_api import MAIL, run_engine
from tests.db.test_public_links_api import addressed, anonymous, token_for, waiting
from tests.db.test_service_requests_api import an_item, raise_request

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["addressed", "module_world", "shared_world"]  # the fixtures, re-used

APPROVAL = {**MANAGER["approval"], "link_only": True}
TASK = {"title": {"en": "Add to the VPN group"}}


async def _item_of(world: World, org: Org, record: dict[str, Any]) -> str:
    [row] = await world.sql(
        "SELECT catalog_item_id FROM work_items WHERE tenant_id = $1 AND id = $2",
        org.tenant,
        uuid.UUID(record["id"]),
    )
    return str(row["catalog_item_id"])


def _codes(response: Any) -> set[str]:  # noqa: ANN401 - an HTTP response
    assert response.status_code == 422, response.text
    return {e["code"] for e in response.json()["errors"] if e["field"] == "body.approval.link_only"}


async def _marked(world: World, org: Org, **over: Any) -> Any:  # noqa: ANN401 - JSON
    body: dict[str, Any] = {
        "questions": [
            {
                "key": "model",
                "label": {"en": "Model"},
                "kind": "choice",
                "required": True,
                "options": ["air", "pro"],
            }
        ],
        "group_id": str(org.ga),
        "default_priority": "p2",
        "approval": APPROVAL,
        **over,
    }
    return await add_item(world, org, org.admin, **body)


async def test_the_mark_is_refused_on_anything_that_isnt_low_risk(world: World) -> None:
    a = world.a
    plan = [{**TASK, "group_id": str(a.ga)}]
    assert _codes(await _marked(world, a, plan=plan)) == {"link_only_fulfilment_steps"}
    assert _codes(await _marked(world, a, price="10.00")) == {"link_only_has_cost"}
    assert _codes(await _marked(world, a, internal_cost="0.01")) == {"link_only_has_cost"}
    group = {"approvers": [{"kind": "group", "group_id": str(a.ga)}], "link_only": True}
    assert _codes(await _marked(world, a, approval=group)) == {"link_only_approvers"}
    both = await _marked(world, a, plan=plan, price="5.00")
    assert _codes(both) == {"link_only_fulfilment_steps", "link_only_has_cost"}
    free = await _marked(world, a, price="0.00")  # nothing to pay: allowed
    assert free.status_code == 201, free.text
    assert free.json()["approval"]["link_only"] is True


async def test_a_marked_item_keeps_its_mark_through_a_version_and_an_old_one_reads_unmarked(
    world: World,
) -> None:
    a = world.a
    item = await an_item(world, a, **MANAGER)  # published unmarked: version 1
    edited = await world.call(
        "PATCH",
        f"/catalog/items/{item['id']}",
        a,
        a.admin,
        json={"approval": APPROVAL},
        headers={"If-Match": f'"{item["version"]}"', **CONSOLE},
    )
    assert edited.status_code == 200, edited.text
    published = await world.call(
        "POST",
        f"/catalog/items/{item['id']}/publish",
        a,
        a.admin,
        json={},
        headers={"If-Match": f'"{edited.json()["version"]}"', **CONSOLE},
    )
    assert published.status_code == 200, published.text
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        numbers = [
            r["number"]
            for r in await world.sql(
                "SELECT number FROM catalog_item_versions WHERE tenant_id = $1 AND item_id = $2"
                " ORDER BY number",
                a.tenant,
                uuid.UUID(item["id"]),
            )
        ]
        first, last = numbers[0], numbers[-1]
        old = await item_at(session, uuid.UUID(item["id"]), first)
        new = await item_at(session, uuid.UUID(item["id"]), last)
    assert old is not None
    assert (old.approval or {}).get("link_only") is not True
    assert new is not None
    assert (new.approval or {}).get("link_only") is True


async def test_a_published_marked_item_refuses_an_edit_that_would_make_it_risky(
    world: World,
) -> None:
    a = world.a
    made = await _marked(world, a)
    assert made.status_code == 201, made.text
    item = made.json()
    refused = await world.call(
        "PATCH",
        f"/catalog/items/{item['id']}",
        a,
        a.admin,
        json={"price": "25.00"},
        headers={"If-Match": f'"{item["version"]}"', **CONSOLE},
    )
    assert _codes(refused) == {"link_only_has_cost"}  # refused, never silently unmarked


async def test_a_marked_items_link_decides_without_sign_in_until_the_item_changes(
    addressed: World,
) -> None:
    world = addressed
    a = world.a
    await manager_of(world, a.requester, a.tech_a)
    record = await waiting(world, a)  # from a marked item
    token = await token_for(world, a, record)
    peek = await anonymous(world, a, "peek", token=token)
    assert peek.status_code == 200, peek.text
    # The admin unmarks it and adds a price, then publishes: the mailed link now asks for sign-in.
    item_id = await _item_of(world, a, record)
    item = (await world.call("GET", f"/catalog/items/{item_id}", a, a.admin)).json()
    edited = await world.call(
        "PATCH",
        f"/catalog/items/{item_id}",
        a,
        a.admin,
        json={"approval": MANAGER["approval"], "price": "25.00"},
        headers={"If-Match": f'"{item["version"]}"', **CONSOLE},
    )
    assert edited.status_code == 200, edited.text
    published = await world.call(
        "POST",
        f"/catalog/items/{item_id}/publish",
        a,
        a.admin,
        json={},
        headers={"If-Match": f'"{edited.json()["version"]}"', **CONSOLE},
    )
    assert published.status_code == 200, published.text
    used = await anonymous(world, a, "use", token=token, body={"decision": "approve"})
    assert problem(used) == (403, "action_link_sign_in_required")
    assert (await fresh(world, a, record))["approval_status"] == "pending"


async def test_a_risky_change_to_the_live_row_alone_also_ends_the_link(addressed: World) -> None:
    """Both the request's version and the live item must pass: the live row is checked too."""
    world = addressed
    a = world.a
    await manager_of(world, a.requester, a.tech_a)
    record = await waiting(world, a)
    token = await token_for(world, a, record)
    await world.sql(  # the database as another path might leave it; the rule is re-read at use
        "UPDATE catalog_items SET internal_cost = 3 WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(await _item_of(world, a, record)),
    )
    used = await anonymous(world, a, "use", token=token, body={"decision": "approve"})
    assert problem(used) == (403, "action_link_sign_in_required")


async def test_a_missing_or_other_kind_approval_asks_for_sign_in(world: World) -> None:
    a = world.a
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        assert await ApprovalLinkHandler().sign_in_required(session, uuid.uuid4()) is True


async def test_the_approval_mail_says_what_the_link_asks_for(world: World) -> None:
    a = world.a
    await manager_of(world, a.requester, a.tech_a)
    marked = await waiting(world, a)
    unmarked_item = await an_item(world, a, **MANAGER)
    made = await raise_request(
        world, a, a.requester, catalog_item_id=unmarked_item["id"], answers={"model": "air"}
    )
    assert made.status_code == 201, made.text
    unmarked = made.json()
    await run_engine(world, a, settings=MAIL)
    for record, wanted, unwanted in (
        (marked, "without signing in", "after you sign in"),
        (unmarked, "after you sign in", "without signing in"),
    ):
        [mail_id] = (await _mails(world, a, record)).values()
        [row] = await world.sql("SELECT text_body FROM mail_messages WHERE id = $1", mail_id)
        assert wanted in row["text_body"], row["text_body"]
        assert unwanted not in row["text_body"]
