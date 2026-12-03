"""Advance review and expiry reminders, and the owner's digest (REQ-KB-036; WP-060 S4).

The sweep's tenant step (`service.reminders.remind_soon`) against a real database: reminder rows
and outbox events in one transaction, each date reminded once, live articles only, the article's
`version` untouched, and more than five a day for one owner as ONE digest. Plus RLS on
`kb_reminders` (rule 5a). Every test gets two fresh tenants (shared_world).
"""

import json
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.tenancy import TenantContext
from app.modules.knowledge.service.notifications import (
    DIGEST_LINK,
    DIGEST_SOURCE,
    review_due_sweep,
)
from app.modules.knowledge.service.reminders import Sent, digest_key, remind_soon
from app.shared.events import EventEnvelope
from app.shared.notifications.ports import RecordAccess
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import Org, World, problem
from tests.db.test_knowledge_api import _article, _topic

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used

DIGEST = "knowledge.reminder.digest"
WORKFLOW = "knowledge.article.workflow"


def _today() -> date:
    return datetime.now(UTC).date()


async def _articles(world: World, org: Org, count: int, title: str = "VPN") -> list[uuid.UUID]:
    """`count` articles tech_a writes (and so owns), with no review or expiry date yet."""
    topic = await _topic(world, org, f"{title} {uuid.uuid4().hex[:6]}")
    ids = []
    for n in range(count):
        made = await _article(world, org, org.tech_a, topic, title=f"{title} {n}")
        ids.append(uuid.UUID(made["id"]))
    await world.sql(
        "UPDATE kb_articles SET review_on = NULL, expires_on = NULL WHERE id = ANY($1)", ids
    )
    return ids


async def _dates(
    world: World, ids: list[uuid.UUID], *, review: int | None = None, expiry: int | None = None
) -> None:
    """Set the articles' review and expiry dates, `n` days from today."""
    today = _today()
    await world.sql(
        "UPDATE kb_articles SET review_on = $2, expires_on = $3 WHERE id = ANY($1)",
        ids,
        today + timedelta(days=review) if review is not None else None,
        today + timedelta(days=expiry) if expiry is not None else None,
    )


async def _run(world: World, org: Org) -> Sent:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        return await remind_soon(session, _today())


async def _events(world: World, org: Org, event_type: str) -> list[dict[str, Any]]:
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1 AND event_type = $2 ORDER BY id",
        org.tenant,
        event_type,
    )
    return [dict(json.loads(r["envelope"])) for r in rows]


async def _steps(world: World, org: Org, ids: list[uuid.UUID]) -> list[tuple[str, str]]:
    """(article, step) of the reminder workflow events about `ids`."""
    wanted = {str(i) for i in ids}
    return sorted(
        (e["payload"]["article_id"], e["payload"]["step"])
        for e in await _events(world, org, WORKFLOW)
        if e["payload"]["article_id"] in wanted
        and e["payload"]["step"] in ("review_soon", "expiry_soon")
    )


async def _reminders(world: World, org: Org) -> list[tuple[uuid.UUID, str, date]]:
    rows = await world.sql(
        "SELECT article_id, kind, for_date FROM kb_reminders WHERE tenant_id = $1"
        " ORDER BY article_id, kind",
        org.tenant,
    )
    return [(r["article_id"], r["kind"], r["for_date"]) for r in rows]


async def test_req_kb_036_ac1_owner_hears_14_days_ahead_once(world: World) -> None:
    a = world.a
    review, expiry, later = await _articles(world, a, 3)
    await _dates(world, [review], review=14)  # AC1: 14 days before the review date
    await _dates(world, [expiry], review=3, expiry=10)  # both dates inside the window
    await _dates(world, [later], review=15, expiry=40)  # not yet
    versions = await world.sql(
        "SELECT id, version FROM kb_articles WHERE id = ANY($1) ORDER BY id",
        [review, expiry, later],
    )

    sent = await _run(world, a)

    assert (sent.recorded, sent.singles, sent.digests) == (3, 3, 0)
    assert await _steps(world, a, [review, expiry, later]) == sorted(
        [(str(review), "review_soon"), (str(expiry), "review_soon"), (str(expiry), "expiry_soon")]
    )
    owner = await world.sql("SELECT owner_id FROM kb_articles WHERE id = $1", review)
    single = next(
        e for e in await _events(world, a, WORKFLOW) if e["payload"]["article_id"] == str(review)
    )
    assert single["payload"]["owner_id"] == str(owner[0]["owner_id"])
    # Bookkeeping never bumps the article's version.
    assert (
        await world.sql(
            "SELECT id, version FROM kb_articles WHERE id = ANY($1) ORDER BY id",
            [review, expiry, later],
        )
        == versions
    )
    # A re-run (the next hour) sends nothing new.
    assert await _run(world, a) == Sent(recorded=0, singles=0, digests=0, capped=False)
    assert len(await _steps(world, a, [review, expiry, later])) == 3


