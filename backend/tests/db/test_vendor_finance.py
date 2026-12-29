"""A vendor's tax numbers, terms, address and bank details over HTTP (item 34 S3, D-256).

The incident world: org A's admin holds every permission, so every bank details right
(`vendor_bank`: see with purchase_orders.view_costs, change with vendors.manage too, reveal with
vendors.reveal_bank_details too; D-256); its technicians hold vendors.view only; tech_c is also
given vendors.manage alone (a vendor manager without the money right), tech_b the money right
and then the reveal right. Org B is for isolation.

- Tax numbers, terms and the structured address are plain fields: saved, checked, in history.
- Bank details: only with the bank right. Without it the response leaves them out entirely
  (absent, not null) and a change to any is refused (403). The IBAN is checked (mod-97), sealed
  (never in the row, history, outbox or logs in clear), shown by its last four only.
- Reveal: the IBAN in clear, `no-store`, a recent sign-in, an audit entry each time naming
  neither the IBAN nor any part of it; 403 without the reveal right even with the mask in sight;
  another tenant's vendor is 404.
"""

import logging
import uuid
from typing import Any

import httpx
import pytest
import structlog
from fastapi import Request

from app.core.recent_auth import SignInFreshness, record_freshness
from app.core.tenancy import SESSION_RESOLVER_STATE, TenantContext
from app.modules.procurement.service import vendor_bank
from tests.db import test_incidents_api
from tests.db.test_contracts_api import _grant
from tests.db.test_drafts_api import with_key_ring
from tests.db.test_incidents_api import Org, World, field_codes, problem
from tests.db.test_knowledge_api import _match, _new

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

BASE = "/procurement/vendors"
IBAN = "PK36SCBL0000001123456702"  # the published example (State Bank of Pakistan format)
PRINTED = "pk36 scbl 0000 0011 2345 6702"
BANK = {"bank_name", "bank_account_title", "bank_iban_last4"}


def _parts(secret: str, size: int = 6) -> set[str]:
    """Every run of `size` characters of the secret (the mask's last four excepted by size)."""
    return {secret[i : i + size] for i in range(len(secret) - size + 1)}


