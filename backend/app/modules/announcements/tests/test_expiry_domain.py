"""The window-ended sweep's horizon and mapping (WP-062b; lane B's condition 3). Pure."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import Settings
from app.modules.announcements.events import AnnouncementWindowEnded
from app.modules.announcements.service import expiry
from app.modules.announcements.service.notifications import ENDED, SOURCE
from app.shared.events import Actor, EventEnvelope


@pytest.mark.parametrize("hours", [1, 2, 12, 24, 25, 72, 720])
def test_the_look_back_always_stays_under_the_outbox_retention(hours: int) -> None:
    """A re-run is a no-op only while the outbox still holds the first row: so look back less."""
    settings = Settings.model_construct(outbox_retention_hours=hours)
    back = expiry.look_back(settings)
    assert back < timedelta(hours=hours)
    assert back <= expiry.LOOK_BACK
    assert back >= timedelta(seconds=expiry.EVERY_SECONDS)  # still covers the gap between runs


def test_the_default_retention_gives_a_day() -> None:
    assert expiry.look_back(Settings.model_construct(outbox_retention_hours=72)) == timedelta(
        hours=24
    )


def test_a_window_that_ran_out_tells_the_followers_it_ended() -> None:
    envelope = EventEnvelope(
        event_id=uuid.uuid4(),
        event_type=AnnouncementWindowEnded.event_type,
        schema_version=1,
        tenant_id=uuid.uuid4(),
        actor=Actor.system("announcements"),
        occurred_at=datetime.now(UTC),
        aggregate_type="announcement",
        aggregate_id=str(uuid.uuid4()),
        payload={"announcement_id": str(uuid.uuid4()), "publish_until": "2026-12-16T09:00:00Z"},
    )
    assert AnnouncementWindowEnded.event_type in SOURCE.event_types
    assert SOURCE.events_for(envelope) == (ENDED,)
