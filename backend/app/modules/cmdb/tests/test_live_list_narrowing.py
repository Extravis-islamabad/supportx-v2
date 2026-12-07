"""The CI list's live channels and fine-grained access (REQ-CMDB-029 AC2; ADR-053 §3). No I/O.

A person narrowed by a rule follows only the list's ID-free signal channel and refetches
through the API, which applies the rules; they may not join a channel that names CIs.
"""

import uuid
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Any

from app.modules.cmdb.service.realtime import LIST
from app.modules.identity_access import Subject
from app.shared.realtime import Channel, ChannelRequest

TENANT = uuid.uuid4()
GROUP = uuid.uuid4()
VIEW = "cmdb.view"


@dataclass(frozen=True)
class G:
    """A grant as the live list reads it: its scope and attribute condition."""

    scope: str
    condition: Any = None  # Any: a filter DSL tree or None, as identity_access's Grant


def _subject(*grants: G, narrowed_as: str | None = None) -> Subject:
    held: dict[str, Any] = {VIEW: tuple(grants)} if grants else {}  # Any: G stands in for Grant
    plain = Subject(
        tenant_id=TENANT,
        user_id=uuid.uuid4(),
        role_keys=frozenset({"technician"}),
        is_tenant_admin=False,
        grants=MappingProxyType(held),
        group_ids=frozenset({GROUP}),
    )
    if narrowed_as is None:
        return plain
    return replace(plain, resource_access=MappingProxyType({narrowed_as: ()}))


def names(subject: Subject) -> list[str]:
    return [c.name for c in LIST.channels_for(subject, TENANT)]


def _asked(subject: Subject, channel: Channel) -> ChannelRequest:
    no_session: Any = None  # a list's authorize reads no session (it compares channel names)
    return ChannelRequest(
        channel=channel, tenant_id=TENANT, user_id=subject.user_id, subject=subject,
        session=no_session,
    )  # fmt: skip


def test_plain_scopes_follow_their_audiences_and_an_asset_rule_changes_nothing() -> None:
    assert names(_subject(G("all"))) == [f"t:{TENANT}:queue:cmdb"]
    assert names(_subject(G("group"))) == [f"t:{TENANT}:queue:cmdb.group.{GROUP}"]
    assert names(_subject(G("all"), narrowed_as="asset")) == [f"t:{TENANT}:queue:cmdb"]


def test_a_narrowed_person_follows_only_the_signal_or_nothing_without_the_right() -> None:
    for scope in ("all", "group", "own"):
        assert names(_subject(G(scope), narrowed_as="ci")) == [f"t:{TENANT}:queue:cmdb.signal"]
    assert names(_subject(narrowed_as="ci")) == []


async def test_a_narrowed_person_may_not_join_a_channel_that_names_cis() -> None:
    narrowed = _subject(G("all"), narrowed_as="ci")
    for channel in LIST.channels_for(_subject(G("all")), TENANT):
        assert await LIST.authorize(_asked(narrowed, channel)) is None
    signal = LIST.channels_for(narrowed, TENANT)[0]
    assert await LIST.authorize(_asked(narrowed, signal)) is not None
