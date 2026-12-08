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

import pytest

from app.core.modules import discover_modules
from app.modules.identity_access import Subject
from app.shared.realtime import Channel, RealtimeRegistry
from app.shared.realtime.channels import QUEUE

TENANT = uuid.uuid4()


class _Everything(Mapping[str, Any]):
    """Grants answering yes to every permission with the given grants, so every list answers."""

    def __init__(self, grants: tuple[Any, ...]) -> None:
        self.grants = grants

    def __getitem__(self, key: str) -> tuple[Any, ...]:
        return self.grants

    def __contains__(self, key: object) -> bool:
        return True

    def __iter__(self) -> Iterator[str]:
        return iter(())

    def __len__(self) -> int:
        return 0


def _holding_everything(*grants: dict[str, Any]) -> Subject:
    """Holds every permission with `grants`, in two sites and two groups (sliced lists answer)."""
    parsed = Subject.from_dict(
        {
            "tenant_id": str(TENANT),
            "user_id": str(uuid.uuid4()),
            "role_keys": [],
            "is_tenant_admin": True,
            "grants": {"x": list(grants)},
            "site_ids": [str(uuid.uuid4()), str(uuid.uuid4())],
            "group_ids": [str(uuid.uuid4()), str(uuid.uuid4())],
            "not_entitled": [],
        }
    )
    return dataclasses.replace(parsed, grants=_Everything(parsed.grants["x"]))


ALL: dict[str, Any] = {"scope": "all", "condition": None}
# Site and group slices (`<list>.site.<id>`, `<list>.group.<id>`, `<list>.unassigned.<id>`),
# "own" (the personal channel) and a conditioned grant (`<list>.<signal>`): lane C's #824 note.
SCOPES: dict[str, tuple[dict[str, Any], ...]] = {
    "all": (ALL,),
    "site": ({"scope": "site", "condition": None},),
    "group": ({"scope": "group", "condition": None},),
    "own": ({"scope": "own", "condition": None},),
    "conditioned": ({"scope": "all", "condition": {"field": "x", "op": "eq", "value": 1}},),
}


@pytest.mark.parametrize("scope", list(SCOPES))
def test_every_list_channel_finds_its_own_spec_again(scope: str) -> None:
    registry = RealtimeRegistry.build(discover_modules())
    subject = _holding_everything(*SCOPES[scope])
    lists = [spec for (kind, _), spec in registry.channels.items() if kind == QUEUE]
    assert lists, "no live lists registered"
    for spec in lists:
        assert spec.channels_for is not None
        for channel in spec.channels_for(subject, TENANT):
            found = registry.spec_for(Channel.parse(channel.name))
            where = f"{spec.list_name!r} hands out {channel.name}"
            if channel.kind == QUEUE:
                assert found is spec, f"{where}, then can't find it"
            else:  # "own": the person's channel, decided by its own spec
                assert found is not None, f"{where}, which no spec decides"


def test_every_list_answers_someone_who_holds_everything() -> None:
    registry = RealtimeRegistry.build(discover_modules())
    subject = _holding_everything(ALL)
    lists = [spec for (kind, _), spec in registry.channels.items() if kind == QUEUE]
    silent = [s.list_name for s in lists if s.channels_for and not s.channels_for(subject, TENANT)]
    assert silent == []
