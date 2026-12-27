"""Software licences and licence types (WP-065 L2; REQ-SAM-009..011; 0254). Real PostgreSQL.

The 11 built-in types are there on first use (SAM-009); a type in use, and a built-in one, is
never removed (AC3). A licence is standard or upgrade (an upgrade names the licence it upgrades,
SAM-010 AC1); one linked to a purchase order line takes that order, and only a software line for
its own title is accepted (AC3, lane B's port). Keys are sealed: the column never holds them in
clear, the API never returns them except through the audited reveal behind its right, and no
event or history row carries them (SAM-011). The cost follows D-164. Two writes at one version
give one 409 (rule 5g). Tenant B never reads or writes tenant A's licences (rule 5a).
"""

import asyncio
import json
import logging
import uuid
from typing import Any

import asyncpg
import pytest
import structlog
from fastapi import Request
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError

from app.core.recent_auth import SignInFreshness, record_freshness
from app.core.tenancy import SESSION_RESOLVER_STATE, TenantContext
from app.modules.assets.infra.models import SoftwareLicence
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_contracts_api import _add as _add_contract
from tests.db.test_contracts_api import _grant, _vendor
from tests.db.test_contracts_api import _type as _contract_type
from tests.db.test_drafts_api import with_key_ring
from tests.db.test_incidents_api import CONSOLE, Org, World, problem
from tests.db.test_users_api import seed_users

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used

BASE = "/software"
ORDERS = "/procurement/purchase-orders"
KEY = "ABCD-EFGH-IJKL-MNOP"


def _parts(secret: str, size: int = 6) -> set[str]:
    """Every run of `size` characters of a secret: "any part of it" (D-239)."""
    return {secret[i : i + size] for i in range(len(secret) - size + 1)}


def _match(version: int) -> dict[str, str]:
    return {"If-Match": f'"{version}"', **CONSOLE}


def _new() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4()), **CONSOLE}


async def _title(world: World, org: Org) -> dict[str, Any]:
    made = await world.call(
        "POST", f"{BASE}/titles", org, org.admin,
        json={"name": f"Office {uuid.uuid4().hex[:6]}"}, headers=_new(),
    )  # fmt: skip
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _types(world: World, org: Org) -> dict[str, dict[str, Any]]:
    listed = await world.call("GET", f"{BASE}/licence-types", org, org.admin)
    assert listed.status_code == 200, listed.text
    return {t["code"]: t for t in listed.json() if t["system"]}


async def _licence(world: World, org: Org, user: uuid.UUID | None = None, **body: Any) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(
        "POST", f"{BASE}/licences", org, user or org.admin, json=body, headers=_new()
    )


async def test_eleven_built_in_types_and_an_own_type_in_use_is_kept(world: World) -> None:
    """REQ-SAM-009: Appendix A's types on first use; AC3, a type in use (or built in) stays."""
    a = world.a
    built_in = await _types(world, a)
    assert len(built_in) == 11
    assert (built_in["named_user"]["tracked_by"], built_in["named_user"]["allowance"]) == (
        "user",
        "per_user",
    )
    assert problem(
        await world.call(
            "DELETE",
            f"{BASE}/licence-types/{built_in['volume']['id']}",
            a,
            a.admin,
            headers=_match(built_in["volume"]["version"]),
        )
    ) == (409, "software_licence_type_built_in")
    own = await world.call(
        "POST", f"{BASE}/licence-types", a, a.admin,
        json={"name": f"Enterprise {uuid.uuid4().hex[:6]}", "tracked_by": "computer",
              "allowance": "volume", "options": ["Volume agreement", "Volume agreement"]},
        headers=_new(),
    )  # fmt: skip
    assert own.status_code == 201, own.text
    assert own.json()["options"] == ["Volume agreement"]
    title = await _title(world, a)
    made = await _licence(
        world, a, title_id=title["id"], licence_type_id=own.json()["id"], quantity=10
    )
    assert made.status_code == 201, made.text
    refused = await world.call(
        "DELETE", f"{BASE}/licence-types/{own.json()['id']}", a, a.admin,
        headers=_match(own.json()["version"]),
    )  # fmt: skip
    assert problem(refused) == (409, "software_licence_type_in_use")
    assert refused.json()["params"]["count"] == 1


