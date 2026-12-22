"""A contract's terms and clauses (WP-065, DIBPL Annexure B item 44; 0280). Real Postgres.

Two rich-text fields, cleaned on the server before they are stored: scripts (with their content),
event handlers and `javascript:` links never reach the database or the answer; ordinary
formatting stays. Blank text is stored as nothing. A renewal carries both forward.
"""

from datetime import timedelta
from typing import Any

import pytest

from tests.db import test_incidents_api
from tests.db.test_contract_renewals_api import TODAY, _active
from tests.db.test_contracts_api import BASE, _add, _type, _vendor
from tests.db.test_incidents_api import World, field_codes
from tests.db.test_knowledge_api import _match

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

HOSTILE = (
    '<p onclick="alert(1)">Liability is capped at <strong>12 months\' fees</strong>.'
    "<script>steal()</script></p>"
    '<p><a href="javascript:alert(2)">read more</a> '
    '<a href="https://example.com/terms">full terms</a></p>'
    "<img src=x onerror=alert(3)>"
)


def _clean(html: str) -> None:
    lowered = html.lower()
    for bad in ("<script", "steal()", "onclick", "onerror", "javascript:", "alert("):
        assert bad not in lowered, (bad, html)


async def _stored(world: World, contract_id: str) -> Any:  # noqa: ANN401 - an asyncpg record
    rows = await world.sql("SELECT terms, clauses FROM contracts WHERE id = $1::uuid", contract_id)
    return rows[0]


async def test_terms_and_clauses_are_cleaned_and_kept_with_their_formatting(world: World) -> None:
    a = world.a
    made = await _add(
        world, a, vendor=await _vendor(world, a, "Microsoft"), type_id=await _type(world, a),
        terms=HOSTILE, clauses="<p>Termination: <em>90 days'</em> notice.</p>",
    )  # fmt: skip
    assert made.status_code == 201, made.text
    contract = made.json()
    _clean(contract["terms"])
    assert "<strong>12 months' fees</strong>" in contract["terms"]
    assert "https://example.com/terms" in contract["terms"]
    assert "read more" in contract["terms"]  # a refused link keeps its words as text
    assert contract["clauses"] == "<p>Termination: <em>90 days'</em> notice.</p>"
    # What is stored is the cleaned HTML, never the raw text sent.
    stored = await _stored(world, contract["id"])
    _clean(stored["terms"])
    assert stored["terms"] == contract["terms"]


async def test_blank_is_nothing_a_change_is_cleaned_too_and_too_long_is_refused(
    world: World,
) -> None:
    a = world.a
    made = await _add(
        world, a, vendor=await _vendor(world, a, "Oracle"), type_id=await _type(world, a),
        terms="<p>   </p>", clauses="",
    )  # fmt: skip
    contract = made.json()
    assert (contract["terms"], contract["clauses"]) == (None, None)
    changed = await world.call(
        "PATCH", f"{BASE}/{contract['id']}", a, a.admin,
        json={"clauses": "<p>New <script>x()</script>clause</p>"},
        headers=_match(contract["version"]),
    )  # fmt: skip
    assert changed.status_code == 200, changed.text
    _clean(changed.json()["clauses"])
    assert "clause" in changed.json()["clauses"]
    # Under the request's limit as sent, over it once cleaned ("&" becomes "&amp;"): the server's
    # own check on the stored HTML refuses it (lane A's #1021 note), not the request's length.
    grown = await world.call(
        "PATCH", f"{BASE}/{contract['id']}", a, a.admin,
        json={"terms": "<p>" + "&" * 20_000 + "</p>"},
        headers=_match(changed.json()["version"]),
    )  # fmt: skip
    assert grown.status_code == 422, grown.text
    assert field_codes(grown) == {"terms": "value_too_long"}


async def test_a_renewal_carries_the_terms_and_clauses_forward(world: World) -> None:
    a = world.a
    ends = TODAY + timedelta(days=40)
    contract = await _active(
        world, ends, terms="<p>Standard terms</p>", clauses="<p>Liability: 12 months</p>"
    )
    renewed = await world.call(
        "POST", f"{BASE}/{contract['id']}/renew", a, a.admin,
        json={"ends_on": (ends + timedelta(days=365)).isoformat()},
        headers=_match(contract["version"]),
    )  # fmt: skip
    assert renewed.status_code == 201, renewed.text
    assert (renewed.json()["terms"], renewed.json()["clauses"]) == (
        "<p>Standard terms</p>",
        "<p>Liability: 12 months</p>",
    )
