"""The installation's trusted CA certificates (D-250, Haider 12-25): store, list, and the loader.

Every outbound connection trusts these beside the system's public CAs (app/shared/egress/trust.py).
Installation-wide first (per-company lists come after 30 Jan): a platform table, read in a
platform session. Who may change it is decided by the caller (the console route: installation
admins; the operator's `supportx trust add --file`), and every change is audited by the caller with
the details `add`/`remove` return. Nothing here ever turns certificate checks off.
"""

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import event, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import Database
from app.core.errors import FieldError, NotFound, ParamValue, ValidationFailed
from app.modules.integrations.domain import trusted_certificates as rules
from app.modules.integrations.events import TrustedCertificatesChanged
from app.modules.integrations.infra.models import InstallationTrustedCertificate as Row
from app.shared.egress import trust
from app.shared.events import record_event

MAX_UPLOAD_BYTES = rules.MAX_UPLOAD_BYTES  # the operator command reads no more than this
TOO_MANY = "trusted_certificate_too_many"
ADDED = "integrations.trusted_certificate_added"
REMOVED = "integrations.trusted_certificate_removed"
Source = Literal["console", "operator"]
ALREADY = "trusted_certificate_already_trusted"
# The console right. Tenant admins hold it; the installation-admin rule still applies on top
# (rules.installation_admin_refusal), so a custom role holding it changes nothing alone.
MANAGE_TRUST = "integrations.manage_trusted_certificates"


@dataclass(frozen=True)
class Shown:
    """One trusted certificate as the console lists it (never more than public data)."""

    id: uuid.UUID
    subject: str
    issuer: str
    fingerprint: str
    not_before: datetime
    not_after: datetime
    expiring: bool  # within 30 days of its end: the console warns
    expired: bool  # past its end: the console says so (no connection trusts it any more)
    added_at: datetime


def _shown(row: Row, now: datetime) -> Shown:
    return Shown(
        id=row.id,
        subject=row.subject,
        issuer=row.issuer,
        fingerprint=row.fingerprint,
        not_before=row.not_before,
        not_after=row.not_after,
        expiring=rules.expiring(row.not_after, now),
        expired=rules.expired(row.not_after, now),
        added_at=row.created_at,
    )


def _live() -> object:
    return select(Row).where(Row.deleted_at.is_(None)).order_by(Row.not_after, Row.subject)


async def listed(session: AsyncSession, *, now: datetime | None = None) -> list[Shown]:
    """The live list, soonest to expire first."""
    moment = now or datetime.now(UTC)
    return [_shown(r, moment) for r in await session.scalars(_live())]  # type: ignore[call-overload]  # a Select


async def _audit(session: AsyncSession, code: str, row: Row, source: Source) -> None:
    """One platform audit entry (ADR-054) through 0291's narrow definer: typed keys, no free text.

    The installation-level record Haider asked for; the console's route also writes the acting
    admin's own tenant audit entry.
    """
    details = {
        "fingerprint": row.fingerprint,
        "not_after": row.not_after.date().isoformat(),
        "source": source,
    }
    await session.execute(
        text("SELECT platform_audit_integrations_append(:code, CAST(:details AS jsonb))"),
        {"code": code, "details": json.dumps(details)},
    )


def _forget_after_commit(session: AsyncSession) -> None:
    """Trust the new list in this process once committed, never before (lane A's review).

    Dropped before the commit, another request could reload the old list and keep it for the TTL.
    """
    event.listen(session.sync_session, "after_commit", lambda _: trust.forget(), once=True)


def _refused(code: str, index: int | None = None) -> ValidationFailed:
    params: dict[str, ParamValue] = {"position": index + 1} if index is not None else {}
    return ValidationFailed(
        errors=[
            FieldError(
                field="body.certificate",
                code=code,
                message_key=f"errors.field.{code}",
                params=params,
            )
        ]
    )