async def test_a_licence_is_numbered_its_keys_sealed_and_shown_only_as_a_count(
    world: World,
) -> None:
    """REQ-SAM-010 and SAM-011 AC1: LIC-n; the keys never in clear in the row, the API or events."""
    with_key_ring(world)  # the installation's field keys (ADR-050), as the drafts tests
    a = world.a
    title = await _title(world, a)
    volume = (await _types(world, a))["volume"]
    made = await _licence(
        world, a, title_id=title["id"], licence_type_id=volume["id"], quantity=50,
        keys=[KEY, " ", KEY, "QRST-UVWX"],
    )  # fmt: skip
    assert made.status_code == 201, made.text
    body = made.json()
    assert body["display_id"].startswith("LIC-")
    assert body["key_count"] == 2
    assert "keys" not in body
    assert "keys_sealed" not in body
    (row,) = await world.sql(
        "SELECT keys_sealed FROM software_licences WHERE id = $1", uuid.UUID(body["id"])
    )
    assert row["keys_sealed"].startswith("sx2:")
    assert KEY not in row["keys_sealed"]
    events = await world.sql(
        "SELECT envelope::text AS e FROM outbox_events WHERE aggregate_id = $1", body["id"]
    )
    assert events
    assert all(KEY not in e["e"] for e in events)
    history = await world.sql(
        "SELECT coalesce(old_value::text, '') || coalesce(new_value::text, '') AS v"
        " FROM field_changes WHERE tenant_id = $1 AND record_id = $2",
        a.tenant,
        uuid.UUID(body["id"]),
    )
    assert history
    assert all(KEY not in h["v"] for h in history)
    listed = await world.call("GET", f"{BASE}/licences?title_id={title['id']}", a, a.admin)
    assert [item["key_count"] for item in listed.json()["items"]] == [2]


