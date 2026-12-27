"""The software catalogue stays live (WP-065 L1, rule 5c). No I/O: the module's public routes.

A title or catalogue change reaches the tenant channel every software screen follows, with the
title's ID and changed field names only, never a cost.
"""

import asyncio
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast

from app.modules.assets.service import realtime
from app.shared.events import Actor, EventEnvelope
from app.shared.realtime import broadcast

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.shared.realtime import RealtimeEffects

TENANT = uuid.uuid4()
SESSION = cast("AsyncSession", None)


def _run(event_type: str, payload: dict[str, Any]) -> "RealtimeEffects":
    [route] = [r for r in realtime.ROUTES if event_type in r.event_types]
    envelope = EventEnvelope(
        event_id=uuid.uuid4(),
        event_type=event_type,
        schema_version=1,
        tenant_id=TENANT,
        actor=Actor.system("test"),
        occurred_at=datetime.now(UTC),
        aggregate_type="software_title",
        aggregate_id=str(uuid.uuid4()),
        aggregate_version=3,
        payload=payload,
    )

    async def call() -> "RealtimeEffects":
        return await route.route(envelope, SESSION)

    return asyncio.run(call())


def test_a_title_change_reaches_the_tenant_channel_with_its_id_and_fields_only() -> None:
    title = uuid.uuid4()
    effects = _run(
        "assets.software_title.changed",
        {"title_id": str(title), "change": "updated", "changed_fields": ["name", "cost"]},
    )
    [one] = effects.publications
    assert one.channel == broadcast(TENANT)
    assert (one.type, one.ids, one.fields, one.version) == (
        realtime.SOFTWARE_CHANGED,
        (str(title),),
        ("name", "cost"),  # the field's name, never its value
        3,
    )


def test_a_manufacturer_category_or_type_change_refreshes_the_same_screens() -> None:
    effects = _run("assets.software_catalogue.changed", {"kind": "manufacturer"})
    [one] = effects.publications
    assert (one.channel, one.type, one.ids) == (broadcast(TENANT), realtime.SOFTWARE_CHANGED, ())


def test_a_licence_change_names_the_licence_and_never_a_key_or_its_cost() -> None:
    """WP-065 L2: licences follow the same software channel (rule 5c)."""
    licence, title = uuid.uuid4(), uuid.uuid4()
    effects = _run(
        "assets.software_licence.changed",
        {
            "licence_id": str(licence),
            "title_id": str(title),
            "change": "updated",
            "changed_fields": ["key_count", "purchase_cost"],
        },
    )
    [one] = effects.publications
    assert (one.channel, one.type, one.ids) == (
        broadcast(TENANT),
        realtime.SOFTWARE_CHANGED,
        (str(licence),),
    )
    assert one.fields == ("key_count", "purchase_cost")  # names only, never values
