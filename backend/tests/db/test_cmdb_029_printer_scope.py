"""REQ-CMDB-029's acceptance journey on assets: a technician limited to printers (ADR-053).

AC1: only printers in the list, the list's search, both asset pickers (the incident form's) and
the report source. AC2: no live event about a laptop: the list channels they may follow name
no asset, and every channel a laptop change names is one they may not join. AC3: their access
page lists the rule. AC4: the hidden laptop answers "not found", never "forbidden".

Global search is not built yet (no search module); see docs/PROGRESS.md (WP-053).
"""

import json
import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import select

from app.core.tenancy import TenantContext
from app.modules.assets.service.realtime import CHANNELS, LIST, ROUTES
from app.shared.events import EventEnvelope
from app.shared.realtime import ChannelRequest, record
from app.shared.reporting import ports as reporting
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_assets_api import _add as add_asset
from tests.db.test_assets_api import _product
from tests.db.test_incidents_api import Org, World, problem
from tests.db.test_knowledge_api import _match
from tests.db.test_resource_access import _edition, _holding, _rule

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixture, re-used


@dataclass(frozen=True)
class Pair:
    """A printer and a laptop, found by the same search text."""

    tag: str
    printer_id: str
    laptop: dict[str, Any]
    printer_types: list[str]

    @property
    def laptop_id(self) -> str:
        return str(self.laptop["id"])


async def _pair(world: World, org: Org) -> Pair:
    tag = uuid.uuid4().hex[:8]
    made: dict[str, dict[str, Any]] = {}
    for kind, name in (("printer", "Floor printer"), ("laptop", "Finance laptop")):
        product = await _product(world, org, kind, f"{kind} model {tag}")
        added = await add_asset(world, org, {"name": f"{name} {tag}", "product_id": product})
        assert added.status_code == 201, added.text
        made[kind] = dict(added.json())
    types = (await world.call("GET", "/assets/product-types", org, org.admin)).json()
    printers = [t["id"] for t in types if t["api_name"] == "printer"]
    return Pair(tag, str(made["printer"]["id"]), made["laptop"], printers)


async def _finds_only_printers(world: World, org: Org, me: uuid.UUID, pair: Pair) -> None:
    """AC1: the list (and its search), both pickers and the report source."""
    listed = await world.call("GET", "/assets", org, me, params={"search": pair.tag})
    assert listed.status_code == 200, listed.text
    assert {r["id"] for r in listed.json()["items"]} == {pair.printer_id}
    for path in ("/assets/picker", "/assets/picker/search"):
        picked = await world.call("GET", path, org, me, params={"q": pair.tag})
        assert picked.status_code == 200, picked.text
        body = picked.json()
        # /assets/picker pages its items; /assets/picker/search answers a plain list.
        found = {r["id"] for r in (body["items"] if isinstance(body, dict) else body)}
        assert pair.printer_id in found, path
        assert pair.laptop_id not in found, path
    subject = await world.app.state.policy.subject(org.tenant, me)
    provider = reporting._PROVIDERS["asset"]  # noqa: SLF001 - the registered source
    async with world.app.state.db.tenant_session(TenantContext(org.tenant, me)) as session:
        source = await provider.source(session, subject)
        rows = source.rows.subquery()
        ids = {str(i) for i in (await session.scalars(select(rows.c.id))).all()}
    assert pair.printer_id in ids
    assert pair.laptop_id not in ids


async def _hears_nothing_of_the_laptop(world: World, org: Org, me: uuid.UUID, pair: Pair) -> None:
    """AC2: a laptop change reaches no channel the technician follows or may join."""
    subject = await world.app.state.policy.subject(org.tenant, me)
    followed = {c.name for c in LIST.channels_for(subject, org.tenant)}
    assert followed == {f"t:{org.tenant}:queue:assets.signal"}
    changed = await world.call(
        "PATCH", f"/assets/{pair.laptop_id}", org, org.admin, json={"location": "Finance floor"},
        headers=_match(pair.laptop["version"]),
    )  # fmt: skip
    assert changed.status_code == 200, changed.text
    envelopes = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'assets.asset.changed' AND aggregate_id = $2"
        " ORDER BY id DESC LIMIT 1",
        org.tenant,
        pair.laptop_id,
    )
    assert envelopes, "the laptop's change is on the outbox"
    envelope = EventEnvelope.model_validate(json.loads(envelopes[0]["envelope"]))
    route = next(r for r in ROUTES if envelope.event_type in r.event_types)
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        effects = await route.route(envelope, session)
    naming = {p.channel.name for p in effects.publications if pair.laptop_id in p.ids}
    assert f"t:{org.tenant}:asset:{pair.laptop_id}" in naming  # announced to those who may see it
    assert not naming & followed
    assert all(p.ids == () for p in effects.publications if p.channel.name in followed)
    # The laptop's own channel refuses them; the printer's admits them.
    spec = next(c for c in CHANNELS if c.kind == "asset")
    async with world.app.state.db.tenant_session(TenantContext(org.tenant, me)) as session:
        for asset_id, admitted in ((pair.laptop_id, False), (pair.printer_id, True)):
            asked = ChannelRequest(
                channel=record(org.tenant, "asset", uuid.UUID(asset_id)),
                tenant_id=org.tenant, user_id=me, subject=subject, session=session,
            )  # fmt: skip
            assert (await spec.authorize(asked) is not None) is admitted, asset_id


async def test_a_printer_only_technician_sees_hears_and_finds_only_printers(world: World) -> None:
    a = world.a
    await _edition(world, a, "enterprise")
    pair = await _pair(world, a)
    async with _holding(world, a, a.requester, [("assets.view", "all")]) as narrowed:
        made = await _rule(world, a, narrowed, "asset", {"product_type_ids": pair.printer_types})
        assert made.status_code == 201, made.text
        me = a.requester
        await _finds_only_printers(world, a, me, pair)
        # AC4: the hidden laptop is "not found", its history too.
        hidden = await world.call("GET", f"/assets/{pair.laptop_id}", a, me)
        assert problem(hidden) == (404, "asset_not_found")
        history = await world.call("GET", f"/assets/{pair.laptop_id}/history", a, me)
        assert history.status_code == 404, history.text
        # AC3: the person's access page lists the rule that applies to them.
        own = await world.call("GET", f"/people/{me}/access-rules", a, me)
        assert own.status_code == 200, own.text
        assert own.json()["narrowed"]["asset"]["rules"] == [
            {"product_type_ids": pair.printer_types}
        ]
        await _hears_nothing_of_the_laptop(world, a, me, pair)
