"""When licence warnings are due and how they are claimed once (REQ-ADM-110). No I/O.

Lane B's review: a new month, a raised limit or a renewed term each give a new limit key; the
same month gives the same key. Expiry is keyed by term and step.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.modules.licensing.domain.entitlement import Term
from app.modules.licensing.domain.warnings import (
    expiry_claim_key,
    expiry_step,
    limit_claim_key,
    limit_due,
)

TENANT = uuid.UUID("01900000-0000-7000-8000-000000000001")
TERM = Term(starts_at=datetime(2026, 1, 1, tzinfo=UTC), expires_at=datetime(2027, 1, 1, tzinfo=UTC))
RENEWED = Term(
    starts_at=datetime(2026, 1, 1, tzinfo=UTC), expires_at=datetime(2028, 1, 1, tzinfo=UTC)
)


@pytest.mark.parametrize(
    ("used", "limit", "due"),
    [
        (9, 10, True),  # AC1: 9 of 10 technicians
        (8, 10, False),
        (10, 10, True),
        (12, 10, True),  # over (limits lowered): still told
        (89, 100, False),
        (90, 100, True),
        (5, None, False),  # unlimited
        (None, 10, False),  # not counted
        (0, 0, False),  # a zero limit is "not in the plan", never a warning
    ],
)
def test_req_adm_110_due_at_90_percent(used: int | None, limit: int | None, due: bool) -> None:
    assert limit_due(used, limit) is due


def test_limit_key_same_month_same_key_and_each_change_a_new_one() -> None:
    first = datetime(2026, 12, 2, 9, tzinfo=UTC)
    key = limit_claim_key(TENANT, "technicians", 10, TERM, first)
    # Every run and retry of the month shares the key.
    assert limit_claim_key(TENANT, "technicians", 10, TERM, first + timedelta(days=20)) == key
    changed = {
        limit_claim_key(TENANT, "technicians", 10, TERM, datetime(2027, 1, 1, tzinfo=UTC)),
        limit_claim_key(TENANT, "technicians", 20, TERM, first),  # a raised limit
        limit_claim_key(TENANT, "technicians", 10, RENEWED, first),  # a renewed term
        limit_claim_key(TENANT, "assets", 10, TERM, first),  # another limit
        limit_claim_key(uuid.uuid4(), "technicians", 10, TERM, first),  # another tenant
    }
    assert key not in changed
    assert len(changed) == 5


def test_expiry_steps_30_7_1_and_not_before_or_after() -> None:
    ends = TERM.expires_at
    assert ends is not None
    assert expiry_step(TERM, ends - timedelta(days=31)) is None
    assert expiry_step(TERM, ends - timedelta(days=30)) == (30, 30)
    assert expiry_step(TERM, ends - timedelta(days=8)) == (8, 30)
    assert expiry_step(TERM, ends - timedelta(days=7)) == (7, 7)
    assert expiry_step(TERM, ends - timedelta(hours=5)) == (1, 1)
    assert expiry_step(TERM, ends + timedelta(hours=1)) is None  # ended: grace says so
    assert expiry_step(Term(starts_at=TERM.starts_at), ends) is None  # no end date


def test_expiry_key_per_term_and_step() -> None:
    key = expiry_claim_key(TENANT, TERM, 30)
    assert expiry_claim_key(TENANT, TERM, 30) == key
    assert len({key, expiry_claim_key(TENANT, TERM, 7), expiry_claim_key(TENANT, RENEWED, 30)}) == 3
