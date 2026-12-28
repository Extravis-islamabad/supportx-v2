"""Writing audit entries (REQ-AUD-001 to 006; ADR-027).

Three ways in:

* `audited(action, object_type=..., object_param=...)`: a route dependency for privileged writes.
  On success it writes the entry in the request's own transaction (so the entry exists exactly
  when the change committed) and links the field history the request wrote (REQ-AUD-006). The
  route may add details through the `AuditNote` it receives. Refused and failed attempts are
  written by the error observer (`log_refusal`) in a separate transaction after the rollback.
* `audit_read(category)`: a route dependency for sensitive reads (REQ-AUD-004), at most one entry
  per person, category and object per read window (10 minutes by default).
* `record(...)`: for code without a route (sign-in, workers, the audit module itself).

Every entry goes into `audit_queue` and raises `audit.entry.recorded`, which wakes the sealer
(service/sealing.py). Personal values (IP address, user agent, free-text reasons) are stored
outside the hash in `audit_personal`, committed to by salted hashes (domain/integrity.py).
"""

import os
import uuid
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from fastapi import Depends, Request
from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_REQUEST_KEY, SESSION_TENANT_KEY, Database, TenantSession
from app.core.logging import get_logger
from app.core.request_context import current_request_id
from app.core.tenancy import TenantContext
from app.modules.audit.domain.catalogue import (
    ALWAYS_LOGGED_READS,
    AuditActorType,
    AuditClient,
    AuditOutcome,
    ReadCategory,
    action,
    read_action,
)
from app.modules.audit.domain.integrity import SALT_SIZE, commitment, entry_hash, plain
from app.modules.audit.domain.lifecycle import RECORD_TYPES, FieldDiff, events_of_saves
from app.modules.audit.events import AuditAlertRaised, AuditEntryRecorded
from app.modules.audit.infra.models import AuditEntry, AuditPersonal, AuditQueueItem
from app.modules.audit.service.fingerprints import EntryFingerprint, for_saves
from app.modules.audit.service.settings import load_settings
from app.shared.clock import Clock, system_clock
from app.shared.db.deferred import deferred
from app.shared.events import record_event
from app.shared.history import CLIENT_HEADER, SavedRecord, recorded_change_ids
from app.shared.ids import new_id

log = get_logger(__name__)

AUDIT_ATTR = "__supportx_audit__"
READ_ATTR = "__supportx_audit_read__"
REASON_MAX = 500
USER_AGENT_MAX = 300
PROBING_ALERT_EVERY = timedelta(hours=1)
PROBING_ACTION = "audit.probing_detected"
_CLIENTS = {c.value for c in AuditClient}


@dataclass
class AuditNote:
    """What a route adds to its audit entry.

    Details hold codes, IDs and counts only (no names, no free text: those are personal data and
    go in `reason`).
    """

    object_type: str | None = None
    object_id: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    reason: str | None = None
    skip: bool = False  # nothing changed (an idempotent no-op): write no entry
    # A refusal the route itself identified (a money kind's own side, ADR-060 §5): the error
    # observer writes the attempt's ONE entry under this action instead of the route's, outcome
    # refused, with `refusal_details` (codes and IDs the server checked before refusing, unlike
    # `details`, which a refusal only keeps as unverified IDs). The action must be in the
    # catalogue; an unknown one keeps the route's entry, naming it as `kind_action`.
    refusal_action: str | None = None
    refusal_details: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class RequestFacts:
    """Who and where, taken from the request."""

    client: AuditClient
    request_id: str | None
    ip: str | None
    user_agent: str | None

    @classmethod
    def of(cls, request: Request, client: str | None = None) -> "RequestFacts":
        """Facts of an HTTP request.

        The client header is informational, never a control; `client` overrides it where the
        server knows better (the session's app at sign-in).
        """
        claimed = (client or request.headers.get(CLIENT_HEADER, "")).strip().lower()
        client = AuditClient(claimed) if claimed in _CLIENTS else AuditClient.API
        agent = request.headers.get("user-agent")
        return cls(
            client=client,
            request_id=current_request_id(),
            ip=request.client.host if request.client else None,
            user_agent=agent[:USER_AGENT_MAX] if agent else None,
        )


