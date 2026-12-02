"""Advance reminders and the digest, pure rules (REQ-KB-036; WP-060 S4)."""

import uuid
from datetime import date, timedelta

import pytest

from app.modules.knowledge.domain.reminders import (
    DIGEST_OVER,
    Due,
    ReminderKind,
    in_window,
    plan,
    wants_digest,
    window,
)
from app.modules.knowledge.service.reminders import DIGEST_OWNER_DAYS, digest_key, digest_owned_by

TODAY = date(2026, 12, 2)


@pytest.mark.parametrize("kind", list(ReminderKind))
def test_the_window_is_the_next_14_days_after_today(kind: ReminderKind) -> None:
    assert window(kind, TODAY) == (TODAY, TODAY + timedelta(days=14))
    assert in_window(kind, TODAY + timedelta(days=14), TODAY)  # AC1: 14 days before
    assert in_window(kind, TODAY + timedelta(days=1), TODAY)  # set late: still reminded ahead


@pytest.mark.parametrize("kind", list(ReminderKind))
def test_dates_outside_the_window_are_never_reminded(kind: ReminderKind) -> None:
    assert not in_window(kind, TODAY + timedelta(days=15), TODAY)  # not yet
    assert not in_window(kind, TODAY, TODAY)  # the day itself: review_due's (or expired)
    assert not in_window(kind, TODAY - timedelta(days=3), TODAY)  # missed: never sent late
    assert not in_window(kind, None, TODAY)


def test_the_digest_starts_above_five() -> None:
    assert DIGEST_OVER == 5
    assert not wants_digest(5)
    assert wants_digest(6)


def _dues(owner: uuid.UUID, count: int, kind: ReminderKind = ReminderKind.REVIEW_SOON) -> list[Due]:
    return [Due(uuid.uuid4(), owner, kind, TODAY + timedelta(days=7)) for _ in range(count)]


def test_up_to_five_go_singly_and_twenty_become_one_digest() -> None:
    few, many = uuid.uuid4(), uuid.uuid4()
    decided = plan(
        _dues(few, 5) + _dues(many, 15) + _dues(many, 5, ReminderKind.EXPIRY_SOON),
        {},
    )
    assert len(decided.singles) == 5
    assert {d.owner_id for d in decided.singles} == {few}
    assert decided.digests == {
        many: {ReminderKind.REVIEW_SOON: 15, ReminderKind.EXPIRY_SOON: 5},
    }


def test_earlier_runs_of_the_day_count_toward_the_digest() -> None:
    owner = uuid.uuid4()
    decided = plan(
        _dues(owner, 2, ReminderKind.EXPIRY_SOON), {owner: {ReminderKind.REVIEW_SOON: 4}}
    )
    assert decided.singles == ()
    assert decided.digests == {
        owner: {ReminderKind.REVIEW_SOON: 4, ReminderKind.EXPIRY_SOON: 2},
    }
    alone = plan(_dues(owner, 1), {owner: {ReminderKind.REVIEW_SOON: 4}})
    assert len(alone.singles) == 1  # 5 in the day: not above the threshold
    assert alone.digests == {}


def test_only_the_owner_owns_their_digest() -> None:
    tenant, owner, other = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    key = digest_key(tenant, owner, TODAY - timedelta(days=3))
    assert digest_owned_by(key, tenant, owner, TODAY)
    assert not digest_owned_by(key, tenant, other, TODAY)  # another person: as unknown
    assert not digest_owned_by(key, uuid.uuid4(), owner, TODAY)  # another tenant
    assert not digest_owned_by(uuid.uuid4(), tenant, owner, TODAY)  # an unknown ID
    old = digest_key(tenant, owner, TODAY - timedelta(days=DIGEST_OWNER_DAYS + 1))
    assert not digest_owned_by(old, tenant, owner, TODAY)
