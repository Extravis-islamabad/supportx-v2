"""A tenant's masking patterns over HTTP (WP-059a S2b; REQ-AI-019), with the fake model.

Same world as test_incidents_api.py. A conversation summary is the AI call that gets masked.
"""

import json
import uuid
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.exc import DBAPIError

from app.core.tenancy import TenantContext
from app.modules.ai.infra.models import AiMaskPattern
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_ai_summaries_api import summary_path
from tests.db.test_incidents_api import CONSOLE, Org, World, problem

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixture, re-used

ACCOUNT = r"\bACC-\d{8}\b"


async def _add(world: World, org: Org, name: str, pattern: str) -> Any:  # noqa: ANN401 - HTTP
    return await world.call(
        "POST",
        "/ai/mask-patterns",
        org,
        org.admin,
        json={"name": name, "pattern": pattern},
        headers={"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
    )


async def test_req_ai_019_a_safe_pattern_is_saved_audited_and_an_unsafe_one_refused(
    world: World,
) -> None:
    a = world.a
    before = await world.sql(
        "SELECT count(*) FILTER (WHERE outcome = 'done') AS n,"
        " count(*) FILTER (WHERE outcome <> 'done') AS other"
        " FROM audit_entries WHERE tenant_id = $1 AND action = $2",
        a.tenant,
        "ai.mask_pattern_added",
    )
    made = await _add(world, a, "Account number", ACCOUNT)
    assert made.status_code == 201, made.text
    unsafe = await _add(world, a, "Backtracking", r"(a|aa)+b")
    assert unsafe.status_code == 422
    codes = {e["code"] for e in unsafe.json()["errors"]}
    assert codes == {"ai_mask_pattern_nested_quantifier"}
    refused = await world.call("GET", "/ai/mask-patterns", a, a.tech_a)
    assert problem(refused)[0] == 403  # ai.manage only
    listed = await world.call("GET", "/ai/mask-patterns", a, a.admin)
    assert "Account number" in [p["name"] for p in listed.json()]
    assert "Backtracking" not in [p["name"] for p in listed.json()]
    other = await world.call("GET", "/ai/mask-patterns", world.b, world.b.admin)
    assert "Account number" not in [p["name"] for p in other.json()]  # not another tenant's
    audited = await world.sql(
        "SELECT count(*) FILTER (WHERE outcome = 'done') AS n,"
        " count(*) FILTER (WHERE outcome <> 'done') AS other"
        " FROM audit_entries WHERE tenant_id = $1 AND action = $2",
        a.tenant,
        "ai.mask_pattern_added",
    )
    assert audited[0]["n"] == before[0]["n"] + 1
    assert audited[0]["other"] == before[0]["other"] + 1  # the refused one, audited too


async def test_req_ai_019_ac1_a_pattern_is_tried_on_sample_text_before_saving(
    world: World,
) -> None:
    a = world.a
    before = (await world.call("GET", "/ai/mask-patterns", a, a.admin)).json()
    tried = await world.call(
        "POST",
        "/ai/mask-patterns/try",
        a,
        a.admin,
        json={"pattern": ACCOUNT, "sample": "Moved ACC-00112233 to ACC-99887766 today."},
        headers=CONSOLE,
    )
    assert tried.status_code == 200, tried.text
    assert tried.json()["caught"] == 2
    assert "ACC-00112233" not in tried.json()["masked"]
    after = (await world.call("GET", "/ai/mask-patterns", a, a.admin)).json()
    assert after == before  # trying saves nothing


async def test_req_ai_019_a_pattern_masks_every_call_and_the_report_counts_only(
    world: World,
) -> None:
    a = world.a
    assert (await _add(world, a, "Accounts for calls", ACCOUNT)).status_code == 201
    item = await world.create(
        a, a.tech_a, group_id=str(a.ga), description="<p>Account ACC-55667788 is locked.</p>"
    )
    made = await world.call("POST", f"{summary_path(item)}/refresh", a, a.tech_a, headers=CONSOLE)
    assert made.status_code == 200, made.text
    rows = await world.sql(
        "SELECT masked_input, masked_counts FROM ai_calls WHERE tenant_id = $1"
        " AND feature = 'conversation_summary' ORDER BY created_at DESC LIMIT 1",
        a.tenant,
    )
    assert "ACC-55667788" not in rows[0]["masked_input"]
    counts = rows[0]["masked_counts"]
    assert (json.loads(counts) if isinstance(counts, str) else counts)["SENSITIVE"] >= 1
    report = await world.call("GET", "/ai/masking-report?days=7", a, a.admin)
    assert report.status_code == 200, report.text
    sensitive = [r for r in report.json() if r["kind"] == "SENSITIVE"]
    assert sensitive
    assert sensitive[0]["feature"] == "conversation_summary"
    assert "ACC-55667788" not in report.text  # counts, never values


async def test_rule_5a_another_tenant_can_neither_read_nor_write_the_patterns(
    world: World,
) -> None:
    a, b = world.a, world.b
    made = await _add(world, a, "Isolated", r"\bISO-\d{4}\b")
    assert made.status_code == 201, made.text
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        assert await session.scalar(select(func.count()).select_from(AiMaskPattern)) == 0
        changed = await session.execute(update(AiMaskPattern).values(pattern="x"))
        assert getattr(changed, "rowcount", 0) == 0
        # Refused by the policy's WITH CHECK.
        planted = AiMaskPattern(tenant_id=a.tenant, name="Planted", pattern="PL-\\d+")
        async with session.begin_nested():
            session.add(planted)
            with pytest.raises(DBAPIError):
                await session.flush()
    mine = await world.call("GET", "/ai/mask-patterns", a, a.admin)
    assert "Planted" not in {p["name"] for p in mine.json()}
    gone = await world.call(
        "DELETE",
        f"/ai/mask-patterns/{made.json()['id']}",
        b,
        b.admin,
        headers={"If-Match": '"1"', **CONSOLE},
    )
    assert gone.status_code == 404  # not even seen