WORKER = RequestFacts(AuditClient.WORKER, None, None, None)


@dataclass(frozen=True)
class _Acting:
    """Who acted, for whom, and what the entry says about the actor (WP-057 S4b, REQ-AUD-014)."""

    type: AuditActorType
    id: uuid.UUID | None
    on_behalf: uuid.UUID | None = None
    details: Mapping[str, Any] = field(default_factory=dict)

    @property
    def subject(self) -> uuid.UUID | None:
        """Whose personal data (IP, device) the entry holds: a person, never a key or an agent."""
        if self.type in {AuditActorType.API_KEY, AuditActorType.AI_AGENT}:
            return self.on_behalf
        return self.id


_NEEDS_BEHALF = frozenset({AuditActorType.API_KEY, AuditActorType.AI_AGENT})


def _acting(context: object) -> _Acting:  # noqa: PLR0911 - one return per kind of actor
    """The real actor of the session's work (REQ-AUD-014).

    An AI agent acts for a person; an API key acts for its owner, and a service account's key is
    the account itself (the key is named in the details); a signed-in person acts as themselves.
    """
    if not isinstance(context, TenantContext) or context.user_id is None:
        return _Acting(AuditActorType.SYSTEM, None)
    if context.agent is not None:
        agent = context.agent
        return _Acting(
            AuditActorType.AI_AGENT,
            agent.id,
            on_behalf=context.user_id,
            details={
                "agent": {"key": agent.key, "version": agent.version, "tools": list(agent.tools)}
            },
        )
    if context.api_key_id is not None and context.service_identity:
        return _Acting(
            AuditActorType.SERVICE_ACCOUNT,
            context.user_id,
            details={"api_key_id": str(context.api_key_id)},
        )
    if context.api_key_id is not None:
        return _Acting(AuditActorType.API_KEY, context.api_key_id, on_behalf=context.user_id)
    if context.previewed_by is not None:
        # PRT-032 (lane B's condition 6): during a preview the admin acts, never the person.
        return _Acting(
            AuditActorType.PERSON,
            context.previewed_by,
            details={"previewing_as": str(context.user_id), "preview_id": str(context.preview_id)},
        )
    if context.support_grant_id is not None:
        # An Extravis engineer under a tenant admin's grant (D-173, D-178): the grant is named, so
        # its end-of-grant summary lists every write (lane B (7)).
        return _Acting(
            AuditActorType.VENDOR_SUPPORT,
            context.user_id,
            details={"grant_id": str(context.support_grant_id)},
        )
    return _Acting(AuditActorType.PERSON, context.user_id)


def _actor(session: AsyncSession) -> tuple[AuditActorType, uuid.UUID | None]:
    acting = _acting(session.info.get(SESSION_TENANT_KEY))
    return acting.type, acting.id