async def test_revealing_keys_needs_the_right_and_is_audited(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """REQ-SAM-011 AC2: the reveal right, an audit entry each time, never kept by a cache."""
    with_key_ring(world)  # the installation's field keys (ADR-050), as the drafts tests
    a = world.a
    title = await _title(world, a)
    single = (await _types(world, a))["single"]
    made = (
        await _licence(world, a, title_id=title["id"], licence_type_id=single["id"], keys=[KEY])
    ).json()
    caplog.set_level(logging.DEBUG)  # every library's records, not only warnings
    with structlog.testing.capture_logs() as logs:
        shown = await world.call("POST", f"{BASE}/licences/{made['id']}/keys/reveal", a, a.admin)
    assert shown.status_code == 200, shown.text
    assert shown.json() == {"keys": [KEY]}
    # D-239 (Haider): neither the key nor any part of it reaches the application's logs.
    written = repr(logs) + caplog.text
    assert not [part for part in _parts(KEY) if part in written]
    assert shown.headers["cache-control"] == "no-store"
    refused = await world.call("POST", f"{BASE}/licences/{made['id']}/keys/reveal", a, a.tech_a)
    assert refused.status_code == 403, refused.text
    # REQ-SEC-027 (lane B's #993 review): a sign-in not confirmed lately is asked to confirm.
    fresh = getattr(world.app.state, SESSION_RESOLVER_STATE)

    async def stale(request: Request) -> TenantContext | None:
        context: TenantContext | None = await fresh(request)
        record_freshness(request, SignInFreshness(interactive=True, recent=False))
        return context

    setattr(world.app.state, SESSION_RESOLVER_STATE, stale)
    try:
        asked = await world.call("POST", f"{BASE}/licences/{made['id']}/keys/reveal", a, a.admin)
    finally:
        setattr(world.app.state, SESSION_RESOLVER_STATE, fresh)
    assert problem(asked) == (403, "reauth_required")
    assert "keys" not in asked.json()
    audited = await world.sql(
        "SELECT outcome, details::text AS details FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'software.licence_keys_revealed' AND object_id = $2",
        a.tenant,
        made["id"],
    )
    # Each one recorded: the reveal (done), the technician without the right (refused) and the
    # stale session (failed: the audit layer's outcome for a confirmation not given).
    assert sorted(r["outcome"] for r in audited) == ["done", "failed", "refused"]
    # D-239: the reveal names WHICH keys were shown, by position of how many; never a key.
    done = next(r for r in audited if r["outcome"] == "done")
    details = json.loads(done["details"])
    assert (details["key_positions"], details["key_count"]) == ([1], 1)
    assert not [p for r in audited for p in _parts(KEY) if p in r["details"]]


async def test_an_upgrade_names_its_licence_and_keeps_it(world: World) -> None:
    """REQ-SAM-010 AC1: an upgrade must name the licence it upgrades, which can't then go."""
    a = world.a
    title = await _title(world, a)
    volume = (await _types(world, a))["volume"]
    base = (
        await _licence(world, a, title_id=title["id"], licence_type_id=volume["id"], quantity=5)
    ).json()
    orphan = await _licence(
        world, a, title_id=title["id"], licence_type_id=volume["id"], kind="upgrade"
    )
    assert problem(orphan)[0] == 422
    upgrade = await _licence(
        world, a, title_id=title["id"], licence_type_id=volume["id"], kind="upgrade",
        upgrades_id=base["id"],
    )  # fmt: skip
    assert upgrade.status_code == 201, upgrade.text
    kept = await world.call(
        "DELETE", f"{BASE}/licences/{base['id']}", a, a.admin, headers=_match(base["version"])
    )
    assert problem(kept) == (409, "software_licence_upgraded")


async def test_a_purchase_order_line_links_its_order_if_it_is_this_titles_software(
    world: World,
) -> None:
    """REQ-SAM-010 AC3 through lane B's port: a software line for this title, its order kept."""
    a = world.a
    title = await _title(world, a)
    other = await _title(world, a)
    volume = (await _types(world, a))["volume"]
    vendor = await _vendor(world, a)
    order = await world.call(
        "POST", ORDERS, a, a.admin,
        json={"title": "Office licences", "vendor_id": vendor, "lines": [
            {"kind": "software", "item_text": "Office seats", "quantity": 50,
             "product_id": title["id"]},
            {"kind": "asset", "item_text": "Laptops", "quantity": 2},
        ]},
        headers=_new(),
    )  # fmt: skip
    assert order.status_code == 201, order.text
    software_line, asset_line = (line["id"] for line in order.json()["lines"])
    linked = await _licence(
        world, a, title_id=title["id"], licence_type_id=volume["id"], quantity=50,
        purchase_order_line_id=software_line, vendor_id=vendor,
    )  # fmt: skip
    assert linked.status_code == 201, linked.text
    assert linked.json()["purchase_order_id"] == order.json()["id"]
    by_order = await world.call(
        "GET", f"{BASE}/licences?purchase_order_id={order.json()['id']}", a, a.admin
    )
    [row] = by_order.json()["items"]
    assert row["id"] == linked.json()["id"]
    # The list names what it links (one read per kind): the title, the vendor and the order.
    assert (row["title_name"], row["purchase_order_display_id"]) == (
        title["name"],
        order.json()["display_id"],
    )
    assert row["vendor_name"] is not None
    assert (row["vendor_restricted"], row["purchase_order_restricted"]) == (False, False)
    # The coordinator's ask: a reader of licences who may see neither vendors nor orders gets
    # "restricted" for both, never the name or the number.
    (reader,) = await seed_users(
        world.db, a.tenant, [{"user_type": "technician", "display_name": "Licence reader",
                              "email": f"licence.reader.{uuid.uuid4().hex[:8]}@example.test"}],
    )  # fmt: skip
    await _grant(world, reader, ["software.view"])
    narrow = await world.call(
        "GET", f"{BASE}/licences?purchase_order_id={order.json()['id']}", a, reader
    )
    assert narrow.status_code == 200, narrow.text
    [seen] = narrow.json()["items"]
    assert (seen["vendor_name"], seen["vendor_restricted"]) == (None, True)
    assert (seen["purchase_order_display_id"], seen["purchase_order_restricted"]) == (None, True)
    assert seen["title_name"] == title["name"]  # the title is the reader's own to see
    not_software = await _licence(
        world, a, title_id=title["id"], licence_type_id=volume["id"], quantity=1,
        purchase_order_line_id=asset_line,
    )  # fmt: skip
    assert [(e["field"], e["code"]) for e in not_software.json()["errors"]] == [
        ("body.purchase_order_line_id", "software_licence_line_not_software")
    ], not_software.text
    other_title = await _licence(
        world, a, title_id=other["id"], licence_type_id=volume["id"], quantity=1,
        purchase_order_line_id=software_line,
    )  # fmt: skip
    assert [(e["field"], e["code"]) for e in other_title.json()["errors"]] == [
        ("body.purchase_order_line_id", "software_licence_line_other_title")
    ], other_title.text
    # Lane B's #993 review: changing the title re-checks the line it keeps.
    drift = await world.call(
        "PATCH", f"{BASE}/licences/{linked.json()['id']}", a, a.admin,
        json={"title_id": other["id"]}, headers=_match(linked.json()["version"]),
    )  # fmt: skip
    assert [(e["field"], e["code"]) for e in drift.json()["errors"]] == [
        ("body.purchase_order_line_id", "software_licence_line_other_title")
    ], drift.text
    untitled_order = await world.call(
        "POST", ORDERS, a, a.admin,
        json={"title": "Untitled software", "vendor_id": vendor, "lines": [
            {"kind": "software", "item_text": "Some software", "quantity": 1},
        ]},
        headers=_new(),
    )  # fmt: skip
    assert untitled_order.status_code == 201, untitled_order.text
    untitled = await _licence(
        world, a, title_id=title["id"], licence_type_id=volume["id"], quantity=1,
        purchase_order_line_id=untitled_order.json()["lines"][0]["id"],
    )  # fmt: skip
    assert [(e["field"], e["code"]) for e in untitled.json()["errors"]] == [
        ("body.purchase_order_line_id", "software_licence_line_no_title")
    ], untitled.text
    contract = (
        await _add_contract(world, a, vendor=vendor, type_id=await _contract_type(world, a))
    ).json()
    with_contract = await world.call(
        "PATCH", f"{BASE}/licences/{linked.json()['id']}", a, a.admin,
        json={"contract_id": contract["id"]}, headers=_match(linked.json()["version"]),
    )  # fmt: skip
    assert with_contract.status_code == 200, with_contract.text
    unknown = await world.call(
        "PATCH", f"{BASE}/licences/{linked.json()['id']}", a, a.admin,
        json={"contract_id": str(uuid.uuid4())},
        headers=_match(with_contract.json()["version"]),
    )  # fmt: skip
    assert problem(unknown)[0] == 422


async def test_the_cost_is_absent_without_the_financials_right_and_refused_on_write(
    world: World,
) -> None:
    """D-164 for a licence's purchase cost."""
    a = world.a
    title = await _title(world, a)
    single = (await _types(world, a))["single"]
    made = await _licence(
        world, a, title_id=title["id"], licence_type_id=single["id"], purchase_cost="120.00"
    )
    assert made.status_code == 201, made.text
    assert made.json()["purchase_cost"] == "120.00"
    await _grant(world, a.tech_a, ["software.manage"])
    seen = await world.call("GET", f"{BASE}/licences/{made.json()['id']}", a, a.tech_a)
    assert seen.status_code == 200, seen.text
    assert "purchase_cost" not in seen.json()
    refused = await world.call(
        "PATCH", f"{BASE}/licences/{made.json()['id']}", a, a.tech_a,
        json={"purchase_cost": "1.00"}, headers=_match(made.json()["version"]),
    )  # fmt: skip
    assert refused.status_code == 403, refused.text


async def test_two_writes_at_the_same_version_give_one_success_and_one_conflict(
    world: World,
) -> None:
    """Rule 5g under concurrency (lane B's #985 review), as for titles."""
    a = world.a
    title = await _title(world, a)
    single = (await _types(world, a))["single"]
    row = (await _licence(world, a, title_id=title["id"], licence_type_id=single["id"])).json()
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        tx = conn.transaction()
        await tx.start()
        await conn.execute(
            "SELECT 1 FROM software_licences WHERE id = $1 FOR UPDATE", uuid.UUID(row["id"])
        )
        sent = [
            asyncio.create_task(
                world.call(
                    "PATCH",
                    f"{BASE}/licences/{row['id']}",
                    a,
                    a.admin,
                    json={"name": name},
                    headers=_match(row["version"]),
                )
            )
            for name in ("First", "Second")
        ]
        await asyncio.sleep(1.0)  # both requests are now waiting on the row
        await tx.rollback()
        answers = await asyncio.gather(*sent)
    finally:
        await conn.close()
    assert sorted(r.status_code for r in answers) == [200, 409]


async def test_tenant_b_never_reads_or_writes_tenant_as_licences(world: World) -> None:
    """Rule 5a across both tables: reads, updates and inserts from B's session."""
    a, b = world.a, world.b
    title = await _title(world, a)
    single = (await _types(world, a))["single"]
    made = (await _licence(world, a, title_id=title["id"], licence_type_id=single["id"])).json()
    seen = await world.call("GET", f"{BASE}/licences/{made['id']}", b, b.admin)
    assert seen.status_code == 404, seen.text
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        assert (
            await session.execute(
                select(SoftwareLicence).where(SoftwareLicence.id == uuid.UUID(made["id"]))
            )
        ).all() == []
        changed = await session.execute(
            update(SoftwareLicence)
            .where(SoftwareLicence.id == uuid.UUID(made["id"]))
            .values(name="Mine")
        )
        assert changed.rowcount == 0
        for query in (
            "SELECT count(*) FROM software_licence_types WHERE tenant_id = :t",
            "SELECT count(*) FROM software_licences WHERE tenant_id = :t",
        ):
            assert await session.scalar(text(query), {"t": a.tenant}) == 0
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        with pytest.raises(DBAPIError):  # WITH CHECK: a row for tenant A from B's session
            await session.execute(
                text(
                    "INSERT INTO software_licence_types (id, tenant_id, name, tracked_by,"
                    " allowance) VALUES (:id, :t, 'Stolen', 'computer', 'single')"
                ),
                {"id": uuid.uuid4(), "t": a.tenant},
            )


async def test_a_licence_names_a_live_cost_centre_which_then_stays(world: World) -> None:
    """D-231 (the bid's reports by cost centre): a licence names a live cost centre through
    organisation's port; an unknown or retired one is refused; one a licence names isn't removed."""
    a = world.a
    title = await _title(world, a)
    single = (await _types(world, a))["single"]
    centre = (
        await world.call(
            "POST",
            "/organization/cost-centres",
            a,
            a.admin,
            json={"code": f"CC-{uuid.uuid4().hex[:6].upper()}", "names": {"en": "Licences"}},
            headers=_new(),
        )
    ).json()
    made = await _licence(
        world, a, title_id=title["id"], licence_type_id=single["id"], cost_centre_id=centre["id"]
    )
    assert made.status_code == 201, made.text
    assert made.json()["cost_centre_id"] == centre["id"]
    unknown = await _licence(
        world, a, title_id=title["id"], licence_type_id=single["id"],
        cost_centre_id=str(uuid.uuid4()),
    )  # fmt: skip
    assert [(e["field"], e["code"]) for e in unknown.json()["errors"]] == [
        ("body.cost_centre_id", "unknown_value")
    ], unknown.text
    retired = await world.call(
        "PATCH", f"/organization/cost-centres/{centre['id']}", a, a.admin,
        json={"is_active": False}, headers=_match(centre["version"]),
    )  # fmt: skip
    assert retired.status_code == 200, retired.text
    refused = await _licence(
        world, a, title_id=title["id"], licence_type_id=single["id"], cost_centre_id=centre["id"]
    )
    assert [(e["field"], e["code"]) for e in refused.json()["errors"]] == [
        ("body.cost_centre_id", "cost_centre_inactive")
    ], refused.text
    kept = await world.call(
        "PATCH", f"{BASE}/licences/{made.json()['id']}", a, a.admin,
        json={"name": "Still here"}, headers=_match(made.json()["version"]),
    )  # fmt: skip
    assert kept.status_code == 200, kept.text  # its own, now retired, cost centre may stay
    gone = await world.call(
        "DELETE", f"/organization/cost-centres/{centre['id']}", a, a.admin,
        headers=_match(retired.json()["version"]),
    )  # fmt: skip
    assert problem(gone) == (409, "cost_centre_in_use")
