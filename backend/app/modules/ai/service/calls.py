"""The AI call log (REQ-AI-031): one row per call, the text cleared after the retention period.

Every call through the gateway is written here, refused and failed ones too: tenant, feature,
user, record, provider, model, the masked input, the output, tools, sources, latency, tokens,
cost and guardrail events. The person's choice (accepted, edited, discarded) is added later by
the feature. After the tenant's retention period (30 days unless changed) a daily job clears
the text and keeps the row, so usage and outcome reporting still work.
"""

import uuid
from collections.abc import Iterable
from datetime import timedelta
from typing import Literal

import structlog
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import Database
from app.core.errors import NotFound
from app.core.tenancy import TenantContext
from app.modules.ai.events import AiCallLogged
from app.modules.ai.infra.models import AiCall, AiCallPerson, AiSettings
from app.modules.ai.service.settings import session_tenant
from app.modules.audit import WORKER, record
from app.modules.identity_access import Subject
from app.shared.clock import system_clock
from app.shared.events import record_event

log = structlog.get_logger(__name__)

# REQ-AI-034 (WP-059a S4): `discarded` is the old word for `rejected`, kept for older clients.
Outcome = Literal["accepted", "edited", "rejected", "ignored", "discarded"]


async def record_call(
    session: AsyncSession, people: Iterable[uuid.UUID] = (), /, **fields: object
) -> AiCall:
    """Write one call and who it is about; returns it (its ID goes to the feature).

    The log is told in the same transaction (rule b): the call's ID only.
    """
    tenant = session_tenant(session)
    call = AiCall(tenant_id=tenant, **fields)
    session.add(call)
    await session.flush()
    for person in sorted(set(people)):
        session.add(AiCallPerson(tenant_id=tenant, call_id=call.id, person_id=person))
    await record_event(session, AiCallLogged(call_id=call.id), aggregate_id=call.id)
    await session.flush()
    return call


async def set_outcome(  # noqa: PLR0913 - the call, what was done, how much, the rating
    session: AsyncSession,
    subject: Subject,
    call_id: uuid.UUID,
    outcome: Outcome,
    *,
    edit_ratio: int | None = None,
    rating: int | None = None,
) -> AiCall:
    """What the person did with the answer. Only the person who made the call says so.

    `edit_ratio` (0 to 100): how much of an edited draft changed; `rating` (-1 or 1): the
    answer's thumbs (REQ-AI-034). Each kept only where it means something.
    """
    call = await session.get(AiCall, call_id)
    if call is None or call.user_id != subject.user_id:
        raise NotFound(code="ai_call_not_found")
    call.outcome = "rejected" if outcome == "discarded" else outcome
    call.edit_ratio = edit_ratio if call.outcome == "edited" else None
    if rating is not None:
        call.rating = rating
    await record_event(session, AiCallLogged(call_id=call.id), aggregate_id=call.id)
    await session.flush()
    return call


async def guardrail_flags(session: AsyncSession, call_id: uuid.UUID | None) -> tuple[bool, bool]:
    """(checked, truncated) from a call's guardrail events (REQ-AI-022, 017).

    For a stored answer (a summary) that is shown again later.
    """
    if call_id is None:
        return True, False
    events = await session.scalar(select(AiCall.guardrail_events).where(AiCall.id == call_id))
    kinds = {e.get("type") for e in events or [] if isinstance(e, dict)}
    return "not_checked" not in kinds, "input_truncated" in kinds


async def provenance(session: AsyncSession, call_id: uuid.UUID | None) -> tuple[str, str] | None:
    """(provider, model) of a logged call (REQ-AI-013): who wrote a stored answer shown later."""
    if call_id is None:
        return None
    row = (
        await session.execute(select(AiCall.provider, AiCall.model).where(AiCall.id == call_id))
    ).first()
    return None if row is None else (row[0], row[1])


PURGE_BATCH = 1000  # rows per statement: each stays short, even after a long outage


async def purge_text(session: AsyncSession) -> int:
    """Clear the text of this tenant's calls older than its retention period; rows stay.

    In batches, so no single statement grows with the backlog. Every purge that clears
    anything is audited (D-131), with the count and the retention period applied.
    """
    days = await session.scalar(select(AiSettings.log_retention_days)) or 30
    now = system_clock.now()
    cleared = 0
    while True:
        batch = (
            select(AiCall.id)
            .where(AiCall.created_at < now - timedelta(days=days), AiCall.text_purged_at.is_(None))
            .limit(PURGE_BATCH)
        )
        result = await session.execute(
            update(AiCall)
            .where(AiCall.id.in_(batch))
            .values(masked_input=None, output=None, text_purged_at=now)
        )
        done = int(getattr(result, "rowcount", 0) or 0)
        cleared += done
        if done < PURGE_BATCH:
            break
    if cleared:
        await record(
            session,
            action_code="ai.calls_purged",
            facts=WORKER,
            object_type="ai_calls",
            details={"calls": cleared, "retention_days": days},
        )
    return cleared


async def purge_sweep(database: Database, settings: Settings) -> None:
    """Daily, in every tenant: the retention period of AI call text (a privacy job)."""
    del settings
    async with database.platform_session() as platform:
        tenants = list((await platform.scalars(text("SELECT audit_tenant_ids()"))).all())
    for tenant in tenants:
        async with database.tenant_session(TenantContext(tenant)) as session:
            cleared = await purge_text(session)
        if cleared:
            log.info("ai_call_text_purged", tenant_id=str(tenant), calls=cleared)


# A person pressing Stop is not a failure (the coordinator, 2026-12-03): anything that counts or
# alerts on failed calls (the AI log's views, outcome reports, metrics) asks this, never
# `status == "failed"` alone. Logged as failed + ai_stopped until a "stopped" status (post-R1).
STOPPED = "ai_stopped"
FAILURE_EXCLUDED = frozenset({STOPPED})


def is_failure(status: str, error_code: str | None) -> bool:
    """Whether a logged call counts as a failure (a stopped one never does)."""
    return status == "failed" and error_code not in FAILURE_EXCLUDED