async def record(  # noqa: PLR0913 - every part of an entry, keyword-only
    session: AsyncSession,
    *,
    action_code: str,
    facts: RequestFacts,
    outcome: AuditOutcome = AuditOutcome.DONE,
    reason_code: str | None = None,
    object_type: str | None = None,
    object_id: str | uuid.UUID | None = None,
    details: Mapping[str, Any] | None = None,
    reason: str | None = None,
    change_id: uuid.UUID | None = None,
    actor: tuple[AuditActorType, uuid.UUID | None] | None = None,
    clock: Clock = system_clock,
    events: Sequence[str] | None = None,
    fingerprint: EntryFingerprint | None = None,
) -> uuid.UUID:
    """Write one entry in the session's transaction and queue it for sealing. Returns its ID.

    `events`: a save's lifecycle events (WP-064), each a catalogue code; the first is the action.
    `fingerprint`: the save's change-set fingerprint (WP-064 S2, ADR-046); digests only.
    """
    spec = action(action_code)
    if events is not None:
        for code in events:
            action(code)  # an unknown code fails here, never as an unlabelled entry
        if not events or events[0] != action_code:
            msg = "a save's events start with its action"
            raise ValueError(msg)
    context: TenantContext = session.info[SESSION_TENANT_KEY]
    # An explicit actor (a worker, a link's recipient) is taken as given; otherwise the session's.
    if actor is not None and actor[0] in _NEEDS_BEHALF:
        # A key or an agent always acts for someone: only the session's context can say whom.
        msg = f"an explicit {actor[0].value} actor would lose whom it acted for"
        raise ValueError(msg)
    acting = _acting(context) if actor is None else _Acting(*actor)
    actor_type, actor_id = acting.type, acting.id
    subject = acting.subject
    entry_id = new_id()
    occurred_at = clock.now()
    personal_data = {
        key: value
        for key, value in (
            ("ip", facts.ip),
            ("user_agent", facts.user_agent),
            ("reason", reason[:REASON_MAX] if reason else None),
        )
        if value
    }
    personal: list[AuditPersonal] = []
    commitments: dict[str, str] = {}
    if personal_data and subject is not None:
        salt = os.urandom(SALT_SIZE)
        commitments[str(subject)] = commitment(salt, personal_data)
        personal.append(
            AuditPersonal(
                tenant_id=context.tenant_id,
                entry_id=entry_id,
                subject_id=subject,
                salt=salt,
                data=personal_data,
                occurred_at=occurred_at,
            )
        )
    row: dict[str, Any] = {
        "id": entry_id,
        "tenant_id": context.tenant_id,
        "occurred_at": occurred_at,
        "action": spec.code,
        "category": spec.category.value,
        "module": spec.module,
        "outcome": outcome.value,
        "reason_code": reason_code,
        "actor_type": actor_type.value,
        "actor_id": actor_id,
        "on_behalf_id": acting.on_behalf,
        "object_type": object_type,
        "object_id": str(object_id) if object_id is not None else None,
        "details": plain({**acting.details, **(details or {})}),
        "client": facts.client.value,
        "request_id": facts.request_id,
        "change_id": change_id,
        "personal_commitments": commitments,
        "events": list(events) if events is not None else None,
        "fingerprint": fingerprint.value if fingerprint is not None else None,
        "personal_fingerprint": fingerprint.personal if fingerprint is not None else None,
        "fingerprint_saves": list(fingerprint.saves) if fingerprint is not None else None,
        "personal_subjects": list(fingerprint.subjects) if fingerprint is not None else None,
    }
    entry = AuditEntry(**row, entry_hash=entry_hash(row))
    queued = AuditQueueItem(tenant_id=context.tenant_id, entry_id=entry_id, occurred_at=occurred_at)
    if (buffer := deferred(session)) is not None:
        # An import batch (step B): the entry first, then its personal data and queue place, one
        # INSERT per table for the whole batch; the event below is buffered too.
        buffer.add(entry, *personal, queued)
    else:
        session.add(entry)
        session.add_all(personal)
        session.add(queued)
        await session.flush()
    await record_event(session, AuditEntryRecorded(entry_id=entry_id), aggregate_id=entry_id)
    return entry_id


async def record_alone(
    database: Database,
    context: TenantContext,
    *,
    action_code: str,
    facts: RequestFacts,
    **values: Any,  # noqa: ANN401 - record()'s keyword arguments
) -> uuid.UUID:
    """`record` in a transaction of its own (sign-in, refusals after a rollback, workers)."""
    async with database.tenant_session(context) as session:
        return await record(session, action_code=action_code, facts=facts, **values)


# --- record lifecycle (WP-064, D-150, ADR-045) ---------------------------------------------------

# The audited() action of the route serving this session's request, while it runs.
ROUTE_ACTION_KEY = "supportx.audit.route_action"
# Saves the route made, written as its entries when it finishes (same transaction).
PENDING_SAVES_KEY = "supportx.audit.pending_saves"


