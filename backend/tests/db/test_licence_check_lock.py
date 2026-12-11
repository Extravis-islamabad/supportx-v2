"""One licence check at a time (WP-013 S2b-3; lane C's condition 3), on a real database.

The check takes a transaction-level advisory lock on a fixed key; a second worker's check in
another transaction finds it held and does nothing. When the first transaction ends, the lock is
free again (no session-level lock is left behind).
"""

import pytest

from app.modules.licensing.service import licence_check
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import World

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, used by name


async def test_a_second_runner_finds_the_lock_held_until_the_first_commits(world: World) -> None:
    db = world.app.state.db
    async with db.platform_session() as first:
        assert await licence_check._locked(first)  # noqa: SLF001 - the lock itself is under test
        async with db.platform_session() as second:
            assert not await licence_check._locked(second)  # noqa: SLF001 - as above
    # The first transaction ended: the lock went with it.
    async with db.platform_session() as again:
        assert await licence_check._locked(again)  # noqa: SLF001 - as above
