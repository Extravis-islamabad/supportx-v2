"""Vendor details over HTTP (item 34, VMQA-84 S1; Haider's answers 12-27).

The incident world: org A's admin holds every permission (vendors.manage among them); its
technicians hold vendors.view only; requesters hold no vendor right. Org B is for isolation.

- Kind, manager and categories: set on create and change, filtered on the list; the manager
  must be a person who may read vendors; a retired category stays on a vendor but is refused
  for a new one.
- Categories: six built-ins by label on first read; a tenant's own with names; a used one
  cannot be removed.
- Contacts: the first is primary; making another primary moves it; the primary is mirrored onto
  the vendor's old columns; removing the primary promotes the next; no contact's values reach
  field history; a support session gets e-mail and phone withheld (D-180).
- Erase (Q4): blanks the personal fields, audits IDs only, and leaves the contact unchangeable
  (its recent-sign-in guard is checked by tests/test_recent_auth_routes.py). Option (a), 12-28:
  it also blanks the vendor's older contact_person / email / phone history, only for an erased
  contact, never other fields or another vendor's history.
- The old contact columns sent on a vendor (API clients, the asset import) go to its primary
  contact, never to the vendor's history.
- RLS: org B never sees org A's categories, links or contacts.
- A person's erasure hands their vendors to the successor.
"""

import json
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text

from app.core import tenancy
from app.core.tenancy import TenantContext
from app.modules.procurement.infra.models import VendorContact
from app.modules.procurement.service import person_data
from app.modules.procurement.service import vendor_contacts as contact_service
from app.shared.history import Change, record_changes
from tests.db import test_incidents_api
from tests.db.test_incidents_api import Org, World, field_codes, problem
from tests.db.test_knowledge_api import _match, _new

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

BASE = "/procurement/vendors"
CATEGORIES = "/procurement/vendor-categories"


