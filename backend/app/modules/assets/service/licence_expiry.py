"""Licence expiry reminders and renewal (WP-065 L6; REQ-SAM-019; 0282).

Reminders: an hourly sweep, in every tenant with app.tenant_id set (RLS), records each lead time
reached (60, 30, 7 days before `expires_on`) once per expiry date and announces it through the
outbox; the one notification engine tells the owner (service/licence_notifications.py), as lane
B's contract renewals do. A rerun, or a second runner, sends nothing twice (a unique key).

Renewal (AC2): the expiry date moves on in place, with If-Match and the field history keeping the
previous one; reminders key on the date, so the new period is reminded afresh.
"""

import uuid
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import Database
from app.core.errors import FieldError, ValidationFailed
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules.assets.domain import licence_expiry as rules
from app.modules.assets.events import SoftwareLicenceExpiryDue
from app.modules.assets.infra.models import SoftwareLicence, SoftwareLicenceReminder
from app.modules.assets.service.assets import _require
from app.modules.assets.service.licences import RECORD_TYPE, _licence_changed, _stale, licence
from app.modules.assets.service.software import MANAGE
from app.modules.assets.service.valuations import today as tenant_today
from app.modules.identity_access import Subject
from app.shared.events import record_event
from app.shared.history import Change, Source, record_changes
from app.shared.history.conflicts import stale_version
from app.shared.ids import new_id
from app.shared.tenants import PausedCategory, Skip, each_tenant

log = get_logger(__name__)

SWEEP_BATCH = 500  # licences read at a time, until none are left
# Paused for a read-only tenant (D-212: no writes); the next writable run catches up.
WHEN_READ_ONLY = Skip(PausedCategory.AUTOMATIONS)


async def reminders_of(session: AsyncSession, row: SoftwareLicence) -> dict[int, bool]:
    """{lead time: sent} recorded for the licence's current expiry date (the dialog's chips)."""
    if row.expires_on is None:
        return {}
    found = await session.execute(
        select(SoftwareLicenceReminder.days, SoftwareLicenceReminder.sent).where(
            SoftwareLicenceReminder.licence_id == row.id,
            SoftwareLicenceReminder.expires_on == row.expires_on,
        )
    )
    return {int(days): bool(sent) for days, sent in found.all()}


async def remind_expiring(session: AsyncSession, today: date) -> int:
    """Record and announce the expiry reminders reached today; how many were sent (AC1)."""
    horizon = today + timedelta(days=rules.HORIZON_DAYS)
    sent = 0
    after: uuid.UUID | None = None
    while True:  # keyset batches: every licence in the horizon, however many
        statement = (
            select(SoftwareLicence)
            .where(
                SoftwareLicence.deleted_at.is_(None),
                SoftwareLicence.expires_on >= today,
                SoftwareLicence.expires_on <= horizon,
            )
            .order_by(SoftwareLicence.id)
            .limit(SWEEP_BATCH)
        )
        if after is not None:
            statement = statement.where(SoftwareLicence.id > after)
        rows = list(await session.scalars(statement))
        if not rows:
            return sent
        after = rows[-1].id
        for row in rows:
            sent += await _remind(session, row, today)


async def _remind(session: AsyncSession, row: SoftwareLicence, today: date) -> int:
    assert row.expires_on is not None  # noqa: S101 - the sweep selects dated licences only
    already = frozenset((await reminders_of(session, row)).keys())
    due = rules.due(row.expires_on, today, already)
    if due.send is None:
        return 0
    marks = [(due.send, True), *((days, False) for days in due.passed)]
    statement = (
        insert(SoftwareLicenceReminder)
        .values(
            [
                {
                    "tenant_id": row.tenant_id,
                    "id": new_id(),
                    "licence_id": row.id,
                    "expires_on": row.expires_on,
                    "days": days,
                    "sent": was_sent,
                }
                for days, was_sent in marks
            ]
        )
        .on_conflict_do_nothing(constraint="uq_software_licence_reminders_due")
        .returning(SoftwareLicenceReminder.days)
    )
    written = set((await session.execute(statement)).scalars().all())
    if due.send not in written:  # another runner wrote it first: it announces, not this one
        return 0
    await record_event(
        session,
        SoftwareLicenceExpiryDue(licence_id=row.id, days=due.send),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )
    return 1


async def renew(  # noqa: PLR0913 - the licence, its new date, the If-Match and the source
    session: AsyncSession,
    subject: Subject,
    licence_id: uuid.UUID,
    expires_on: date | None,
    *,
    expected_version: int,
    source: Source = "ui",
) -> SoftwareLicence:
    """Move the expiry date on (AC2): the given date, else one renewal period after the current.

    The field history keeps the previous date; L5's compliance reads `expires_on` live, so a
    licence renewed after it lapsed counts again at once.
    """
    _require(subject, MANAGE)
    row = await licence(session, subject, licence_id, lock=True)
    if _stale(row, expected_version):
        raise await stale_version(
            session, row, expected_version=expected_version, record_type=RECORD_TYPE,
            record_id=row.id,
        )  # fmt: skip
    if expires_on is None:
        months = rules.period_months(row.renewal, row.renewal_months)
        if months is None or row.expires_on is None:
            raise ValidationFailed(
                errors=[_error("expires_on", "software_licence_renew_date_required")]
            )
        expires_on = rules.next_expiry(row.expires_on, months)
    problem = rules.renewal_problem(row.expires_on, expires_on)
    if problem is not None:
        raise ValidationFailed(errors=[_error("expires_on", problem)])
    before = row.expires_on
    row.expires_on = expires_on
    row.version += 1
    row.updated_by = subject.user_id
    await session.flush()
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=row.id,
        version=row.version,
        kind="updated",
        changes=[
            Change("expires_on", before.isoformat() if before else None, expires_on.isoformat())
        ],
        source=source,
    )
    await _licence_changed(session, row, "updated", ["expires_on"])
    return row


def _error(field: str, code: str) -> FieldError:
    """A body field's problem, named `body.<field>` as the other modules' helpers do."""
    return FieldError(
        field=f"body.{field}", code=code, message_key=f"errors.field.{code}", params={}
    )


async def expiry_sweep(database: Database, settings: Settings) -> None:
    """Hourly, in every tenant with app.tenant_id set (RLS): each tenant's midnight is caught."""
    del settings
    async for tenant in each_tenant(
        database, purpose="assets__licence_expiry", when_read_only=WHEN_READ_ONLY
    ):
        async with database.tenant_session(TenantContext(tenant)) as session:
            reminded = await remind_expiring(session, await tenant_today(session))
        if reminded:
            log.info("licence_expiry_reminded", tenant_id=str(tenant), reminded=reminded)


__all__ = ["WHEN_READ_ONLY", "expiry_sweep", "remind_expiring", "reminders_of", "renew"]
