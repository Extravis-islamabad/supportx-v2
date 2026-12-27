"""Cost centres and their financial owner (WP-065 B7; D-231; REQ-PUR-017).

The tenant's cost centres live here, in organization; assets, requests (charge-back) and
purchase orders name them by ID through the port at the end, never by table (rule e).

- Reading the list needs only being signed in: every form with a cost centre picks from it.
- Keeping them (add, rename, owner, retire, remove) needs `cost_centres.manage`:
  admins and the roles they make, never vendor support (the coordinator, 2026-12-15).
- A code is unique among the tenant's live cost centres, case aside; English is required in
  the names. The owner is a person of the tenant (the "financial owner" the reports group by).
- A retired one stays on the records that have it and is refused for new ones.

Every save keeps field history and writes its event to the outbox in the same transaction;
changes need the version read (If-Match).
"""

import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.core.errors import Conflict, FieldError, NotFound, PermissionDenied, ValidationFailed
from app.modules.organization.events import CostCentreChanged
from app.modules.organization.infra.models import CostCentre
from app.shared.events import record_event
from app.shared.history import Change, Source, record_changes
from app.shared.history.conflicts import stale_version
from app.shared.ids import new_id

MANAGE = "cost_centres.manage"
RECORD_TYPE = "cost_centre"
CODE_MAX = 60
NAME_MAX = 200
LANGUAGES = ("en", "ar", "ur")
PORT_BATCH = 1_000


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


def _error(field_name: str, code: str, **params: Any) -> FieldError:  # noqa: ANN401 - label params
    return FieldError(
        field=f"body.{field_name}", code=code, message_key=f"errors.field.{code}", params=params
    )


def _require_manage(holds: bool) -> None:  # noqa: FBT001 - the subject's answer
    if not holds:
        raise PermissionDenied(params={"permission": MANAGE})


# --- reading -----------------------------------------------------------------------------------


async def list_cost_centres(
    session: AsyncSession, *, include_retired: bool = False
) -> list[CostCentre]:
    """The live cost centres, by code; retired ones only when asked (the admin screen)."""
    statement = select(CostCentre).where(CostCentre.deleted_at.is_(None))
    if not include_retired:
        statement = statement.where(CostCentre.is_active)
    return list(await session.scalars(statement.order_by(func.lower(CostCentre.code))))


async def _row(session: AsyncSession, cost_centre_id: uuid.UUID, *, lock: bool) -> CostCentre:
    statement = select(CostCentre).where(
        CostCentre.id == cost_centre_id, CostCentre.deleted_at.is_(None)
    )
    if lock:
        statement = statement.with_for_update()
    row = await session.scalar(statement)
    if row is None:
        raise NotFound(code="cost_centre_not_found")
    return row


async def get_cost_centre(session: AsyncSession, cost_centre_id: uuid.UUID) -> CostCentre:
    """One live cost centre (404 when it is not there)."""
    return await _row(session, cost_centre_id, lock=False)


# --- writing -----------------------------------------------------------------------------------


def _clean(values: Mapping[str, Any], *, creating: bool) -> tuple[dict[str, Any], list[FieldError]]:
    out: dict[str, Any] = {}
    errors: list[FieldError] = []
    if "code" in values or creating:
        code = " ".join(str(values.get("code") or "").split())
        if not 1 <= len(code) <= CODE_MAX:
            errors.append(_error("code", "value_too_long", max=CODE_MAX))
        else:
            out["code"] = code
    if "names" in values or creating:
        raw = values.get("names") or {}
        if not isinstance(raw, Mapping) or set(raw) - set(LANGUAGES):
            errors.append(_error("names", "invalid_value"))
        else:
            names = {k: " ".join(str(v).split()) for k, v in raw.items() if str(v).strip()}
            if not names.get("en"):
                errors.append(_error("names", "required"))
            elif any(len(v) > NAME_MAX for v in names.values()):
                errors.append(_error("names", "value_too_long", max=NAME_MAX))
            else:
                out["names"] = names
    if "owner_id" in values:
        out["owner_id"] = values["owner_id"]
    if "is_active" in values and values["is_active"] is not None:
        out["is_active"] = bool(values["is_active"])
    return out, errors


