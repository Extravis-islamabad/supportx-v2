"""B3-3's receive-only realtime: IDs and version only, and only on the receiving path."""

import asyncio
import uuid
from typing import Any

from app.modules.procurement.service import realtime


class _Actor:
    type = "user"
    id = "a0000000-0000-7000-8000-000000000001"


class _Envelope:
    def __init__(self, status: str) -> None:
        self.tenant_id = uuid.uuid4()
        self.payload: dict[str, Any] = {
            "purchase_order_id": str(uuid.uuid4()),
            "status": status,
            "changed_fields": ["line.received_quantity", "status"],
        }
        self.aggregate_version = 7
        self.actor = _Actor()


def _receivable(status: str) -> list[Any]:
    changed = realtime._order_changed  # noqa: SLF001 - the route under test
    effects = asyncio.run(changed(_Envelope(status), None))  # type: ignore[arg-type]  # a minimal envelope
    return [p for p in effects.publications if p.type == realtime.RECEIVABLE_CHANGED]


def test_only_the_receiving_path_reaches_receive_only_screens() -> None:
    assert _receivable("ordered")
    assert _receivable("partly_received")
    assert _receivable("received")  # it leaves the list
    assert not _receivable("draft")
    assert not _receivable("pending_approval")


def test_receive_only_publications_carry_ids_and_version_never_field_names() -> None:
    found = _receivable("partly_received")
    for publication in found:
        assert publication.fields == ()
        assert len(publication.ids) <= 1  # the order's ID, or none (the list's bare signal)
    # The record channel carries the order's version; list messages never carry one.
    assert [p.version for p in found if p.channel.kind != "queue"] == [7]
