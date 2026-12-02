"""Sending surveys when a record closes (survey engine SV2; ADM-073, ADM-076, PRT-012).

A durable consumer of `work_items.work_item.status_changed`: a record that moves to resolved or
closed may get one invite from the definition serving its type. Outside the closing request,
so a survey problem never blocks closing; idempotent by the round (the record's reopen count):
the unique (tenant, record, round) index makes a resolve and a later close of the same round,
or two deliveries of one event, one invite. The Nth counters are locked FOR UPDATE.

Never sent to a service account, an inactive person, or anyone not a person, and never while
the tenant's licence is read-only (D-201): sending is a write, so a read-only closure sends
nothing and counts toward no Nth rule.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.modules import licensing
from app.modules.identity_access import active_user_ids, service_account_ids
from app.modules.work_items.domain import survey_sending as sending
from app.modules.work_items.domain.lifecycle import StatusCategory
from app.modules.work_items.domain.surveys import RECORD_TYPES
from app.modules.work_items.events import SurveySent
from app.modules.work_items.infra.models import (
    SurveyCounter,
    SurveyDefinition,
    SurveyInvite,
    SurveyVersion,
    WorkItem,
)
from app.shared.events import ConsumerSpec, EventEnvelope, record_event

CLOSING = frozenset({StatusCategory.RESOLVED.value, StatusCategory.CLOSED.value})


async def _serving(
    session: AsyncSession, record_type: str
) -> tuple[SurveyDefinition, SurveyVersion] | None:
    """The definition serving this type and its newest published version (the invite's).

    SV1 keeps at most one enabled definition per record type.
    """
    definition = await session.scalar(
        select(SurveyDefinition).where(
            SurveyDefinition.deleted_at.is_(None),
            SurveyDefinition.enabled.is_(True),
            SurveyDefinition.status == "published",
            SurveyDefinition.record_types.contains([record_type]),
        )
    )
    if definition is None or definition.published_version is None:
        return None
    version = await session.scalar(
        select(SurveyVersion).where(
            SurveyVersion.definition_id == definition.id,
            SurveyVersion.number == definition.published_version,
        )
    )
    return None if version is None else (definition, version)


async def _count(
    session: AsyncSession, definition_id: uuid.UUID, requester_id: uuid.UUID | None
) -> int:
    """Add this closure to a counter, locked, and return it (one row per definition/requester)."""
    await session.execute(
        insert(SurveyCounter)
        .values(
            tenant_id=_tenant(session),
            definition_id=definition_id,
            requester_id=requester_id,
            count=0,
        )
        .on_conflict_do_nothing()
    )
    owner = (
        SurveyCounter.requester_id.is_(None)
        if requester_id is None
        else SurveyCounter.requester_id == requester_id
    )
    row = await session.scalar(
        select(SurveyCounter)
        .where(SurveyCounter.definition_id == definition_id, owner)
        .with_for_update()
    )
    assert row is not None  # noqa: S101 - inserted above if missing
    row.count += 1
    return int(row.count)


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


async def _is_person(session: AsyncSession, user_id: uuid.UUID) -> bool:
    if user_id in await service_account_ids(session, [user_id]):
        return False
    return user_id in await active_user_ids(session, [user_id])


async def on_closed(envelope: EventEnvelope, session: AsyncSession) -> uuid.UUID | None:
    """The invite this closure makes, or None (not a closure, no survey, a rule said no)."""
    payload = envelope.payload
    if payload.get("status_category") not in CLOSING or payload.get("type") not in RECORD_TYPES:
        return None
    # D-201 (ADR-055): no sending under a read-only licence, as scheduled reports pause.
    if not (await licensing.current_state(envelope.tenant_id)).allows_writes:
        return None
    record = await session.get(WorkItem, uuid.UUID(str(payload["work_item_id"])))
    if record is None or record.deleted_at is not None:
        return None
    serving = await _serving(session, record.type)
    if serving is None:
        return None
    definition, version = serving
    rules = dict(version.content.get("rules") or {})
    requester = record.on_behalf_of_id or record.requester_id
    now = datetime.now(UTC)
    last = await session.scalar(
        select(func.max(SurveyInvite.sent_at)).where(
            SurveyInvite.requester_id == requester, SurveyInvite.is_test.is_(False)
        )
    )
    facts = sending.SendFacts(
        record={
            "type": record.type,
            "template_id": str(record.template_id) if record.template_id else None,
            "category_id": str(record.category_id) if record.category_id else None,
            "group_id": str(record.group_id) if record.group_id else None,
            "site_id": str(record.site_id) if record.site_id else None,
            "priority": record.priority,
            "channel": record.channel,
        },
        requester_is_person=await _is_person(session, requester),
        counter_after=await _count(session, definition.id, None),
        requester_count_after=await _count(session, definition.id, requester),
        last_invite_at=last,
    )
    if not sending.decide(rules, facts, now).send:
        return None
    _token, hashed = sending.new_token()  # the mail step (SV2b) mints its own at send
    made: uuid.UUID | None = await session.scalar(
        insert(SurveyInvite)
        .values(
            tenant_id=_tenant(session),
            definition_id=definition.id,
            version_number=version.number,
            work_item_id=record.id,
            requester_id=requester,
            token_hash=hashed,
            sent_at=now,
            expires_at=sending.expires_at(now, int(rules.get("expiry_days") or 7)),
            round=record.reopen_count,
            record_type=record.type,
        )
        .on_conflict_do_nothing(
            index_elements=["tenant_id", "work_item_id", "round"],
            index_where=SurveyInvite.is_test.is_(False),
        )
        .returning(SurveyInvite.id)
    )
    if made is not None:
        anonymous = bool(definition.anonymous or version.content.get("anonymous"))
        await record_event(
            session,
            SurveySent(
                invite_id=made,
                definition_id=definition.id,
                version_number=version.number,
                work_item_id=record.id,
                requester_id=None if anonymous else requester,
            ),
            aggregate_id=made,
        )
    return made


async def _handle(envelope: EventEnvelope, session: AsyncSession | None) -> None:
    assert session is not None  # noqa: S101 - transactional consumer
    await on_closed(envelope, session)


SURVEY_SENDING = ConsumerSpec(
    name="work_items__survey_sending",
    event_types=("work_items.work_item.status_changed",),
    handler=_handle,
)