async def _code_taken(session: AsyncSession, code: str, other_than: uuid.UUID | None) -> bool:
    statement = select(CostCentre.id).where(
        func.lower(CostCentre.code) == code.lower(), CostCentre.deleted_at.is_(None)
    )
    if other_than is not None:
        statement = statement.where(CostCentre.id != other_than)
    return await session.scalar(statement) is not None


async def _owner_problem(session: AsyncSession, owner: uuid.UUID | None) -> str | None:
    if owner is None:
        return None
    # Imported here: identity_access imports organization at start-up.
    from app.modules.identity_access import user_names  # noqa: PLC0415 - see above

    return None if str(owner) in await user_names(session, [str(owner)]) else "unknown_value"


async def _saved(  # noqa: PLR0913 - one save: what, who, the changes, how and where from
    session: AsyncSession,
    by: uuid.UUID | None,
    row: CostCentre,
    changes: list[Change],
    *,
    action: str,
    source: Source,
) -> None:
    if action != "created":
        row.version += 1
    row.updated_by = by
    await session.flush()
    await session.refresh(row)
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=row.id,
        version=row.version,
        kind="created" if action == "created" else "deleted" if action == "deleted" else "updated",
        changes=changes,
        source=source,
    )
    await record_event(
        session,
        CostCentreChanged(
            cost_centre_id=row.id,
            action=action,  # type: ignore[arg-type]  # one of CostCentreChange, by the callers
            changed_fields=sorted({c.field for c in changes}),
        ),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )


def _history(value: Any) -> Any:  # noqa: ANN401 - a JSON-ready value
    return str(value) if isinstance(value, uuid.UUID) else value


async def create_cost_centre(
    session: AsyncSession,
    *,
    holds_manage: bool,
    by: uuid.UUID,
    values: Mapping[str, Any],
    source: Source,
) -> CostCentre:
    """A new cost centre (cost_centres.manage)."""
    _require_manage(holds_manage)
    data, errors = _clean(values, creating=True)
    if not errors and await _code_taken(session, data["code"], None):
        errors.append(_error("code", "cost_centre_code_taken"))
    if problem := await _owner_problem(session, data.get("owner_id")):
        errors.append(_error("owner_id", problem))
    if errors:
        raise ValidationFailed(errors=errors)
    row = CostCentre(
        id=new_id(),
        tenant_id=_tenant(session),
        origin="admin",
        created_by=by,
        **data,
    )
    session.add(row)
    await session.flush()
    changes = [Change(k, None, _history(v)) for k, v in data.items() if v is not None]
    await _saved(session, by, row, changes, action="created", source=source)
    return row


async def update_cost_centre(  # noqa: PLR0913 - the change, its If-Match and its context
    session: AsyncSession,
    cost_centre_id: uuid.UUID,
    *,
    holds_manage: bool,
    by: uuid.UUID,
    values: Mapping[str, Any],
    expected_version: int,
    source: Source,
) -> CostCentre:
    """Rename, recode, set the owner, retire or bring back (If-Match)."""
    _require_manage(holds_manage)
    row = await _row(session, cost_centre_id, lock=True)
    if row.version != expected_version:
        raise await stale_version(
            session, row, expected_version=expected_version, record_type=RECORD_TYPE,
            record_id=row.id,
        )  # fmt: skip
    data, errors = _clean(values, creating=False)
    if "code" in data and await _code_taken(session, data["code"], row.id):
        errors.append(_error("code", "cost_centre_code_taken"))
    changing_owner = "owner_id" in data and data["owner_id"] != row.owner_id
    if changing_owner and (problem := await _owner_problem(session, data["owner_id"])):
        errors.append(_error("owner_id", problem))
    if errors:
        raise ValidationFailed(errors=errors)
    changes = [
        Change(k, _history(getattr(row, k)), _history(v))
        for k, v in data.items()
        if getattr(row, k) != v
    ]
    if not changes:
        return row
    for name, value in data.items():
        setattr(row, name, value)
    await _saved(session, by, row, changes, action="updated", source=source)
    return row


