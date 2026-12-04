"""When tenant admins are told about a limit or the licence ending (REQ-ADM-110). Pure.

- A counted limit at 90 % use (9 of 10 technicians); unlimited and uncounted limits never.
- The licence ending 30, 7 and 1 days ahead, while it is active (grace has its own warning).

Each notice is claimed once through `processed_events` under a deterministic key, so hourly runs
and retries never repeat it. Keys (lane B's review of #699's notice half):

- limit: tenant + limit + the limit's value + the term (starts, ends) + the UTC month + 90. A
  raised limit or a new or renewed term re-arms it at once; while use stays at 90 % or more,
  admins are told at most once a month.
- expiry: tenant + the term + the step (30, 7 or 1): each step once per term.

The honest guarantee: claims live as long as `processed_events_retention_days` (30 by default,
7 at least). With retention below 31 days a month's limit claim can be pruned mid-month, and the
notice then repeats about once per retention period while use stays at 90 % or more. The banner
(REQ-ADM-110, packages/ui) shows the ongoing state in between.
"""

import math
import uuid
from datetime import datetime

from app.modules.licensing.domain.entitlement import Term

WARN_AT_PERCENT = 90
EXPIRY_STEPS = (1, 7, 30)  # nearest first: the step a day count falls in
LIMIT_CLAIM = "licensing__limit_warning"  # processed_events consumer names
EXPIRY_CLAIM = "licensing__expiry_warning"
_DAY_SECONDS = 86_400


def limit_due(used: int | None, limit: int | None) -> bool:
    """At 90 % use or more of a counted, finite, non-zero limit."""
    if used is None or limit is None or limit <= 0:
        return False
    return used >= math.ceil(limit * WARN_AT_PERCENT / 100)


def expiry_step(term: Term | None, now: datetime) -> tuple[int, int] | None:
    """(whole days left, the step they fall in) when the term ends within 30 days, else None."""
    if term is None or term.expires_at is None:
        return None
    seconds = (term.expires_at - now).total_seconds()
    if seconds < 0:
        return None
    days = math.ceil(seconds / _DAY_SECONDS)
    step = next((s for s in EXPIRY_STEPS if days <= s), None)
    return None if step is None else (days, step)


def _term_part(term: Term | None) -> str:
    if term is None:
        return "none"
    ends = term.expires_at.isoformat() if term.expires_at else "open"
    return f"{term.starts_at.isoformat()}~{ends}"


def limit_claim_key(
    tenant_id: uuid.UUID, limit_key: str, limit: int, term: Term | None, now: datetime
) -> uuid.UUID:
    """One key per tenant, limit, limit value, term and UTC month (see the module docstring)."""
    month = f"{now:%Y%m}"  # callers pass UTC
    name = (
        f"supportx:{LIMIT_CLAIM}:{tenant_id}:{limit_key}:{limit}:{_term_part(term)}"
        f":{month}:{WARN_AT_PERCENT}"
    )
    return uuid.uuid5(uuid.NAMESPACE_URL, name)


def expiry_claim_key(tenant_id: uuid.UUID, term: Term, step: int) -> uuid.UUID:
    """One key per tenant, term and step."""
    name = f"supportx:{EXPIRY_CLAIM}:{tenant_id}:{_term_part(term)}:{step}"
    return uuid.uuid5(uuid.NAMESPACE_URL, name)
