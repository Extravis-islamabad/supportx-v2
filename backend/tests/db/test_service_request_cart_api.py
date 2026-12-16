"""The portal cart (WP-047b S4b-2; REQ-SR-013 AC4). Real PostgreSQL and Valkey.

"Add to cart" checks a line exactly as submit raises it, and leaves NO trace (the coordinator's
condition): no request, no display number used, no history, no audit, no queued mail, no outbox
row (so no realtime message or mail can follow), and no new Valkey key. Each kind is counted
before and after, for a line that passes and for one that fails.
"""

import json
import uuid
from typing import Any

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_drafts_api import with_key_ring
from tests.db.test_incidents_api import CONSOLE, Org, World
from tests.db.test_service_requests_api import an_item

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixture, re-used

CHECK = "/service-requests/orders/check-line"

# Every place a raise writes, per tenant (the counter row by its prefix).
TRACES = {
    "requests": "SELECT count(*) AS n FROM work_items WHERE tenant_id = $1",
    "number": "SELECT coalesce(max(last_value), 0) AS n FROM display_id_sequences"
    " WHERE tenant_id = $1 AND prefix = 'SR'",
    "history": "SELECT count(*) AS n FROM field_changes WHERE tenant_id = $1",
    "audit": "SELECT (SELECT count(*) FROM audit_entries WHERE tenant_id = $1)"
    " + (SELECT count(*) FROM audit_queue WHERE tenant_id = $1) AS n",
    "mail": "SELECT count(*) AS n FROM mail_messages WHERE tenant_id = $1",
    "outbox": "SELECT count(*) AS n FROM outbox_events WHERE tenant_id = $1",
}


async def _traces(world: World, org: Org) -> dict[str, int]:
    counts: dict[str, int] = {}
    for kind, query in TRACES.items():
        (row,) = await world.sql(query, org.tenant)
        counts[kind] = int(row["n"])
    return counts


async def _keys(world: World) -> set[bytes]:
    cache = world.app.state.policy.cache
    prefix = world.app.state.settings.valkey_key_prefix
    return {k async for k in cache.client.scan_iter(match=f"{prefix}*")}


async def _check(world: World, org: Org, line: dict[str, Any]) -> Any:  # noqa: ANN401 - response
    return await world.call("POST", CHECK, org, org.requester, json=line, headers=CONSOLE)


def _line(item: dict[str, Any], model: str = "air") -> dict[str, Any]:
    return {"catalog_item_id": item["id"], "answers": {"model": model}, "subject": "A laptop"}