async def delete_cost_centre(  # noqa: PLR0913 - the removal, its If-Match and its context
    session: AsyncSession,
    cost_centre_id: uuid.UUID,
    *,
    holds_manage: bool,
    by: uuid.UUID,
    expected_version: int,
    in_use: int,
    source: Source,
) -> None:
    """Remove one no record uses (`in_use`, counted through the users' ports); else retire it."""
    _require_manage(holds_manage)
    row = await _row(session, cost_centre_id, lock=True)
    if row.version != expected_version:
        raise Conflict(code="version_conflict", params={"current_version": row.version})
    if in_use:
        raise Conflict(code="cost_centre_in_use", params={"count": in_use})
    row.deleted_at = datetime.now(UTC)
    await _saved(
        session, by, row, [Change("deleted", old=False, new=True)], action="deleted", source=source
    )


# --- usage: modules whose records name cost centres say how many do (rule e) --------------------

UsageCounter = Callable[[AsyncSession, uuid.UUID], Awaitable[int]]
_USAGE: list[UsageCounter] = []


def register_cost_centre_usage(counter: UsageCounter) -> None:
    """Called once at import by a module whose records name cost centres (assets, work_items)."""
    if counter not in _USAGE:
        _USAGE.append(counter)


async def usage_of(session: AsyncSession, cost_centre_id: uuid.UUID) -> int:
    """How many live records of every module name this cost centre."""
    return sum([await counter(session, cost_centre_id) for counter in _USAGE])


# --- the port (rule e) --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CostCentreRef:
    """A cost centre as another module shows it: its code, names and owner (None when gone)."""

    id: uuid.UUID
    code: str | None = None
    names: Mapping[str, str] | None = None
    owner_id: uuid.UUID | None = None
    active: bool = False
    gone: bool = False


async def cost_centre_refs(
    session: AsyncSession, ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, CostCentreRef]:
    """{id: the cost centre} for every ID asked, any number (a removed one is `gone`)."""
    wanted = list(dict.fromkeys(ids))
    found: dict[uuid.UUID, CostCentreRef] = {}
    for start in range(0, len(wanted), PORT_BATCH):
        for row in await session.scalars(
            select(CostCentre).where(
                CostCentre.id.in_(wanted[start : start + PORT_BATCH]),
                CostCentre.deleted_at.is_(None),
            )
        ):
            found[row.id] = CostCentreRef(
                id=row.id,
                code=row.code,
                names=dict(row.names or {}),
                owner_id=row.owner_id,
                active=row.is_active,
            )
    return {i: found.get(i, CostCentreRef(i, gone=True)) for i in wanted}


async def cost_centre_problem(
    session: AsyncSession, cost_centre_id: uuid.UUID, *, current: uuid.UUID | None = None
) -> str | None:
    """Why a record may not name this cost centre (a code), or None.

    The record's current one may stay even when retired; a new one must be live and active.
    Codes: unknown_value, cost_centre_inactive.
    """
    ref = (await cost_centre_refs(session, [cost_centre_id]))[cost_centre_id]
    if ref.gone:
        return "unknown_value"
    if not ref.active and cost_centre_id != current:
        return "cost_centre_inactive"
    return None


async def find_cost_centre(session: AsyncSession, text: str) -> CostCentre | None:
    """A live cost centre by its code, or by its English name (imports), case aside."""
    wanted = " ".join(text.split()).lower()
    if not wanted:
        return None
    by_code = await session.scalar(
        select(CostCentre).where(
            func.lower(CostCentre.code) == wanted, CostCentre.deleted_at.is_(None)
        )
    )
    if by_code is not None:
        return by_code
    rows = await session.scalars(
        select(CostCentre).where(
            func.lower(CostCentre.names["en"].astext) == wanted, CostCentre.deleted_at.is_(None)
        )
    )
    matches = list(rows)
    return matches[0] if len(matches) == 1 else None  # an ambiguous name names none


async def cost_centre_report_names(
    session: AsyncSession, values: Sequence[str], language: str, field: str
) -> Mapping[str, str]:
    """Report files name a cost centre ID by its code and name (`register_names`)."""
    del field
    ids = []
    for value in values:
        try:
            ids.append(uuid.UUID(value))
        except ValueError:
            continue
    refs = await cost_centre_refs(session, ids)
    return {
        str(i): f"{r.code} {(r.names or {}).get(language) or (r.names or {}).get('en', '')}".strip()
        for i, r in refs.items()
        if not r.gone
    }
