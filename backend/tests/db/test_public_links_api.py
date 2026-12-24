"""E-mailed approval links without sign-in (D-132, D-244; lane B's conditions and review points).

Real PostgreSQL with RLS. Anonymous calls on the tenant's own address: the token stands for its
recipient. Opening never acts; one use; 72 hours; a rejection needs a reason; another tenant's
address finds nothing; a link the step no longer needs is spent; refused uses are capped; no
token in any log line.

D-244 (Haider 12-24): sign-in is the default for every approval link, and link-only is allowed
only for a low-risk catalogue item under a tenant setting, whose definition is still to come.
So these tests of the no-sign-in path stand that exception in (`link_only_stand_in`), except the
one that proves the real rule: every link asks for sign-in today.
"""

import uuid
from datetime import timedelta
from typing import Any

import pytest
import structlog.testing
from sqlalchemy import select

from app.core.tenancy import TenantContext
from app.modules.work_items.infra.models import WorkItemApproval
from app.modules.work_items.service import approvals as approval_engine
from app.modules.work_items.service.approvals import issue_links
from app.shared.action_links.domain import MAX_FAILED_USES
from tests.app_state import set_state
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_approvals_api import approvals, decide, fresh, manager_of, waiting
from tests.db.test_branding_api import slug_of
from tests.db.test_incidents_api import CONSOLE, Org, World, problem

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixture, re-used

PUBLIC = "/api/v1/public/action-links"
BASE = "links.test"


REAL_RULE = {"test_every_approval_link_asks_for_sign_in_today"}


