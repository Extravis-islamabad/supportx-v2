"""`stable_event_id` (lane B's conditions on WP-062b): v7-shaped, deterministic, per tenant."""

import uuid
from datetime import UTC, datetime, timedelta

from app.shared.events import stable_event_id

T1, T2 = uuid.uuid4(), uuid.uuid4()
AT = datetime(2026, 12, 16, 9, 30, tzinfo=UTC)


def test_the_same_fact_in_the_same_tenant_always_gets_the_same_id() -> None:
    assert stable_event_id(T1, "announcement:x:1", AT) == stable_event_id(
        T1, "announcement:x:1", AT
    )


def test_another_tenant_or_key_never_collides() -> None:
    first = stable_event_id(T1, "announcement:x:1", AT)
    assert stable_event_id(T2, "announcement:x:1", AT) != first  # a conflict there would vanish
    assert stable_event_id(T1, "announcement:x:2", AT) != first


def test_it_is_a_uuid7_that_sorts_at_its_business_time() -> None:
    made = stable_event_id(T1, "k", AT)
    assert made.version == 7
    assert made.variant == uuid.RFC_4122
    assert made.int >> 80 == int(AT.timestamp() * 1000)  # the timestamp bits are `at`
    later = stable_event_id(T1, "a", AT + timedelta(milliseconds=1))
    assert later > made  # the relay drains in ID order: business time first