def _session_facts(session: AsyncSession) -> RequestFacts:
    request = session.info.get(SESSION_REQUEST_KEY)
    return RequestFacts.of(request) if isinstance(request, Request) else WORKER


def _automation(ref: object) -> dict[str, Any]:
    """The automation that made a save, as codes and IDs only (a rule's name is free text)."""
    if not isinstance(ref, Mapping):
        return {}
    found = {"automation": ref.get("kind"), "automation_id": ref.get("id")}
    return {key: str(value) for key, value in found.items() if value is not None}


async def _write_save(
    session: AsyncSession,
    saves: Sequence[SavedRecord],
    *,
    facts: RequestFacts,
    route: str | None,
    note: AuditNote | None = None,
) -> uuid.UUID:
    """One record's entry for its saves in this request: all their events, the first the action.

    Each save's events come from its own kind and source (lane A: the SLA engine's save in the
    same request is not a person's due-date edit); the last save gives the change ID and
    version. The entry carries the fingerprint of all the saves' changes (ADR-046).
    """
    last = saves[-1]
    spec = RECORD_TYPES[last.subtype or last.record_type]
    events = events_of_saves(
        spec,
        [(s.kind, [FieldDiff(c.field, c.old, c.new) for c in s.changes], s.source) for s in saves],
        route,
    )
    sources = list(dict.fromkeys(s.source for s in saves))
    details: dict[str, Any] = dict(note.details) if note is not None else {}
    details.update(
        {"record_version": last.version, "source": sources[0] if len(sources) == 1 else sources},
        **_automation(next((s.automation_ref for s in saves if s.automation_ref), None)),
    )
    reason = (note.reason if note is not None else None) or next(
        (s.reason for s in saves if s.reason), None
    )
    return await record(
        session,
        action_code=events[0],
        facts=facts,
        object_type=spec.record_type,
        object_id=last.record_id,
        details=details,
        reason=reason,
        change_id=last.change_id,
        events=events,
        fingerprint=await for_saves(session, spec, saves),
    )


def group_saves(saves: Sequence[SavedRecord]) -> list[list[SavedRecord]]:
    """A request's saves, grouped by record in first-save order (one user action, one entry)."""
    groups: dict[tuple[str, str | None, uuid.UUID], list[SavedRecord]] = {}
    for saved in saves:
        groups.setdefault((saved.record_type, saved.subtype, saved.record_id), []).append(saved)
    return list(groups.values())


class LifecycleSink:
    """The audit module's side of app/shared/history's audit sink port."""

    def handles(self, record_type: str, subtype: str | None) -> bool:
        """Saves of the types in the lifecycle table (a work item by its subtype)."""
        return (subtype or record_type) in RECORD_TYPES

    async def saved(self, session: AsyncSession, record: SavedRecord) -> None:
        """Write the save's entry now, or, inside an audited route, when the route finishes."""
        if session.info.get(ROUTE_ACTION_KEY) is not None:
            session.info.setdefault(PENDING_SAVES_KEY, []).append(record)
            return
        await _write_save(session, [record], facts=_session_facts(session), route=None)


# --- route dependencies ------------------------------------------------------------------------


def _same_object(record_id: object, object_id: object) -> bool:
    """The saved record is the route's object (lane C's #631 review).

    The note's ID is the raw path string, so an upper-cased or braced UUID in the URL is still
    the same record: compared as UUIDs when both parse, as strings otherwise.
    """
    try:
        return uuid.UUID(str(record_id)) == uuid.UUID(str(object_id))
    except ValueError:
        return str(record_id) == str(object_id)