async def add(
    session: AsyncSession,
    data: bytes,
    actor: uuid.UUID | None,
    *,
    source: Source,
    now: datetime | None = None,
) -> tuple[list[Shown], dict[str, object]]:
    """Trust the upload's CA certificates (all or none); the rows made and the audit details.

    Refused (422, one code) when a certificate fails the rules, when one is already trusted, or
    when the list would pass MAX_CERTIFICATES.
    """
    moment = now or datetime.now(UTC)
    parsed = rules.parse(data, now=moment)
    if isinstance(parsed, rules.Refused):
        raise _refused(parsed.code, parsed.index)
    count = await session.scalar(
        select(func.count()).select_from(Row).where(Row.deleted_at.is_(None))
    )
    if int(count or 0) + len(parsed) > rules.MAX_CERTIFICATES:
        raise _refused(TOO_MANY)
    fingerprints = [p.fingerprint for p in parsed]
    taken = set(
        await session.scalars(
            select(Row.fingerprint).where(
                Row.deleted_at.is_(None), Row.fingerprint.in_(fingerprints)
            )
        )
    )
    if taken or len(set(fingerprints)) != len(fingerprints):
        index = next(
            (i for i, f in enumerate(fingerprints) if f in taken or fingerprints.index(f) != i),
            None,
        )
        raise _refused(ALREADY, index)
    rows = [
        Row(
            certificate_pem=p.pem,
            fingerprint=p.fingerprint,
            subject=p.subject[:500],
            issuer=p.issuer[:500],
            not_before=p.not_before,
            not_after=p.not_after,
            created_by=actor,
            updated_by=actor,
        )
        for p in parsed
    ]
    session.add_all(rows)
    try:
        await session.flush()
    except IntegrityError:
        # Another admin added the same certificate at the same moment (the live-fingerprint
        # index): the same answer as the check above, never a 500.
        raise _refused(ALREADY) from None
    for row in rows:
        await _audit(session, ADDED, row, source)
    _forget_after_commit(session)  # this process at once; the others within trust.TTL_SECONDS
    details: dict[str, object] = {
        "certificates": [
            {
                "fingerprint": r.fingerprint,
                "subject": r.subject,
                "not_after": r.not_after.isoformat(),
            }
            for r in rows
        ]
    }
    return [_shown(r, moment) for r in rows], details


async def remove(
    session: AsyncSession, certificate_id: uuid.UUID, actor: uuid.UUID | None, *, source: Source
) -> dict[str, object]:
    """Stop trusting one certificate (a soft delete); the audit details. Never refused for use.

    Connections that relied on it fail their certificate check from then on; the console lists the
    TLS sources so the admin can judge first (D-250).
    """
    row = await session.scalar(
        select(Row).where(Row.id == certificate_id, Row.deleted_at.is_(None))
    )
    if row is None:
        raise NotFound(code="trusted_certificate_not_found")
    row.deleted_at = datetime.now(UTC)
    row.updated_by = actor
    await session.flush()
    await _audit(session, REMOVED, row, source)
    _forget_after_commit(session)
    return {"fingerprint": row.fingerprint, "subject": row.subject}


async def announce(
    session: AsyncSession, certificate_ids: list[uuid.UUID], change: Literal["added", "removed"]
) -> None:
    """Tell the acting admin's console the list changed (their tenant session; IDs only)."""
    await record_event(
        session,
        TrustedCertificatesChanged(certificate_ids=certificate_ids, change=change),
        aggregate_id=certificate_ids[0],
        aggregate_version=1,  # a row is never edited: added, then perhaps removed
    )


async def installation_bundle(database: Database) -> str | None:
    """Every live certificate as one PEM bundle (the egress loader's source); None for none."""
    async with database.platform_session() as session:
        pems = list(
            await session.scalars(
                select(Row.certificate_pem).where(Row.deleted_at.is_(None)).order_by(Row.id)
            )
        )
    return rules.bundle(pems)


def register_loader(database: Database) -> None:
    """Make every outbound connection trust the installation's list (called at start).

    The tenant isn't used yet: installation-wide first. Per-company lists (after 30 Jan) join the
    installation's here, so a tenant's connections trust both and never another tenant's.
    """

    async def load(tenant_id: uuid.UUID | None) -> str | None:
        del tenant_id
        return await installation_bundle(database)

    trust.set_loader(load)
