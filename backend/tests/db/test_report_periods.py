"""Empty periods shown as zero through the real run (REQ-RPT-028 AC1).

Incidents made now all fall in this week: a weekly report over the last four weeks still shows
every week, the earlier ones at zero, each one week after the last, oldest first.
"""

from datetime import datetime, timedelta
from itertools import pairwise

import pytest

from tests.db import test_reports_api
from tests.db.test_incidents_api import World

pytestmark = pytest.mark.db
world = test_reports_api.world
reports = test_reports_api.reports
ran = test_reports_api.ran


async def test_ac1_every_week_of_the_range_is_a_point_the_empty_ones_at_zero(
    reports: World,
) -> None:
    world, a = reports, reports.a
    for _ in range(3):
        await world.create(a, a.admin)
    result = await ran(
        world,
        a,
        a.admin,
        group_by=[{"field": "created_at", "bucket": "week"}],
        filter={"field": "created_at", "op": "last_n_days", "value": 27},
    )
    keys = [datetime.fromisoformat(r["keys"][0]) for r in result["rows"]]
    values = [r["values"][0] for r in result["rows"]]
    assert len(keys) in {4, 5}  # 28 days touch four or five weeks, by the weekday of today
    assert all(later - earlier == timedelta(days=7) for earlier, later in pairwise(keys))
    assert values[-1] == 3
    assert set(values[:-1]) == {0}
    assert result["periods_capped"] is False
    # Each empty week still drills to its own (empty) list.
    assert all(r["drill"] is not None for r in result["rows"])


async def test_a_top_n_report_is_never_filled(reports: World) -> None:
    world, a = reports, reports.a
    await world.create(a, a.admin)
    result = await ran(
        world,
        a,
        a.admin,
        group_by=[{"field": "created_at", "bucket": "week"}],
        filter={"field": "created_at", "op": "last_n_days", "value": 27},
        order="value_desc",
    )
    assert [r["values"][0] for r in result["rows"]] == [1]