def audited(
    action_code: str,
    *,
    object_type: str | None = None,
    object_param: str | None = None,
    detail_params: tuple[str, ...] = (),
) -> Any:  # noqa: ANN401 - FastAPI's Depends marker
    """Route dependency for a privileged write.

    Use it as:

        note: Annotated[AuditNote, audited("role.updated", object_type="role")]
        @router.post(..., dependencies=[audited("site.member_added", ...)])

    `object_param` names the path parameter holding the object ID; `detail_params` are path
    parameters copied into the details (IDs only). Function scope: the entry is written after
    the endpoint and before the request's transaction commits.
    """
    action(action_code)  # unknown actions fail at import time, not at the first request

    async def dependency(request: Request, session: TenantSession) -> AsyncIterator[AuditNote]:
        note = AuditNote(
            object_type=object_type,
            object_id=request.path_params.get(object_param) if object_param else None,
            details={name: request.path_params.get(name) for name in detail_params},
        )
        # Saves of audited record types made by this route wait for it (LifecycleSink.saved).
        session.info[ROUTE_ACTION_KEY] = action_code
        # The error observer reads it on a refusal: what the request named, unverified (below).
        request.state.audit_note = note
        yield note  # an exception here propagates: refusals are logged by the error observer
        saves: list[SavedRecord] = session.info.pop(PENDING_SAVES_KEY, [])
        session.info.pop(ROUTE_ACTION_KEY, None)
        if saves:
            # One entry per record the route saved (its saves merged), led by the route's action
            # for the route's own record, with the route's details and reason; the route writes
            # no second entry (WP-064, ADR-045).
            facts = RequestFacts.of(request)
            merged = group_saves(saves)
            matched = next(
                (i for i, m in enumerate(merged) if _same_object(m[-1].record_id, note.object_id)),
                None,
            )
            # The route names an object none of its saves is (a workflow stop names the instance
            # but saves the request, lane A's #630): its action is that object's own entry, and
            # the saves are plain record entries. Never merged onto another record. A route
            # naming no object yet (a create) leads its first save, as before.
            own_entry = matched is None and note.object_id is not None
            lead = None if own_entry else (matched if matched is not None else 0)
            for index, saved in enumerate(merged):
                await _write_save(
                    session,
                    saved,
                    facts=facts,
                    route=action_code if index == lead else None,
                    note=note if index == lead else None,
                )
            if not own_entry:
                return
        if note.skip:
            return
        change_ids = recorded_change_ids(session)
        await record(
            session,
            action_code=action_code,
            facts=RequestFacts.of(request),
            object_type=note.object_type,
            object_id=note.object_id,
            details=note.details,
            reason=note.reason,
            change_id=change_ids[-1] if change_ids else None,
        )

    setattr(dependency, AUDIT_ATTR, AuditRouteSpec(action_code, object_type, object_param))
    return Depends(dependency, scope="function")


@dataclass(frozen=True)
class AuditRouteSpec:
    """What the error observer needs to log a refused attempt at an audited route."""

    action_code: str
    object_type: str | None
    object_param: str | None


def audit_read(
    category: ReadCategory, *, object_type: str | None = None, object_param: str | None = None
) -> Any:  # noqa: ANN401 - FastAPI's Depends marker
    """Route dependency for a sensitive read (REQ-AUD-004), coalesced per read window.

    Use it in `dependencies=[audit_read(ReadCategory.ACCESS_INFORMATION)]`.
    """
    spec = read_action(category)

    async def dependency(request: Request, session: TenantSession) -> AsyncIterator[None]:
        yield
        settings = await load_settings(session)
        if category not in ALWAYS_LOGGED_READS and category.value not in settings.read_categories:
            return
        object_id = request.path_params.get(object_param) if object_param else None
        since = system_clock.now() - timedelta(minutes=settings.read_window_minutes)
        context = session.info.get(SESSION_TENANT_KEY)
        if isinstance(context, TenantContext) and context.previewed_by is not None:
            # PRT-032 (lane B's condition 6): a preview's read is the admin's, written in the
            # admin's own session (the preview's own transactions cannot write).
            database: Database = request.app.state.db
            admin = TenantContext(context.tenant_id, context.previewed_by)
            async with database.tenant_session(admin) as admin_session:
                if await _read_logged_since(
                    admin_session, spec.code, context.previewed_by, object_id, since
                ):
                    return
                await record(
                    admin_session,
                    action_code=spec.code,
                    facts=RequestFacts.of(request),
                    object_type=object_type,
                    object_id=object_id,
                    details={
                        "previewing_as": str(context.user_id),
                        "preview_id": str(context.preview_id),
                    },
                )
            return
        _, actor_id = _actor(session)
        if await _read_logged_since(session, spec.code, actor_id, object_id, since):
            return
        await record(
            session,
            action_code=spec.code,
            facts=RequestFacts.of(request),
            object_type=object_type,
            object_id=object_id,
        )

    setattr(dependency, READ_ATTR, category)
    return Depends(dependency, scope="function")