@pytest.fixture(autouse=True)
def link_only_stand_in(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """D-244's one link-only exception, stood in until its definition lands (see the docstring)."""
    if request.node.name in REAL_RULE:
        return

    async def link_only(self: object, session: object, object_id: uuid.UUID) -> bool:
        del self, session, object_id
        return False

    monkeypatch.setattr(approval_engine.ApprovalLinkHandler, "sign_in_required", link_only)


@pytest.fixture
def addressed(world: World, monkeypatch: pytest.MonkeyPatch) -> World:
    """The world, with tenants reachable at <slug>.links.test."""
    settings = world.app.state.settings.model_copy(update={"tenant_base_domain": BASE})
    set_state(monkeypatch, world.app.state, "settings", settings)
    return world


async def host(world: World, org: Org) -> dict[str, str]:
    return {"Host": f"{await slug_of(world, org)}.{BASE}"}


async def token_for(world: World, org: Org, record: dict[str, Any]) -> str:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        rows = list(
            await session.scalars(
                select(WorkItemApproval).where(
                    WorkItemApproval.work_item_id == uuid.UUID(record["id"])
                )
            )
        )
        tokens = await issue_links(session, rows)
    return next(iter(tokens.values()))


async def anonymous(world: World, org: Org, path: str, **body: Any) -> Any:  # noqa: ANN401 - JSON
    return await world.client.post(f"{PUBLIC}/{path}", json=body, headers=await host(world, org))


async def two_approvers_waiting(world: World, org: Org) -> dict[str, Any]:
    from tests.db.test_approval_notifications import two_approvers  # noqa: PLC0415 - shared setup

    return await two_approvers(world, org)


async def test_opening_never_acts_and_one_use_decides(addressed: World) -> None:
    world = addressed
    a = world.a
    await manager_of(world, a.requester, a.tech_a)
    record = await waiting(world, a)
    token = await token_for(world, a, record)
    for _ in range(2):  # a scanner and the person: neither peek decides anything
        seen = await anonymous(world, a, "peek", token=token)
        assert seen.status_code == 200, seen.text
        assert seen.headers["Referrer-Policy"] == "no-referrer"
    assert (await fresh(world, a, record))["approval_status"] == "pending"
    for method in ("GET", "HEAD"):
        assert (
            await world.client.request(method, f"{PUBLIC}/use", headers=await host(world, a))
        ).status_code == 405
    used = await anonymous(world, a, "use", token=token, body={"decision": "approve"})
    assert used.status_code == 200, used.text
    assert (await fresh(world, a, record))["approval_status"] == "approved"
    [entry] = await approvals(world, a, a.admin, record)
    assert (entry["decided_by"], entry["channel"]) == (str(a.tech_a), "email_link")
    audit = await world.sql(
        "SELECT actor_id, outcome FROM audit_entries WHERE tenant_id = $1 AND action = $2",
        a.tenant,
        "action_link.used",
    )
    assert [(r["actor_id"], r["outcome"]) for r in audit] == [(a.tech_a, "done")]
    again = await anonymous(world, a, "use", token=token, body={"decision": "reject"})
    assert problem(again) == (404, "action_link_not_found")  # used: as unknown (lane B)
    wrong = await anonymous(world, a, "use", token="B" * 43, body={"decision": "approve"})
    assert problem(wrong) == (404, "action_link_not_found")
    # A refused link's answer is as public as a success: never cached, no referrer (#501).
    for refused in (again, wrong):
        assert refused.headers["cache-control"] == "no-store"
        assert refused.headers["referrer-policy"] == "no-referrer"


async def test_a_rejection_needs_a_reason_and_a_link_lasts_72_hours(addressed: World) -> None:
    world = addressed
    a = world.a
    await manager_of(world, a.requester, a.tech_a)
    record = await waiting(world, a)
    token = await token_for(world, a, record)
    [row] = await world.sql(
        "SELECT expires_at - created_at AS ttl FROM action_links WHERE tenant_id = $1", a.tenant
    )
    assert abs(row["ttl"] - timedelta(hours=72)) < timedelta(seconds=1)  # app and DB clocks
    bare = await anonymous(world, a, "use", token=token, body={"decision": "reject"})
    assert bare.status_code == 422, bare.text
    assert bare.json()["errors"][0]["code"] == "reason_required"
    assert (await fresh(world, a, record))["approval_status"] == "pending"  # not consumed
    await world.sql(
        "UPDATE action_links SET expires_at = now() - interval '1 second' WHERE tenant_id = $1",
        a.tenant,
    )
    late = await anonymous(
        world, a, "use", token=token, body={"decision": "reject", "comment": "No"}
    )
    assert problem(late) == (409, "action_link_expired")


async def test_every_approval_link_asks_for_sign_in_today(addressed: World) -> None:
    """D-244: sign-in by default, whatever D-132's old setting says; signed in, the link works."""
    world = addressed
    a = world.a
    await manager_of(world, a.requester, a.tech_a)
    record = await waiting(world, a)
    token = await token_for(world, a, record)
    for old in (False, True):  # D-132's setting is no longer read: on or off, sign-in
        settings = await world.call("GET", "/service-requests/settings", a, a.admin)
        changed = await world.call(
            "PATCH",
            "/service-requests/settings",
            a,
            a.admin,
            json={"approvals_require_sign_in": old},
            headers={"If-Match": settings.headers["ETag"], **CONSOLE},
        )
        assert changed.status_code == 200, changed.text
        for path in ("peek", "use"):
            refused = await anonymous(world, a, path, token=token, body={"decision": "approve"})
            assert problem(refused) == (403, "action_link_sign_in_required"), (old, path)
    assert (await fresh(world, a, record))["approval_status"] == "pending"  # nothing decided
    signed = await world.call(
        "POST",
        "/action-links/use",
        a,
        a.tech_a,
        json={"token": token, "body": {"decision": "approve"}},
        headers=CONSOLE,
    )
    assert signed.status_code == 200, signed.text


async def test_another_tenants_address_finds_nothing(addressed: World) -> None:
    world = addressed
    a, b = world.a, world.b
    await manager_of(world, a.requester, a.tech_a)
    record = await waiting(world, a)
    token = await token_for(world, a, record)
    foreign = await anonymous(world, b, "peek", token=token)
    assert problem(foreign) == (404, "action_link_not_found")
    nowhere = await world.client.post(
        f"{PUBLIC}/peek", json={"token": token}, headers={"Host": f"nobody.{BASE}"}
    )
    assert problem(nowhere) == (404, "action_link_not_found")


async def test_a_step_decided_by_a_colleague_spends_the_link(addressed: World) -> None:
    world = addressed
    a = world.a
    record = await two_approvers_waiting(world, a)
    tokens: dict[uuid.UUID, str] = {}
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        rows = list(
            await session.scalars(
                select(WorkItemApproval).where(
                    WorkItemApproval.work_item_id == uuid.UUID(record["id"])
                )
            )
        )
        made = await issue_links(session, rows)
        tokens = {r.approver_id: made[r.id] for r in rows if r.approver_id}
    entries = await approvals(world, a, a.tech_b, record)
    mine = next(e for e in entries if e["approver_id"] == str(a.tech_b))
    assert (await decide(world, a, a.tech_b, record, mine, "approve")).status_code == 200
    spent = await anonymous(world, a, "use", token=tokens[a.tech_a], body={"decision": "approve"})
    assert problem(spent) == (409, "action_link_revoked")  # "no longer needed", never a 500


async def test_refused_uses_are_capped_and_never_log_the_token(addressed: World) -> None:
    world = addressed
    a = world.a
    await manager_of(world, a.requester, a.tech_a)
    record = await waiting(world, a)
    token = await token_for(world, a, record)
    await world.sql(
        "UPDATE work_item_type_settings SET approvals_require_sign_in = true"
        " WHERE tenant_id = $1 AND type = 'service_request'",
        a.tenant,
    )
    with structlog.testing.capture_logs() as logs:
        for _ in range(MAX_FAILED_USES):
            refused = await anonymous(world, a, "use", token=token, body={"decision": "approve"})
            assert problem(refused)[0] == 403
    await world.sql(
        "UPDATE work_item_type_settings SET approvals_require_sign_in = false"
        " WHERE tenant_id = $1 AND type = 'service_request'",
        a.tenant,
    )
    capped = await anonymous(world, a, "use", token=token, body={"decision": "approve"})
    assert problem(capped) == (409, "action_link_revoked")
    refusals = await world.sql(
        "SELECT actor_id, outcome, reason_code, details FROM audit_entries"
        " WHERE tenant_id = $1 AND action = 'action_link.used' AND outcome = 'refused'",
        a.tenant,
    )
    assert len(refusals) == MAX_FAILED_USES + 1
    assert not any(token in str(r["details"]) for r in refusals)
    assert not any(token in str(entry) for entry in logs)


# --- the tenant in the link (?t=), for addresses that name none (nightly 11-07, on-prem) -----


async def _peek(world: World, host: str, token: str, tenant: str | None) -> Any:  # noqa: ANN401 - a response
    return await world.client.post(
        f"{PUBLIC}/peek", json={"token": token, "tenant": tenant}, headers={"Host": host}
    )


async def test_without_tenant_subdomains_the_link_names_its_tenant(world: World) -> None:
    """k3d and on-prem: one shared address and no base domain; `?t=` says where to look."""
    a, b = world.a, world.b
    assert world.app.state.settings.tenant_base_domain is None
    await manager_of(world, a.requester, a.tech_a)
    record = await waiting(world, a)
    token = await token_for(world, a, record)
    shared = "supportx.localhost:8080"
    seen = await _peek(world, shared, token, await slug_of(world, a))
    assert seen.status_code == 200, seen.text
    wrong_token = await _peek(world, shared, "B" * 43, await slug_of(world, a))
    # Not found, the same answer whatever is wrong: no tenant, an unknown or badly formed slug,
    # another tenant's slug, or a wrong token (lane B: nothing tells which slugs exist).
    for tenant in (None, "nobody-here", "Not A Slug!", await slug_of(world, b)):
        refused = await _peek(world, shared, token, tenant)
        assert problem(refused) == (404, "action_link_not_found"), tenant
        per_request = ("instance", "request_id")
        assert {k: v for k, v in refused.json().items() if k not in per_request} == {
            k: v for k, v in wrong_token.json().items() if k not in per_request
        }
    used = await world.client.post(
        f"{PUBLIC}/use",
        json={"token": token, "tenant": await slug_of(world, a), "body": {"decision": "approve"}},
        headers={"Host": shared},
    )
    assert used.status_code == 200, used.text
    assert (await fresh(world, a, record))["approval_status"] == "approved"
    # An unknown tenant's refused use writes no audit entry anywhere and counts on no link.
    nowhere = await world.client.post(
        f"{PUBLIC}/use",
        json={"token": token, "tenant": "nobody-here", "body": {"decision": "approve"}},
        headers={"Host": shared},
    )
    assert problem(nowhere) == (404, "action_link_not_found")


async def test_the_address_wins_and_another_slug_is_refused(addressed: World) -> None:
    world = addressed
    a, b = world.a, world.b
    await manager_of(world, a.requester, a.tech_a)
    record = await waiting(world, a)
    token = await token_for(world, a, record)
    own = f"{await slug_of(world, a)}.{BASE}"
    assert (await _peek(world, own, token, await slug_of(world, a))).status_code == 200
    assert (await _peek(world, own, token, None)).status_code == 200  # links from before ?t=
    mismatch = await _peek(world, own, token, await slug_of(world, b))
    assert problem(mismatch) == (404, "action_link_not_found")
    # Nor does B's address with A's slug find A's token.
    other = f"{await slug_of(world, b)}.{BASE}"
    assert problem(await _peek(world, other, token, await slug_of(world, a))) == (
        404,
        "action_link_not_found",
    )


async def test_a_verified_domain_wins_over_a_different_slug(world: World) -> None:
    a, b = world.a, world.b
    host = f"help-{uuid.uuid4().hex[:8]}.example.test"
    await world.sql(
        "INSERT INTO tenant_domains (id, tenant_id, host, status, verify_token, verified_at)"
        " VALUES ($1, $2, $3, 'verified', 'x', now())",
        uuid.uuid4(),
        a.tenant,
        host,
    )
    await manager_of(world, a.requester, a.tech_a)
    record = await waiting(world, a)
    token = await token_for(world, a, record)
    assert (await _peek(world, host, token, await slug_of(world, a))).status_code == 200
    refused = await _peek(world, host, token, await slug_of(world, b))
    assert problem(refused) == (404, "action_link_not_found")


class CountingValkey:
    """The limiter's one script: both counters up by one, their counts back (no expiry needed)."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}

    async def eval(self, script: str, keys: int, *args: Any) -> list[int]:  # noqa: ANN401 - keys and a TTL
        del script
        found = []
        for key in args[:keys]:
            self.counts[key] = self.counts.get(key, 0) + 1
            found.append(self.counts[key])
        return found


async def test_one_client_spending_its_budget_never_blocks_another_tenants_links(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lane B's major: no shared bucket across tenants (a cross-tenant denial of service)."""
    from app.shared.api.ratelimit import (  # noqa: PLC0415 - this test only
        RATE_LIMITER_STATE,
        RateLimiter,
        SettingsPolicyProvider,
    )

    a, b = world.a, world.b
    settings = world.app.state.settings.model_copy(
        update={"rate_limits": {"action_links_public": {"user": 3, "tenant": 5}}}
    )
    # A fixed clock: the limiter counts per 60 s window, and a run crossing a minute boundary
    # would start a fresh budget mid-test (404 where 429 was due; #669's queue run 47663908198).
    limiter = RateLimiter(
        CountingValkey(),
        prefix="t:",
        provider=SettingsPolicyProvider(settings),
        clock=lambda: 1_800_000_040.0,
    )
    set_state(monkeypatch, world.app.state, RATE_LIMITER_STATE, limiter)
    await manager_of(world, b.requester, b.tech_b)
    record = await waiting(world, b)
    token = await token_for(world, b, record)
    shared, slug_a, slug_b = (
        "supportx.localhost:8080",
        await slug_of(world, a),
        await slug_of(world, b),
    )

    async def peek(address: str, tenant: str, link: str) -> int:
        return int((await peeked(address, tenant, link)).status_code)

    async def peeked(address: str, tenant: str, link: str) -> Any:  # noqa: ANN401 - a response
        transport = world.client._transport  # noqa: SLF001 - the ASGI transport's client address
        monkeypatch.setattr(transport, "client", (address, 1234))
        return await _peek(world, shared, link, tenant)

    # The headers are the client address's alone: an unknown slug and a real one answer alike,
    # and a link that works shows the address's own count, never its tenant's.
    unknown = await peeked("10.0.0.9", "nobody-here", "B" * 43)
    real = await peeked("10.0.0.8", slug_a, "B" * 43)
    limit = "RateLimit-Remaining"
    assert unknown.headers.get(limit) == real.headers.get(limit)
    await peeked("10.0.0.7", "nobody-here", "B" * 43)  # the same client, an unknown slug first
    assert (await peeked("10.0.0.7", slug_b, token)).headers[limit] == "1"  # both counted

    # One client sweeps tenant A, then unknown slugs, until refused.
    spent = [await peek("10.0.0.1", slug_a, "B" * 43) for _ in range(4)]
    assert spent[-1] == 429
    refused = await peeked("10.0.0.1", "nobody-here", "B" * 43)
    assert refused.status_code == 429  # its own budget, any slug
    # The rate limit's answer is private too: private_answers wraps it (lane A, #501).
    assert refused.headers["cache-control"] == "no-store"
    assert refused.headers["referrer-policy"] == "no-referrer"
    # Other clients on other tenants are untouched, and so is a fresh client on tenant A.
    assert await peek("10.0.0.2", slug_b, token) == 200
    assert await peek("10.0.0.3", slug_a, "B" * 43) == 404
