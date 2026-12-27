"""Who enabled workflows and triggers name as approvers (Haider's portal pass G2). No I/O.

A fake session answers the two reads (published definitions, then trigger actions). Stored
JSON is never trusted: a definition that doesn't parse names nobody, a malformed approvers
value names nobody, and an ID that isn't one is skipped, not taken.
"""

import uuid
from typing import TYPE_CHECKING, Any

from app.modules.automation.service.approver_reach import workflow_approver_reach
from app.modules.automation.tests.test_workflows_domain import link, node

if TYPE_CHECKING:
    from collections.abc import Iterator

NAMED, GROUP = uuid.uuid4(), uuid.uuid4()


class _Session:
    """Answers `scalars` with each prepared result in turn (the two reads, in order)."""

    def __init__(self, *answers: list[Any]) -> None:
        self._answers: Iterator[list[Any]] = iter(answers)

    async def scalars(self, _statement: object) -> list[Any]:
        return next(self._answers)


def _flow(approvers: Any) -> dict[str, Any]:  # noqa: ANN401 - stored JSON
    return {
        "format": 1,
        "nodes": [
            node("s", "start"),
            node("ok", "approval", approvers=approvers, rule="all"),
            node("yes", "end"),
            node("no", "end"),
            node("err", "end"),
        ],
        "links": [
            link("s", "next", "ok"),
            link("ok", "approved", "yes"),
            link("ok", "rejected", "no"),
            link("ok", "error", "err"),
        ],
        "variables": [],
    }


async def test_a_published_workflows_approval_node_names_its_people_groups_and_roles() -> None:
    session = _Session(
        [
            _flow(
                {"user_ids": [str(NAMED)], "group_ids": [str(GROUP)], "roles": ["release_manager"]}
            )
        ],
        [],
    )
    found = await workflow_approver_reach(session)  # type: ignore[arg-type]  # the fake session
    assert (found.user_ids, found.group_ids, found.roles) == (
        frozenset({NAMED}),
        frozenset({GROUP}),
        frozenset({"release_manager"}),
    )


async def test_stored_json_that_is_not_what_was_saved_names_nobody() -> None:
    """The deny side: an unreadable definition, approvers that aren't a mapping, a bad ID."""
    session = _Session(
        [
            {"format": 99},  # never parses: skipped
            _flow(["not", "a", "mapping"]),
            _flow({"user_ids": ["not-an-id"], "group_ids": [None]}),
        ],
        [
            [{"kind": "start_approval", "approvers": "nope"}],
            [{"kind": "send_mail", "approvers": {"user_ids": [str(NAMED)]}}],  # not an approval
            None,
        ],
    )
    found = await workflow_approver_reach(session)  # type: ignore[arg-type]  # the fake session
    assert (found.user_ids, found.group_ids, found.roles) == (frozenset(), frozenset(), frozenset())


async def test_a_start_approval_action_names_its_approvers() -> None:
    session = _Session([], [[{"kind": "start_approval", "approvers": {"user_ids": [str(NAMED)]}}]])
    found = await workflow_approver_reach(session)  # type: ignore[arg-type]  # the fake session
    assert found.user_ids == frozenset({NAMED})