async def _read_logged_since(
    session: AsyncSession,
    action_code: str,
    actor_id: uuid.UUID | None,
    object_id: str | None,
    since: datetime,
) -> bool:
    query = select(
        exists().where(
            AuditEntry.actor_id == actor_id if actor_id else AuditEntry.actor_id.is_(None),
            AuditEntry.action == action_code,
            AuditEntry.occurred_at >= since,
            AuditEntry.object_id == object_id if object_id else AuditEntry.object_id.is_(None),
        )
    )
    return bool((await session.execute(query)).scalar())


# --- refused and failed attempts (REQ-AUD-005) ---------------------------------------------------

# Policy refusals (outcome refused, and counted toward the probing alert): the right is missing,
# or the request's own side may not decide it (ADR-060 §5, `approval_own_side`, lane C's #1136
# review: a refusal of money policy, never a failure). Anything else refused is `failed`.
REFUSED_CODES = frozenset(
    {
        "permission_denied",
        "entitlement_required",
        "read_only_mode",
        "not_entitled",
        "not_found",
        "approval_own_side",
    }
)


def route_spec(request: Request) -> AuditRouteSpec | None:
    """The audit spec of the route that handled `request`, if it is audited."""
    route = request.scope.get("route")
    dependant = getattr(route, "dependant", None)
    if dependant is None:
        return None
    pending = list(dependant.dependencies)
    while pending:
        dependency = pending.pop()
        spec = getattr(dependency.call, AUDIT_ATTR, None)
        if isinstance(spec, AuditRouteSpec):
            return spec
        pending.extend(dependency.dependencies)
    return None


REQUESTED_LIST_MAX = 100  # IDs kept per list in a refused entry's `requested`


def _is_id(value: object) -> bool:
    try:
        uuid.UUID(str(value))
    except ValueError:
        return False
    return isinstance(value, (str, uuid.UUID))


def requested_ids(note: AuditNote | None) -> dict[str, Any]:
    """What a refused request named, from its route's note: IDs only, never free text.

    A route may fill its note from the request before its service runs (lane A's #612); on a
    refusal those values were never checked, so they go under `requested`, and anything that is
    not an ID (or a list of IDs) is dropped (§7.4: no free text, no values in the log).
    """
    if note is None:
        return {}
    found: dict[str, Any] = {}
    # The canonical form, so an uppercase, braced or urn ID logs as the one a search uses.
    for key, value in note.details.items():
        if _is_id(value):
            found[key] = str(uuid.UUID(str(value)))
        elif isinstance(value, list) and value and all(_is_id(v) for v in value):
            # A long list is capped, its full length kept beside it (lane C, #625).
            found[key] = [str(uuid.UUID(str(v))) for v in value[:REQUESTED_LIST_MAX]]
            if len(value) > REQUESTED_LIST_MAX:
                found[f"{key}_count"] = len(value)
    return found


def _refusal_action(spec: AuditRouteSpec, note: object) -> tuple[str, dict[str, str]]:
    """The action a refused attempt is logged under, and the details the route's note adds.

    The route's own action, unless its note names a refusal action (AuditNote.refusal_action):
    then that one, the route's action kept as `route_action`, so the attempt is still ONE entry.
    An action missing from the catalogue (a programming error) never loses the entry: the
    route's action stands, naming it as `kind_action`.
    """
    if not isinstance(note, AuditNote) or not note.refusal_action:
        return spec.action_code, {}
    details = dict(note.refusal_details)
    try:
        action(note.refusal_action)
    except KeyError:
        log.warning("audit_refusal_action_unknown", action=note.refusal_action)
        return spec.action_code, {**details, "kind_action": note.refusal_action}
    return note.refusal_action, {**details, "route_action": spec.action_code}