async def _vendor(world: World, org: Org, **body: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
    made = await world.call(
        "POST", BASE, org, org.admin, json={"name": f"V {uuid.uuid4().hex[:6]}", **body},
        headers=_new(),
    )  # fmt: skip
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _categories(world: World, org: Org) -> dict[str, dict[str, Any]]:
    listed = await world.call("GET", CATEGORIES, org, org.tech_a)
    assert listed.status_code == 200, listed.text
    return {c["api_name"]: c for c in listed.json()}


async def _contact(world: World, org: Org, vendor: dict[str, Any], **body: Any) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(
        "POST", f"{BASE}/{vendor['id']}/contacts", org, org.admin, json=body, headers=_new()
    )


async def _contacts(world: World, org: Org, vendor: dict[str, Any]) -> list[dict[str, Any]]:
    listed = await world.call("GET", f"{BASE}/{vendor['id']}/contacts", org, org.tech_a)
    assert listed.status_code == 200, listed.text
    return list(listed.json())


async def test_kind_manager_and_categories_are_set_checked_and_filtered(world: World) -> None:
    a = world.a
    cats = await _categories(world, a)
    assert set(cats) >= {"hardware", "software", "services", "maintenance", "telecom", "consulting"}
    assert all(cats[c]["built_in"] and cats[c]["names"] == {} for c in ("hardware", "telecom"))
    vendor = await _vendor(
        world, a, kind="internal", owner_id=str(a.tech_a),
        category_ids=[cats["hardware"]["id"], cats["services"]["id"]],
    )  # fmt: skip
    assert (vendor["kind"], vendor["owner_id"]) == ("internal", str(a.tech_a))
    assert set(vendor["category_ids"]) == {cats["hardware"]["id"], cats["services"]["id"]}
    # The manager must be able to read vendors (a requester can't).
    refused = await world.call(
        "PATCH", f"{BASE}/{vendor['id']}", a, a.admin,
        json={"owner_id": str(a.requester)}, headers=_match(vendor["version"]),
    )  # fmt: skip
    assert field_codes(refused) == {"owner_id": "vendor_owner_not_allowed"}
    # The list filters on kind and on any of a vendor's categories.
    by_kind = await world.call(
        "GET", BASE, a, a.tech_a, params={"filter": json.dumps(
            {"field": "kind", "op": "eq", "value": "internal"})},
    )  # fmt: skip
    assert vendor["id"] in {v["id"] for v in by_kind.json()["items"]}
    by_category = await world.call(
        "GET", BASE, a, a.tech_a, params={"filter": json.dumps(
            {"field": "category_id", "op": "eq", "value": cats["hardware"]["id"]})},
    )  # fmt: skip
    assert by_category.status_code == 200, by_category.text
    # A retired category stays on the vendor; it can't be given to another.
    hardware = cats["hardware"]
    retired = await world.call(
        "PATCH", f"{CATEGORIES}/{hardware['id']}", a, a.admin,
        json={"is_active": False}, headers=_match(hardware["version"]),
    )  # fmt: skip
    assert retired.status_code == 200, retired.text
    kept = await world.call("GET", f"{BASE}/{vendor['id']}", a, a.tech_a)
    assert hardware["id"] in kept.json()["category_ids"]
    other = await world.call(
        "POST", BASE, a, a.admin,
        json={"name": f"W {uuid.uuid4().hex[:6]}", "category_ids": [hardware["id"]]},
        headers=_new(),
    )  # fmt: skip
    assert field_codes(other) == {"category_ids": "vendor_category_inactive"}
    back = await world.call(
        "PATCH", f"{CATEGORIES}/{hardware['id']}", a, a.admin,
        json={"is_active": True}, headers=_match(retired.json()["version"]),
    )  # fmt: skip
    assert back.status_code == 200, back.text
    # A technician (vendors.view) reads categories but can't manage them.
    denied = await world.call(
        "POST", CATEGORIES, a, a.tech_a,
        json={"api_name": "nope", "names": {"en": "Nope"}}, headers=_new(),
    )  # fmt: skip
    assert denied.status_code == 403


async def test_a_tenants_own_category_and_what_cant_be_removed(world: World) -> None:
    a = world.a
    code = f"freight_{uuid.uuid4().hex[:6]}"
    made = await world.call(
        "POST", CATEGORIES, a, a.admin,
        json={"api_name": code, "names": {"en": "Freight", "ar": "شحن", "ur": "مال برداری"},
              "colour": "teal"},
        headers=_new(),
    )  # fmt: skip
    assert made.status_code == 201, made.text
    own = made.json()
    vendor = await _vendor(world, a, category_ids=[own["id"]])
    in_use = await world.call(
        "DELETE", f"{CATEGORIES}/{own['id']}", a, a.admin, headers=_match(own["version"])
    )
    assert problem(in_use) == (409, "vendor_category_in_use")
    cats = await _categories(world, a)
    built_in = await world.call(
        "PATCH", f"{CATEGORIES}/{cats['telecom']['id']}", a, a.admin,
        json={"names": {"en": "Phones"}}, headers=_match(cats["telecom"]["version"]),
    )  # fmt: skip
    assert field_codes(built_in) == {"names": "vendor_category_built_in"}
    cleared = await world.call(
        "PATCH", f"{BASE}/{vendor['id']}", a, a.admin,
        json={"category_ids": []}, headers=_match(vendor["version"]),
    )  # fmt: skip
    assert cleared.json()["category_ids"] == []
    gone = await world.call(
        "DELETE", f"{CATEGORIES}/{own['id']}", a, a.admin, headers=_match(own["version"])
    )
    assert gone.status_code == 204, gone.text


async def test_contacts_keep_one_primary_mirrored_and_never_reach_history(world: World) -> None:
    a = world.a
    vendor = await _vendor(world, a)
    first = await _contact(world, a, vendor, name="Sara Khan", email="sara@acme.test")
    assert first.status_code == 201, first.text
    assert first.json()["is_primary"]  # the vendor's first contact
    second = await _contact(world, a, vendor, name="Bilal Ahmed", phone="+92 51 2", is_primary=True)
    assert second.status_code == 201, second.text
    listed = await _contacts(world, a, vendor)
    assert [(c["name"], c["is_primary"]) for c in listed] == [
        ("Bilal Ahmed", True),
        ("Sara Khan", False),
    ]
    # The primary is mirrored onto the vendor's own contact columns.
    now = (await world.call("GET", f"{BASE}/{vendor['id']}", a, a.tech_a)).json()
    assert (now["contact_person"], now["phone"]) == ("Bilal Ahmed", "+92 51 2")
    # A contact says something; the primary can't just be switched off.
    empty = await _contact(world, a, vendor, job_title="Buyer")
    assert field_codes(empty) == {"name": "vendor_contact_empty"}
    bilal = second.json()
    keep = await world.call(
        "PATCH", f"{BASE}/{vendor['id']}/contacts/{bilal['id']}", a, a.admin,
        json={"is_primary": False}, headers=_match(bilal["version"]),
    )  # fmt: skip
    assert problem(keep) == (409, "vendor_contact_primary_needed")
    # Removing the primary promotes the next one.
    removed = await world.call(
        "DELETE", f"{BASE}/{vendor['id']}/contacts/{bilal['id']}", a, a.admin,
        headers=_match(bilal["version"]),
    )  # fmt: skip
    assert removed.status_code == 204, removed.text
    assert [(c["name"], c["is_primary"]) for c in await _contacts(world, a, vendor)] == [
        ("Sara Khan", True)
    ]
    # No contact value is ever in field history (a person's data: Q4).
    rows = await world.sql(
        "SELECT old_value::text AS old, new_value::text AS new FROM field_changes"
        " WHERE tenant_id = $1 AND record_type = 'vendor' AND record_id = $2",
        a.tenant,
        uuid.UUID(vendor["id"]),
    )
    written = " ".join(f"{r['old']} {r['new']}" for r in rows)
    for value in ("Sara Khan", "sara@acme.test", "Bilal Ahmed", "+92 51 2"):
        assert value not in written


async def test_a_support_session_gets_contact_details_withheld(world: World) -> None:
    a = world.a
    vendor = await _vendor(world, a)
    made = await _contact(world, a, vendor, name="Sara Khan", email="sara@acme.test", phone="1234")
    assert made.status_code == 201, made.text
    request = TenantContext(a.tenant, a.admin, support_grant_id=uuid.uuid4(), mask_contacts=True)
    token = tenancy._SUPPORT_REQUEST.set(request)  # noqa: SLF001 - what resolve_tenant sets
    try:
        database = world.app.state.policy.database
        async with database.tenant_session(TenantContext(a.tenant)) as session:
            row = await session.get(VendorContact, uuid.UUID(made.json()["id"]))
            assert row is not None
            seen = contact_service.shown(session, row)
    finally:
        tenancy._SUPPORT_REQUEST.reset(token)  # noqa: SLF001
    assert (seen["name"], seen["email"], seen["phone"]) == ("Sara Khan", None, None)
    assert set(seen["masked"]) == {"email", "phone"}


async def test_erasing_a_contact_blanks_it_for_good_and_audits_ids_only(
    world: World,
) -> None:
    a = world.a
    vendor = await _vendor(world, a)
    made = await _contact(world, a, vendor, name="Sara Khan", email="sara@acme.test")
    contact = made.json()
    path = f"{BASE}/{vendor['id']}/contacts/{contact['id']}"
    # The route asks for a recent sign-in: tests/test_recent_auth_routes.py checks it carries
    # RecentAuth; this world's sessions count as having just confirmed (the resolver says so).
    erased = await world.call(
        "POST", f"{path}/erase", a, a.admin, headers=_match(contact["version"])
    )
    assert erased.status_code == 200, erased.text
    out = erased.json()
    assert out["erased"] is True
    assert (out["name"], out["email"], out["phone"], out["notes"]) == (None, None, None, None)
    # The vendor's mirrored columns went with it (it was the primary).
    now = (await world.call("GET", f"{BASE}/{vendor['id']}", a, a.tech_a)).json()
    assert (now["contact_person"], now["email"]) == (None, None)
    # Audited with IDs only, never a value.
    (entry,) = await world.sql(
        "SELECT object_id, details::text AS details FROM audit_entries"
        " WHERE tenant_id = $1 AND action = 'vendor_contact.erased' ORDER BY occurred_at DESC"
        " LIMIT 1",
        a.tenant,
    )
    assert entry["object_id"] == vendor["id"]
    assert "sara" not in entry["details"].lower()
    # An erased contact can't be changed.
    changed = await world.call(
        "PATCH", path, a, a.admin, json={"name": "Back"}, headers=_match(out["version"])
    )
    assert problem(changed) == (409, "vendor_contact_erased")


async def _history(world: World, org: Org, vendor: dict[str, Any]) -> dict[str, list[Any]]:
    rows = await world.sql(
        "SELECT field, old_value::text AS old, new_value::text AS new FROM field_changes"
        " WHERE tenant_id = $1 AND record_type = 'vendor' AND record_id = $2 ORDER BY id",
        org.tenant,
        uuid.UUID(vendor["id"]),
    )
    found: dict[str, list[Any]] = {}
    for r in rows:
        found.setdefault(r["field"], []).append((r["old"], r["new"]))
    return found


async def _old_style_history(world: World, org: Org, vendor: dict[str, Any]) -> None:
    """Lines as a vendor got them before item 34, when its contact columns were edited."""
    database = world.app.state.policy.database
    async with database.tenant_session(TenantContext(org.tenant)) as session:
        await record_changes(
            session,
            record_type="vendor",
            record_id=uuid.UUID(vendor["id"]),
            version=vendor["version"],
            kind="updated",
            changes=[
                Change("contact_person", "Old Name", "Sara Khan"),
                Change("email", None, "sara@acme.test"),
                Change("website", None, "https://acme.test"),
            ],
            source="api",
        )


async def test_erasing_a_contact_blanks_the_vendors_older_contact_history(
    world: World,
) -> None:
    a = world.a
    vendor, other = await _vendor(world, a), await _vendor(world, a)
    await _old_style_history(world, a, vendor)
    await _old_style_history(world, a, other)
    contact = (await _contact(world, a, vendor, name="Sara Khan")).json()
    # A live contact's vendor history is never touched, even if the function is called.
    database = world.app.state.policy.database
    async with database.tenant_session(TenantContext(a.tenant)) as session:
        blanked = await session.scalar(
            text("SELECT procurement_erase_vendor_contact_history(:c)"),
            {"c": uuid.UUID(contact["id"])},
        )
    assert blanked == 0
    assert ('"Old Name"', '"Sara Khan"') in (await _history(world, a, vendor))["contact_person"]
    erased = await world.call(
        "POST", f"{BASE}/{vendor['id']}/contacts/{contact['id']}/erase", a, a.admin,
        headers=_match(contact["version"]),
    )  # fmt: skip
    assert erased.status_code == 200, erased.text
    after = await _history(world, a, vendor)
    for field in ("contact_person", "email"):
        assert after[field] == [(None, None)], field
    assert after["website"] == [("null", '"https://acme.test"')]  # not a contact field
    # Another vendor's history keeps its values.
    kept = await _history(world, a, other)
    assert kept["email"] == [("null", '"sara@acme.test"')]  # JSON null, as written
    # The audit says that it happened, never a value.
    (entry,) = await world.sql(
        "SELECT details::text AS details FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'vendor_contact.erased' AND object_id = $2",
        a.tenant,
        vendor["id"],
    )
    assert "sara" not in entry["details"].lower()


async def test_the_old_contact_columns_go_to_the_primary_contact(world: World) -> None:
    a = world.a
    vendor = await _vendor(world, a, contact_person="Sara Khan", email="sara@acme.test")
    listed = await _contacts(world, a, vendor)
    assert [(c["name"], c["email"], c["is_primary"]) for c in listed] == [
        ("Sara Khan", "sara@acme.test", True)
    ]
    now = (await world.call("GET", f"{BASE}/{vendor['id']}", a, a.tech_a)).json()
    assert (now["contact_person"], now["email"]) == ("Sara Khan", "sara@acme.test")
    changed = await world.call(
        "PATCH", f"{BASE}/{vendor['id']}", a, a.admin, json={"phone": "+92 51 3"},
        headers=_match(now["version"]),
    )  # fmt: skip
    assert changed.status_code == 200, changed.text
    (primary,) = await _contacts(world, a, vendor)
    assert (primary["id"], primary["phone"]) == (listed[0]["id"], "+92 51 3")
    # Clearing all of the primary's fields this way is refused: a contact says something.
    cleared = await world.call(
        "PATCH", f"{BASE}/{vendor['id']}", a, a.admin,
        json={"contact_person": None, "email": None, "phone": None},
        headers=_match(changed.json()["version"]),
    )  # fmt: skip
    assert "vendor_contact_empty" in field_codes(cleared).values()
    # None of it is in the vendor's history: the contact's lines carry its ID only.
    written = " ".join(f"{o} {n}" for lines in (await _history(world, a, vendor)).values()
                       for o, n in lines)  # fmt: skip
    for value in ("Sara Khan", "sara@acme.test", "+92 51 3"):
        assert value not in written


async def test_vendor_details_are_isolated_by_rls(world: World) -> None:
    a, b = world.a, world.b
    cats = await _categories(world, a)
    vendor = await _vendor(world, a, category_ids=[cats["software"]["id"]])
    assert (await _contact(world, a, vendor, name="Only A")).status_code == 201
    assert problem(await world.call("GET", f"{BASE}/{vendor['id']}/contacts", b, b.admin)) == (
        404,
        "vendor_not_found",
    )
    database = world.app.state.policy.database
    async with database.tenant_session(TenantContext(b.tenant)) as session:
        for table in ("vendor_contacts", "vendor_category_links"):
            mine = await session.scalar(
                text(f"SELECT count(*) FROM {table} WHERE vendor_id = :v"),  # noqa: S608 - fixed names
                {"v": uuid.UUID(vendor["id"])},
            )
            assert mine == 0
        updated = await session.execute(
            text("UPDATE vendor_contacts SET name = 'x' WHERE vendor_id = :v"),
            {"v": uuid.UUID(vendor["id"])},
        )
        assert updated.rowcount == 0
    b_cats = await _categories(world, b)
    assert cats["software"]["id"] not in {c["id"] for c in b_cats.values()}


async def test_an_erased_managers_vendors_pass_to_the_successor(world: World) -> None:
    a = world.a
    vendor = await _vendor(world, a, owner_id=str(a.tech_a))
    database = world.app.state.policy.database
    async with database.tenant_session(TenantContext(a.tenant)) as session:
        batch = await person_data.PORT.erase_person(
            session,
            a.tech_a,
            successor_id=a.lead,
            keep_files={},
            now=datetime.now(UTC),
            cursor=None,
        )
    assert batch.counts.get(person_data.VENDOR_KIND) == 1
    now = (await world.call("GET", f"{BASE}/{vendor['id']}", a, a.admin)).json()
    assert now["owner_id"] == str(a.lead)
