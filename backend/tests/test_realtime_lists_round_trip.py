"""Every live list's channels lead back to the spec that hands them out. Pure, no I/O.

`/realtime/lists/{name}` answers with `spec.channels_for(...)`; `/realtime/subscription-token`
finds the deciding spec again through `Channel.parse(...)` and `registry.spec_for`. When the two
disagree, every subscription is refused and the list never updates live (rule c). #769's run log
was such a case (`automation_runs.incident`, cut at the "." to `automation_runs`); this covers
every module's lists, so it can't happen again.
"""

import dataclasses
import uuid
from collections.abc import Iterator, Mapping
from typing import Any

from app.core.modules import discover_modules
from app.modules.identity_access import Subject
from app.shared.realtime import Channel, RealtimeRegistry
from app.shared.realtime.channels import QUEUE

TENANT = uuid.uuid4()


class _Everything(Mapping[str, Any]):
    """Grants answering yes to every permission at `all` scope, so every list answers."""

    def __init__(self, grant: Any) -> None:  # noqa: ANN401 - identity_access's Grant, from a parsed subject
        self.grant = grant

    def __getitem__(self, key: str) -> tuple[Any, ...]:
        return (self.grant,)

    def __contains__(self, key: object) -> bool:
        return True

    def __iter__(self) -> Iterator[str]:
        return iter(())

    def __len__(self) -> int:
        return 0


def _everyone() -> Subject:
    """Holds every permission, in a site and a group, so lists sliced by either answer too."""
    one = Subject.from_dict(
        {
            "tenant_id": str(TENANT),
            "user_id": str(uuid.uuid4()),
            "role_keys": [],
            "is_tenant_admin": True,
            "grants": {"x": [{"scope": "all", "condition": None}]},
            "site_ids": [str(uuid.uuid4())],
            "group_ids": [str(uuid.uuid4())],
            "not_entitled": [],
        }
    )
    return dataclasses.replace(one, grants=_Everything(one.grants["x"][0]))


def test_every_list_channel_finds_its_own_spec_again() -> None:
    registry = RealtimeRegistry.build(discover_modules())
    subject = _everyone()
    lists = [spec for (kind, _), spec in registry.channels.items() if kind == QUEUE]
    assert lists, "no live lists registered"
    answered = 0
    for spec in lists:
        assert spec.channels_for is not None
        for channel in spec.channels_for(subject, TENANT):
            answered += 1
            found = registry.spec_for(Channel.parse(channel.name))
            assert found is spec, f"{spec.list_name!r} hands out {channel.name}, then can't find it"
    assert answered >= len(lists)  # every list answers someone who holds everything