async def _vendor(world: World, org: Org, **body: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
    made = await world.call(
        "POST", BASE, org, org.admin, json={"name": f"V {uuid.uuid4().hex[:6]}", **body},
        headers=_new(),
    )  # fmt: skip
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _patch(
    world: World,
    org: Org,
    user: uuid.UUID,
    vendor: dict[str, Any],
    **body: Any,  # noqa: ANN401 - JSON
) -> httpx.Response:
    return await world.call(
        "PATCH", f"{BASE}/{vendor['id']}", org, user, json=body, headers=_match(vendor["version"])
    )


async def test_tax_terms_and_address_are_saved_checked_and_kept_in_history(world: World) -> None:
    a = world.a
    vendor = await _vendor(
        world, a, ntn="1234567-8", payment_terms_days=30, payment_terms_note="50% advance",
        address_line1="Plot 12, Street 4", city="Islamabad", country="pk",
    )  # fmt: skip
    assert (vendor["ntn"], vendor["payment_terms_days"], vendor["country"]) == (
        "1234567-8",
        30,
        "PK",
    )
    # The domain's checks (the body's shape passes) ...
    refused = await _patch(world, a, a.admin, vendor, ntn="#bad", country="Z9")
    assert field_codes(refused) == {
        "ntn": "vendor_tax_number_invalid",
        "country": "country_invalid",
    }
    # ... and the body's own limits.
    too_long = await _patch(world, a, a.admin, vendor, payment_terms_days=366)
    assert too_long.status_code == 422, too_long.text
    assert set(field_codes(too_long)) == {"payment_terms_days"}
    changed = await _patch(
        world, a, a.admin, vendor, city="Lahore", sales_tax_number="1700000000001"
    )
    assert changed.status_code == 200, changed.text
    history = await world.sql(
        "SELECT field, old_value::text AS old, new_value::text AS new FROM field_changes"
        " WHERE tenant_id = $1 AND record_id = $2 AND field = 'city'",
        a.tenant,
        uuid.UUID(vendor["id"]),
    )
    assert [(h["old"], h["new"]) for h in history if h["old"] != "null"] == [
        ('"Islamabad"', '"Lahore"')
    ]


async def test_bank_details_are_sealed_masked_and_withheld_without_the_right(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    with_key_ring(world)  # the installation's field keys (ADR-050), as the drafts tests
    a = world.a
    caplog.set_level(logging.DEBUG)
    with structlog.testing.capture_logs() as logs:
        vendor = await _vendor(
            world, a, bank_name="Example Bank", bank_account_title="Acme Ltd", bank_iban=PRINTED
        )
    assert vendor["bank_details_allowed"] is True
    assert (vendor["bank_name"], vendor["bank_iban_last4"]) == ("Example Bank", "6702")
    assert "bank_iban" not in vendor
    # Never in clear: not in the row, its history, its outbox event or the logs.
    row = (
        await world.sql(
            "SELECT bank_iban_sealed, bank_iban_last4 FROM vendors WHERE id = $1",
            uuid.UUID(vendor["id"]),
        )
    )[0]
    assert row["bank_iban_sealed"].startswith("sx2:")
    stored = row["bank_iban_sealed"] + repr(logs) + caplog.text
    history = await world.sql(
        "SELECT field, coalesce(old_value::text, '') || coalesce(new_value::text, '') AS v"
        " FROM field_changes WHERE tenant_id = $1 AND record_id = $2",
        a.tenant,
        uuid.UUID(vendor["id"]),
    )
    bank_history = [h for h in history if h["field"].startswith("bank_")]
    assert {h["field"] for h in bank_history} == {"bank_name", "bank_account_title", "bank_iban"}
    assert all("Example Bank" not in h["v"] and "Acme" not in h["v"] for h in bank_history)
    events = await world.sql(
        "SELECT envelope::text AS e FROM outbox_events WHERE aggregate_id = $1", vendor["id"]
    )
    written = stored + "".join(h["v"] for h in history) + "".join(e["e"] for e in events)
    assert not [part for part in _parts(IBAN) if part in written]
    # A reader without the right: absent, not null, on one vendor and in the list.
    seen = (await world.call("GET", f"{BASE}/{vendor['id']}", a, a.tech_a)).json()
    assert seen["bank_details_allowed"] is False
    assert not BANK & set(seen)
    listed = await world.call("GET", BASE, a, a.tech_a, params={"limit": 200})
    mine = [v for v in listed.json()["items"] if v["id"] == vendor["id"]]
    assert mine
    assert not BANK & set(mine[0])
    # A vendor manager without the bank right may change the rest, never a bank field.
    await _grant(world, a.tech_c, ["vendors.view", "vendors.manage"])
    assert not set(vendor_bank.CHANGE_RIGHTS) <= {"vendors.view", "vendors.manage"}
    current = (await world.call("GET", f"{BASE}/{vendor['id']}", a, a.admin)).json()
    for body in ({"bank_name": "Other"}, {"bank_iban": None}):
        refused = await _patch(world, a, a.tech_c, current, **body)
        assert refused.status_code == 403, refused.text
    allowed = await _patch(world, a, a.tech_c, current, city="Karachi")
    assert allowed.status_code == 200, allowed.text
    assert not BANK & set(allowed.json())
    # A wrong IBAN is named; a cleared one takes its mask with it.
    current = allowed.json() | {"version": allowed.json()["version"]}
    wrong = await _patch(world, a, a.admin, current, bank_iban="PK00SCBL0000001123456702")
    assert field_codes(wrong) == {"bank_iban": "vendor_iban_invalid"}
    cleared = await _patch(world, a, a.admin, current, bank_iban="")
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["bank_iban_last4"] is None


async def test_revealing_the_iban_needs_the_right_a_recent_sign_in_and_is_audited(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    with_key_ring(world)
    a, b = world.a, world.b
    vendor = await _vendor(world, a, bank_iban=IBAN)
    caplog.set_level(logging.DEBUG)
    with structlog.testing.capture_logs() as logs:
        shown = await world.call("POST", f"{BASE}/{vendor['id']}/bank/reveal", a, a.admin)
    assert shown.status_code == 200, shown.text
    assert shown.json() == {"iban": IBAN}
    assert shown.headers["cache-control"] == "no-store"
    assert not [part for part in _parts(IBAN) if part in repr(logs) + caplog.text]
    refused = await world.call("POST", f"{BASE}/{vendor['id']}/bank/reveal", a, a.tech_a)
    assert refused.status_code == 403, refused.text
    assert "iban" not in refused.json()
    # D-256: the money right shows the mask; the reveal is its own right on top of it.
    await _grant(world, a.tech_b, ["vendors.view", "purchase_orders.view_costs"])
    masked = (await world.call("GET", f"{BASE}/{vendor['id']}", a, a.tech_b)).json()
    assert (masked["bank_details_allowed"], masked["bank_reveal_allowed"]) == (True, False)
    assert masked["bank_iban_last4"] == "6702"
    not_yet = await world.call("POST", f"{BASE}/{vendor['id']}/bank/reveal", a, a.tech_b)
    assert problem(not_yet)[0] == 403
    assert not_yet.json()["params"]["permission"] == "vendors.reveal_bank_details"
    await _grant(world, a.tech_b, ["vendors.reveal_bank_details"])
    may = (await world.call("GET", f"{BASE}/{vendor['id']}", a, a.tech_b)).json()
    assert may["bank_reveal_allowed"] is True
    revealed = await world.call("POST", f"{BASE}/{vendor['id']}/bank/reveal", a, a.tech_b)
    assert revealed.json() == {"iban": IBAN}
    # Another tenant never learns the vendor exists.
    assert problem(await world.call("POST", f"{BASE}/{vendor['id']}/bank/reveal", b, b.admin)) == (
        404,
        "vendor_not_found",
    )
    # REQ-SEC-027: a sign-in not confirmed lately is asked to confirm, and sees nothing.
    fresh = getattr(world.app.state, SESSION_RESOLVER_STATE)

    async def stale(request: Request) -> TenantContext | None:
        context: TenantContext | None = await fresh(request)
        record_freshness(request, SignInFreshness(interactive=True, recent=False))
        return context

    setattr(world.app.state, SESSION_RESOLVER_STATE, stale)
    try:
        asked = await world.call("POST", f"{BASE}/{vendor['id']}/bank/reveal", a, a.admin)
    finally:
        setattr(world.app.state, SESSION_RESOLVER_STATE, fresh)
    assert problem(asked) == (403, "reauth_required")
    assert "iban" not in asked.json()
    audited = await world.sql(
        "SELECT outcome, details::text AS details FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'vendor.iban_revealed' AND object_id = $2",
        a.tenant,
        vendor["id"],
    )
    assert audited, "every reveal is audited"
    assert all(not [p for p in _parts(IBAN) if p in e["details"]] for e in audited)
    assert all("6702" not in e["details"] for e in audited)
    # None stored: an empty answer, still audited.
    bare = await _vendor(world, a)
    none = await world.call("POST", f"{BASE}/{bare['id']}/bank/reveal", a, a.admin)
    assert none.json() == {"iban": None}