async def test_req_kb_036_ac2_twenty_articles_one_owner_one_digest(world: World) -> None:
    a = world.a
    ids = await _articles(world, a, 20)
    await _dates(world, ids[:15], review=7)
    await _dates(world, ids[15:], review=2, expiry=9)

    sent = await _run(world, a)

    assert (sent.recorded, sent.singles, sent.digests) == (25, 0, 1)
    assert await _steps(world, a, ids) == []  # no single messages
    digests = await _events(world, a, DIGEST)
    assert len(digests) == 1
    payload = digests[0]["payload"]
    owner = (await world.sql("SELECT owner_id FROM kb_articles WHERE id = $1", ids[0]))[0]
    assert payload["owner_id"] == str(owner["owner_id"])
    assert (payload["review_soon"], payload["expiry_soon"]) == (20, 5)
    assert payload["digest_id"] == str(digest_key(a.tenant, owner["owner_id"], _today()))
    assert set(payload) == {
        "digest_id",
        "owner_id",
        "day",
        "review_soon",
        "expiry_soon",
    }  # no titles
    assert len(await _reminders(world, a)) == 25

    # Another article the same day: recorded, but the day's digest is not sent twice.
    (extra,) = await _articles(world, a, 1, "Extra")
    await _dates(world, [extra], review=5)
    again = await _run(world, a)
    assert (again.recorded, again.singles, again.digests) == (1, 0, 0)
    assert len(await _events(world, a, DIGEST)) == 1

    # The digest's notification: counts only, for the owner, linking to the console list.
    envelope = EventEnvelope.model_validate(digests[0])
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        context = await DIGEST_SOURCE.context(session, "kb_reminder_digest.daily", envelope)
    assert context is not None
    assert context.link == DIGEST_LINK
    assert context.relatives == {"owner": frozenset({owner["owner_id"]})}
    assert context.variables["reminders.review_soon"] == 20


async def test_req_kb_036_withdrawn_and_trashed_articles_get_nothing(world: World) -> None:
    a = world.a
    live, withdrawn, trashed = await _articles(world, a, 3)
    await _dates(world, [live, withdrawn, trashed], review=6, expiry=12)
    await world.sql("UPDATE kb_articles SET withdrawn_at = now() WHERE id = $1", withdrawn)
    await world.sql("UPDATE kb_articles SET deleted_at = now() WHERE id = $1", trashed)

    await _run(world, a)

    assert {r[0] for r in await _reminders(world, a)} == {live}
    assert {s[0] for s in await _steps(world, a, [live, withdrawn, trashed])} == {str(live)}


async def test_req_kb_036_missed_dates_are_never_sent_late(world: World) -> None:
    a = world.a
    passed, today = await _articles(world, a, 2)
    await _dates(world, [passed], review=-2)  # missed while the sweep did not run
    await _dates(world, [today], expiry=0)  # the day itself is not "soon"
    sent = await _run(world, a)
    assert sent.recorded == 0
    assert await _reminders(world, a) == []


class _BoomError(Exception):
    """Raised after the step, inside its transaction."""


async def _run_then_fail(world: World, org: Org, *, singles: int) -> None:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        sent = await remind_soon(session, _today())
        assert sent.singles == singles
        raise _BoomError