async def log_refusal(request: Request, status: int, code: str) -> None:
    """Error observer: write a refused/failed entry for an audited route, then check probing."""
    spec = route_spec(request)
    context = getattr(request.state, "tenant_context", None)
    database: Database | None = getattr(request.app.state, "db", None)
    if spec is None or not isinstance(context, TenantContext) or database is None:
        return  # not audited, or nobody signed in (401 happens before any tenant is known)
    outcome = AuditOutcome.REFUSED if code in REFUSED_CODES else AuditOutcome.FAILED
    note = getattr(request.state, "audit_note", None)
    action_code, own = _refusal_action(spec, note)
    if action_code != spec.action_code:
        outcome = AuditOutcome.REFUSED  # the route identified a policy refusal (AuditNote)
    facts = RequestFacts.of(request)
    previewing: dict[str, str] = {}
    if context.previewed_by is not None:
        # PRT-032 (condition 6): a refusal in a preview is the admin's, written in their session
        # (the preview's own cannot write), naming the person previewed.
        previewing = {
            "previewing_as": str(context.user_id),
            "preview_id": str(context.preview_id),
        }
        context = TenantContext(context.tenant_id, context.previewed_by)
    async with database.tenant_session(context) as session:
        await record(
            session,
            action_code=action_code,
            facts=facts,
            outcome=outcome,
            reason_code=code,
            object_type=spec.object_type,
            object_id=request.path_params.get(spec.object_param) if spec.object_param else None,
            details={
                **previewing,
                "status": status,
                **own,
                **({"requested": requested} if (requested := requested_ids(note)) else {}),
            },
        )
        # A preview's refusals are never someone probing, so no probing alert (lane B's #739
        # review): the read-only guardrail working (preview_read_only, preview_not_available), and
        # the person's own limits showing (permission_denied, not_found: what they may not open is
        # exactly what the admin came to see).
        if outcome is AuditOutcome.REFUSED and context.user_id is not None and not previewing:
            await _check_probing(session, context.user_id, facts)


async def _check_probing(session: AsyncSession, actor_id: uuid.UUID, facts: RequestFacts) -> None:
    """N refusals by one person within the window raise one alert per hour (Appendix A)."""
    settings = await load_settings(session)
    now = system_clock.now()
    refusals = await session.scalar(
        select(func.count())
        .select_from(AuditEntry)
        .where(
            # A person refused through their own key or an agent acting for them counts too (S4b).
            or_(AuditEntry.actor_id == actor_id, AuditEntry.on_behalf_id == actor_id),
            AuditEntry.outcome == AuditOutcome.REFUSED.value,
            AuditEntry.occurred_at >= now - timedelta(minutes=settings.refusal_window_minutes),
        )
    )
    if (refusals or 0) < settings.refusal_threshold:
        return
    alerted = await session.scalar(
        select(
            exists().where(
                AuditEntry.action == PROBING_ACTION,
                AuditEntry.object_id == str(actor_id),
                AuditEntry.occurred_at >= now - PROBING_ALERT_EVERY,
            )
        )
    )
    if alerted:
        return
    entry_id = await record(
        session,
        action_code=PROBING_ACTION,
        facts=facts,
        object_type="user",
        object_id=actor_id,
        details={"refusals": int(refusals or 0), "window_minutes": settings.refusal_window_minutes},
        actor=(AuditActorType.SYSTEM, None),
    )
    await record_event(
        session,
        AuditAlertRaised(alert="probing", entry_id=entry_id, actor_id=actor_id),
        aggregate_id=entry_id,
    )
    log.warning("audit_probing_detected", actor_id=str(actor_id), refusals=refusals)