async def test_a_good_line_is_checked_and_leaves_no_trace(world: World) -> None:
    a = world.a
    item = await an_item(world, a)
    warm = await _check(world, a, _line(item))  # caches and the rate limit counter exist now
    assert warm.status_code == 204, warm.text
    before, keys = await _traces(world, a), await _keys(world)
    checked = await _check(world, a, _line(item))
    assert checked.status_code == 204, checked.text
    assert await _traces(world, a) == before
    assert await _keys(world) == keys  # no new Valkey key (values of the counter aside)
    # The number was never used: the next real request takes the next one.
    made = await world.call(
        "POST",
        "/service-requests",
        a,
        a.requester,
        json={**_line(item), "requester_id": str(a.requester)},
        headers={"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
    )
    assert made.status_code == 201, made.text
    assert made.json()["display_id"] == f"SR-{before['number'] + 1}"


async def test_a_bad_line_says_why_and_leaves_no_trace(world: World) -> None:
    a = world.a
    item = await an_item(world, a)
    before = await _traces(world, a)
    refused = await _check(world, a, _line(item, "not-a-choice"))
    assert refused.status_code == 422, refused.text
    fields = [e["field"] for e in refused.json()["errors"]]
    assert fields, refused.text
    assert all(f.startswith("body.") for f in fields), fields
    assert await _traces(world, a) == before


async def test_another_tenant_cannot_check_this_tenants_item(world: World) -> None:
    a = world.a
    item = await an_item(world, a)
    # Another tenant's person can't check this tenant's item (RLS: not found, no trace).
    b = world.b
    before = await _traces(world, a)
    other = await world.call("POST", CHECK, b, b.requester, json=_line(item), headers=CONSOLE)
    assert other.status_code in {404, 422}, other.text
    assert await _traces(world, a) == before


ORDERS = "/service-requests/orders"
LIMIT_ONCE = {"request_limit": 1, "request_limit_days": 730, "over_limit": "refuse"}


async def _submit(world: World, org: Org, lines: list[dict[str, Any]]) -> Any:  # noqa: ANN401
    return await world.call(
        "POST",
        ORDERS,
        org,
        org.requester,
        json={"lines": lines},
        headers={"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
    )


async def test_every_bad_line_is_reported_at_once_and_nothing_is_made(world: World) -> None:
    """Lane A's #981 follow-up: lines 0 and 2 are bad, line 1 good; both bad ones are named in one
    answer, and nothing at all is made (all or none)."""
    a = world.a
    item = await an_item(world, a)
    before = await _traces(world, a)
    made = await _submit(world, a, [_line(item, "bad-1"), _line(item), _line(item, "bad-2")])
    assert made.status_code == 422, made.text
    lines = {e["field"].split(".")[2] for e in made.json()["errors"]}
    assert lines == {"0", "2"}, made.text
    assert await _traces(world, a) == before


async def test_a_limit_right_after_an_undone_line_does_not_count_it(world: World) -> None:
    """Lane A's #981 condition: an item limited to one per person, a bad line for it, then a good
    line for it: the undone line never counts, so the good one is within the limit (only line 0
    is refused); and the failed order counted nothing, so the one line alone is then made."""
    a = world.a
    once = await an_item(world, a, **LIMIT_ONCE)
    failed = await _submit(world, a, [_line(once, "bad"), _line(once)])
    assert failed.status_code == 422, failed.text
    fields = [e["field"] for e in failed.json()["errors"]]
    assert fields, failed.text
    assert all(f.startswith("body.lines.0.") for f in fields), fields  # line 1 was within limit
    ok = await _submit(world, a, [_line(once)])
    assert ok.status_code == 201, ok.text  # nothing from the failed orders counted either


async def test_an_undone_attempt_leaves_no_session_state(world: World) -> None:
    """Lane A's #981 condition: an undone line leaves nothing in session.info (a pending audit
    save, an after-commit callback, a memo): new keys go, lists are cut back."""
    from app.core.tenancy import TenantContext  # noqa: PLC0415 - this test only
    from app.modules.work_items.service import orders  # noqa: PLC0415

    a = world.a
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        session.info["before"] = ["kept"]
        attempt = orders._Attempt(session)  # noqa: SLF001 - the helper under test
        await attempt.start()
        session.info["before"].append("from the line")
        session.info["memo"] = {"row": "gone"}
        await attempt.undo()
        assert session.info["before"] == ["kept"]
        assert "memo" not in session.info
        kept = orders._Attempt(session)  # noqa: SLF001
        await kept.start()
        session.info["before"].append("a good line")
        await kept.keep()
        assert session.info["before"] == ["kept", "a good line"]  # a kept line keeps its state


async def test_an_item_that_asks_for_files_never_goes_in_the_cart(world: World) -> None:
    """A cart never keeps upload IDs (lane B's rules): an item with an attachment question (V1:
    any, the coordinator) is refused for the cart, naming the item field, with no trace."""
    a = world.a
    item = await an_item(
        world,
        a,
        questions=[
            {
                "key": "model",
                "label": {"en": "Model"},
                "kind": "choice",
                "required": True,
                "options": ["air", "pro"],
            },
            {"key": "docs", "label": {"en": "Documents"}, "kind": "attachment"},
        ],
    )
    before = await _traces(world, a)
    refused = await _check(world, a, _line(item))
    assert refused.status_code == 422, refused.text
    assert [(e["field"], e["code"]) for e in refused.json()["errors"]] == [
        ("body.catalog_item_id", "catalog_item_not_for_cart")
    ]
    assert await _traces(world, a) == before


CART = "/drafts/cart"


async def _keep_cart(world: World, org: Org, lines: list[dict[str, Any]], version: int) -> Any:  # noqa: ANN401 - the response
    return await world.call(
        "PUT",
        CART,
        org,
        org.requester,
        json={"values": {"lines": lines}},
        headers={"If-Match": f'"{version}"', **CONSOLE},
    )


async def _count(world: World, org: Org) -> int:
    counted = await world.call("GET", f"{CART}/count", org, org.requester, headers=CONSOLE)
    assert counted.status_code == 200, counted.text
    return int(counted.json()["count"])


async def test_the_cart_is_kept_counted_and_emptied_by_its_order(world: World) -> None:
    """AC4: the cart is the owner's kept draft; the badge's count comes from the server, and a
    change tells the owner's own channel the form and version only; the order empties it."""
    with_key_ring(world)  # drafts are sealed: a key ring for this test (restored after)
    a = world.a
    item = await an_item(world, a)
    assert await _count(world, a) == 0  # no cart yet
    kept = await _keep_cart(world, a, [_line(item), _line(item, "pro")], 0)
    assert kept.status_code == 200, kept.text
    version = kept.json()["version"]
    assert await _count(world, a) == 2
    told = await world.sql(
        "SELECT envelope->'payload' AS payload FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'work_items.draft.changed' ORDER BY id DESC LIMIT 1",
        a.tenant,
    )
    assert set(json.loads(told[0]["payload"])) == {"owner_id", "form_key", "version"}
    made = await world.call(
        "POST",
        ORDERS,
        a,
        a.requester,
        json={"lines": [_line(item), _line(item, "pro")], "cart_version": version},
        headers={"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
    )
    assert made.status_code == 201, made.text
    assert await _count(world, a) == 0  # emptied with the order, in its transaction


async def test_a_cart_changed_in_another_tab_is_refused_and_nothing_is_made(world: World) -> None:
    """The coordinator's condition: submitting a cart at an old version is a 409, never a silent
    partial order; the cart stays as the other tab left it."""
    with_key_ring(world)  # drafts are sealed: a key ring for this test (restored after)
    a = world.a
    item = await an_item(world, a)
    first = await _keep_cart(world, a, [_line(item)], 0)
    second = await _keep_cart(world, a, [_line(item), _line(item, "pro")], first.json()["version"])
    assert second.status_code == 200, second.text
    before = await _traces(world, a)
    stale = await world.call(
        "POST",
        ORDERS,
        a,
        a.requester,
        json={"lines": [_line(item)], "cart_version": first.json()["version"]},
        headers={"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
    )
    assert stale.status_code == 409, stale.text
    assert stale.json()["code"] == "cart_changed"
    assert (await _traces(world, a))["requests"] == before["requests"]
    assert await _count(world, a) == 2  # the other tab's cart, untouched


async def test_a_cart_holding_a_file_word_or_a_wrong_shape_is_refused(world: World) -> None:
    """Lane A's conditions, through the API: the incident-draft rules and the cart's own."""
    with_key_ring(world)  # drafts are sealed: a key ring for this test (restored after)
    a = world.a
    item = await an_item(world, a)
    bad = await _keep_cart(world, a, [{**_line(item), "attachment_ids": ["x"]}], 0)
    assert bad.status_code == 422, bad.text
    assert [e["code"] for e in bad.json()["errors"]] == ["draft_not_values"]
    assert await _count(world, a) == 0


async def test_an_item_retired_since_stays_in_the_cart_marked_not_offered(world: World) -> None:
    """The plan's retired line: it stays in the cart, marked; the badge still counts it, and
    submitting it is refused by its line with nothing made."""
    from tests.db.test_catalog_admin_api import patch  # noqa: PLC0415 - its helper
    from tests.db.test_catalog_api import ITEMS as ITEMS_PATH  # noqa: PLC0415

    with_key_ring(world)  # drafts are sealed: a key ring for this test (restored after)
    a = world.a
    kept_item, gone_item = await an_item(world, a), await an_item(world, a)
    kept = await _keep_cart(world, a, [_line(kept_item), _line(gone_item)], 0)
    assert kept.status_code == 200, kept.text
    retired = await patch(
        world, a, a.admin, f"{ITEMS_PATH}/{gone_item['id']}", gone_item["version"], status="retired"
    )
    assert retired.status_code == 200, retired.text
    offered = await world.call("GET", f"{CART}/offered", a, a.requester, headers=CONSOLE)
    assert offered.status_code == 200, offered.text
    assert offered.json()["offered"] == [True, False]
    assert await _count(world, a) == 2
    before = await _traces(world, a)
    refused = await _submit(world, a, [_line(kept_item), _line(gone_item)])
    assert refused.status_code in {404, 422}, refused.text
    assert (await _traces(world, a))["requests"] == before["requests"]