async def test_req_kb_036_rows_and_events_share_the_transaction(world: World) -> None:
    a = world.a
    ids = await _articles(world, a, 2)
    await _dates(world, ids, review=4)

    with pytest.raises(_BoomError):
        await _run_then_fail(world, a, singles=2)
    # Rolled back together: no row and no event, so the next run sends them.
    assert await _reminders(world, a) == []
    assert await _steps(world, a, ids) == []
    assert (await _run(world, a)).singles == 2
    assert len(await _steps(world, a, ids)) == 2


async def test_the_hourly_sweep_sends_the_advance_reminders(world: World) -> None:
    a = world.a
    ids = await _articles(world, a, 1)
    await _dates(world, ids, review=9)
    await review_due_sweep(world.app.state.db, world.app.state.settings)
    assert await _steps(world, a, ids) == [(str(ids[0]), "review_soon")]


async def test_the_sweep_skips_a_read_only_tenant_and_reminds_another(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D-201, ADR-055: reminders pause while the licence is read-only (Skip); a writable tenant
    in the same run is still reminded."""
    from app.shared import tenants  # noqa: PLC0415 - patched for this test only

    a, b = world.a, world.b

    async def state(tenant: uuid.UUID, _session: object) -> tenants.WriteState:
        if tenant == a.tenant:
            return tenants.WriteState(writable=False, state="read_only", reason="suspended")
        return tenants.WriteState(writable=True, state="active")

    monkeypatch.setattr(tenants, "_write_state", [state])
    monkeypatch.setattr(tenants, "_last_seen", {})
    paused = await _articles(world, a, 1)
    reminded = await _articles(world, b, 1)
    await _dates(world, [*paused, *reminded], review=9)
    await review_due_sweep(world.app.state.db, world.app.state.settings)
    assert await _steps(world, a, paused) == []
    assert await _steps(world, b, reminded) == [(str(reminded[0]), "review_soon")]


async def test_kb_reminders_are_isolated_by_rls_and_append_only(world: World) -> None:
    a, b = world.a, world.b
    (article,) = await _articles(world, a, 1)
    await _dates(world, [article], review=8)
    await _run(world, a)
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        seen = await session.execute(
            text("SELECT count(*) FROM kb_reminders WHERE tenant_id = :a"), {"a": a.tenant}
        )
        assert seen.scalar_one() == 0
    with pytest.raises(DBAPIError, match="row-level security"):  # writing a row for tenant A
        async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
            await session.execute(
                text(
                    "INSERT INTO kb_reminders (id, tenant_id, article_id, kind, for_date, sent_on)"
                    " VALUES (:i, :t, :a, 'expiry_soon', current_date, current_date)"
                ),
                {"i": uuid.uuid4(), "t": a.tenant, "a": article},
            )
    for statement in ("UPDATE kb_reminders SET sent_on = current_date", "DELETE FROM kb_reminders"):
        with pytest.raises(DBAPIError, match="permission denied"):  # append-only for the app
            async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
                await session.execute(text(statement))
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        mine = await session.execute(text("SELECT count(*) FROM kb_reminders"))
        assert mine.scalar_one() == 1


async def test_req_kb_036_only_the_owner_sees_their_digest(world: World) -> None:
    a = world.a
    ids = await _articles(world, a, 6)
    await _dates(world, ids, review=5)
    assert (await _run(world, a)).digests == 1
    (digest,) = await _events(world, a, DIGEST)
    record_id = uuid.UUID(digest["payload"]["digest_id"])
    owner = uuid.UUID(digest["payload"]["owner_id"])
    assert owner == a.tech_a
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        assert await DIGEST_SOURCE.access(session, owner, record_id) is RecordAccess.FULL
        # Other staff, even the admin with every permission: the same as an unknown ID.
        for other in (a.tech_c, a.admin):
            assert await DIGEST_SOURCE.access(session, other, record_id) is RecordAccess.NONE
        assert await DIGEST_SOURCE.access(session, owner, uuid.uuid4()) is RecordAccess.NONE
    # Over HTTP, the record's delivery log: the owner reads it, another person gets not-found.
    params = {"record_type": "kb_reminder_digest", "record_id": str(record_id)}
    mine = await world.call("GET", "/notifications/deliveries", a, owner, params=params)
    assert mine.status_code == 200, mine.text
    theirs = await world.call("GET", "/notifications/deliveries", a, a.tech_c, params=params)
    assert problem(theirs) == (404, "notification_record_not_found")
