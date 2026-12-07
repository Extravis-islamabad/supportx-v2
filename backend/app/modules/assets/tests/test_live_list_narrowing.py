"""The asset list's live channels and fine-grained access (REQ-CMDB-029 AC2; ADR-053 §3). No I/O.

A person narrowed by a rule (a printer-only technician) must receive no live event about a
laptop: the list's audiences (all, site, group, own) know nothing of the rules, so a narrowed
person follows only the list's ID-free signal channel and refetches through the API.
"""

import uuid
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Any

from app.modules.assets.service.realtime import LIST, ROUTES
from app.modules.identity_access import Subject
from app.shared.events import EventEnvelope
from app.shared.realtime import Channel, ChannelRequest, Publication

TENANT = uuid.uuid4()
SITE = uuid.uuid4()
VIEW = "assets.view"


@dataclass(frozen=True)
class G:
    """A grant as the live list reads it: its scope and attribute condition."""

    scope: str
    condition: Any = None  # Any: a filter DSL tree or None, as identity_access's Grant


def _subject(*grants: G, narrowed: bool = False) -> Subject:
    held: dict[str, Any] = {VIEW: tuple(grants)} if grants else {}  # Any: G stands in for Grant
    plain = Subject(
        tenant_id=TENANT,
        user_id=uuid.uuid4(),
        role_keys=frozenset({"technician"}),
        is_tenant_admin=False,
        grants=MappingProxyType(held),
        site_ids=frozenset({SITE}),
    )
    # The compile names a resource only when a rule of the person's roles narrows it.
    return replace(plain, resource_access=MappingProxyType({"asset": ()})) if narrowed else plain


def _asked(subject: Subject, channel: Channel) -> ChannelRequest:
    # Any: a list's authorize reads no session (it only compares channel names).
    no_session: Any = None
    return ChannelRequest(
        channel=channel, tenant_id=TENANT, user_id=subject.user_id, subject=subject,
        session=no_session,
    )  # fmt: skip


def _envelope(event_type: str, payload: dict[str, Any]) -> EventEnvelope:
    return EventEnvelope.model_validate(
        {
            "event_id": str(uuid.uuid4()),
            "event_type": event_type,
            "schema_version": 1,
            "tenant_id": str(TENANT),
            "aggregate_type": "asset",
            "aggregate_id": str(uuid.uuid4()),
            "aggregate_version": 2,
            "occurred_at": "2026-12-04T10:00:00Z",
            "actor": {"type": "user", "id": str(uuid.uuid4())},
            "payload": payload,
        }
    )


async def _published(envelope: EventEnvelope) -> list[Publication]:
    route = next(r for r in ROUTES if envelope.event_type in r.event_types)
    no_session: Any = None  # these routes read no session
    return list((await route.route(envelope, no_session)).publications)


def names(subject: Subject) -> list[str]:
    return [c.name for c in LIST.channels_for(subject, TENANT)]


def test_a_plain_scope_follows_its_audiences() -> None:
    assert names(_subject(G("all"))) == [f"t:{TENANT}:queue:assets"]
    assert names(_subject(G("site"))) == [f"t:{TENANT}:queue:assets.site.{SITE}"]


def test_a_narrowed_person_follows_only_the_id_free_signal() -> None:
    for scope in ("all", "site", "own"):
        assert names(_subject(G(scope), narrowed=True)) == [f"t:{TENANT}:queue:assets.signal"]


def test_a_narrowed_person_without_the_permission_follows_nothing() -> None:
    assert names(_subject(narrowed=True)) == []


def test_another_resources_rule_leaves_the_asset_list_alone() -> None:
    plain = _subject(G("all"))
    ci_only = replace(plain, resource_access=MappingProxyType({"ci": ()}))
    assert names(ci_only) == [f"t:{TENANT}:queue:assets"]


async def test_a_narrowed_person_may_not_join_the_list_channel_that_names_records() -> None:
    narrowed = _subject(G("all"), narrowed=True)
    for channel in LIST.channels_for(_subject(G("all")), TENANT):
        assert await LIST.authorize(_asked(narrowed, channel)) is None
    signal = LIST.channels_for(narrowed, TENANT)[0]
    assert await LIST.authorize(_asked(narrowed, signal)) is not None


async def test_an_asset_change_names_the_asset_on_the_list_and_never_on_the_signal() -> None:
    asset = uuid.uuid4()
    sent = await _published(
        _envelope(
            "assets.asset.changed",
            {"asset_id": str(asset), "site_id": str(SITE), "changed_fields": ["name"]},
        )
    )
    signal = [p for p in sent if p.channel.name.endswith(".signal")]
    assert len(signal) == 1
    assert signal[0].ids == ()
    named = {p.channel.name for p in sent if str(asset) in p.ids}
    assert f"t:{TENANT}:queue:assets.signal" not in named


async def test_a_booking_never_names_its_asset_on_the_tenant_channel() -> None:
    asset, booking = uuid.uuid4(), uuid.uuid4()
    sent = await _published(
        _envelope(
            "assets.booking.changed",
            {"booking_id": str(booking), "asset_id": str(asset), "borrower_id": str(uuid.uuid4())},
        )
    )
    tenant_wide = [p for p in sent if p.channel.name == f"t:{TENANT}:broadcast"]
    assert [p.ids for p in tenant_wide] == [(str(booking),)]
    # Only the asset's own channel (joined through the scope and the rules) names it.
    assert {p.channel.name for p in sent if str(asset) in p.ids} == {f"t:{TENANT}:asset:{asset}"}
