"""The tenant's survey settings over HTTP (D-199): the anonymous reporting threshold. Real PG.

5 until changed, 3 to 50, `surveys.manage` to read and change, If-Match, audited with the old and
new value, an outbox event, and the value lane C's report sources read
(`surveys.anonymous_min_group`). Isolation by RLS is in test_survey_definitions_api's table list.
"""

import pytest

from app.core.tenancy import TenantContext
from app.modules.work_items.service import surveys
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import CONSOLE, World, problem

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, used by name

URL = "/surveys/settings"


async def test_d199_threshold_defaults_changes_with_if_match_and_is_audited(world: World) -> None:
    b = world.b  # its own tenant: tests in this module share world.a
    got = await world.call("GET", URL, b, b.admin, headers=CONSOLE)
    assert got.status_code == 200, got.text
    assert got.json() == {"anonymous_min_group": 5, "version": 1}
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        assert await surveys.anonymous_min_group(session) == 5  # read never writes a row

    for wrong in (2, 51):
        refused = await world.call(
            "PATCH", URL, b, b.admin, json={"anonymous_min_group": wrong},
            headers={"If-Match": '"1"', **CONSOLE},
        )  # fmt: skip
        assert refused.status_code == 422, refused.text

    changed = await world.call(
        "PATCH", URL, b, b.admin, json={"anonymous_min_group": 8},
        headers={"If-Match": '"1"', **CONSOLE},
    )  # fmt: skip
    assert changed.status_code == 200, changed.text
    assert changed.json() == {"anonymous_min_group": 8, "version": 2}
    stale = await world.call(
        "PATCH", URL, b, b.admin, json={"anonymous_min_group": 9},
        headers={"If-Match": '"1"', **CONSOLE},
    )  # fmt: skip
    assert stale.status_code == 409
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        assert await surveys.anonymous_min_group(session) == 8

    audits = await world.sql(
        "SELECT details FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'surveys.settings_changed' AND outcome = 'done'",
        b.tenant,
    )
    assert len(audits) == 1
    events = await world.sql(
        "SELECT count(*) AS n FROM outbox_events WHERE tenant_id = $1"
        " AND envelope->>'event_type' = 'work_items.survey_settings.changed'",
        b.tenant,
    )
    assert events[0]["n"] == 1


async def test_d199_settings_need_surveys_manage(world: World) -> None:
    a = world.a
    for method, extra in (("GET", {}), ("PATCH", {"json": {"anonymous_min_group": 6}})):
        refused = await world.call(
            method, URL, a, a.tech_a, headers={"If-Match": '"1"', **CONSOLE}, **extra
        )
        assert problem(refused)[0] == 403, refused.text
