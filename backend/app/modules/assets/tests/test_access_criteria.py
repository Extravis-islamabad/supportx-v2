"""The asset's fine-grained criteria compile (ADR-053; REQ-CMDB-029 states). SQL only, no I/O."""

import uuid

from sqlalchemy.dialects import postgresql

from app.modules.assets.service import access_criteria

# The dialect class is unannotated (as in analytics' tests).
PG = postgresql.dialect()  # type: ignore[no-untyped-call]
STATE = str(uuid.UUID(int=7))
SITE = str(uuid.UUID(int=8))


def _sql(criteria: dict[str, object]) -> str:
    return str(access_criteria.compile_rule(criteria).compile(dialect=PG))


def test_states_are_offered() -> None:
    assert access_criteria.FIELDS["state_ids"] == "ids"


def test_a_state_rule_matches_the_assets_state() -> None:
    sql = _sql({"state_ids": [STATE]})
    assert "assets.state_id IN" in sql
    assert "site_id" not in sql


def test_states_and_the_other_criteria_must_all_hold() -> None:
    sql = _sql({"state_ids": [STATE], "site_ids": [SITE]})
    assert "assets.state_id IN" in sql
    assert " AND " in sql
    assert "assets.site_id IN" in sql


def test_an_empty_state_list_limits_nothing_and_nothing_named_passes_nothing() -> None:
    assert "state_id" not in _sql({"state_ids": [], "site_ids": [SITE]})
    nothing = access_criteria.compile_rule({"state_ids": []})
    literal = nothing.compile(dialect=PG, compile_kwargs={"literal_binds": True})
    assert str(literal) == "false"  # nothing named passes nothing, never everything
