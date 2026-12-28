"""Item 34's vendor rules, pure (VMQA-84 S1): kind, manager, and a contact's fields."""

import uuid

from app.modules.procurement.domain.vendors import (
    BUILT_IN_CATEGORIES,
    clean_contact,
    clean_vendor,
    contact_says_something,
)


def test_a_vendors_kind_is_a_code_and_its_manager_an_id() -> None:
    owner = uuid.uuid4()
    cleaned, problems = clean_vendor({"kind": "internal", "owner_id": owner})
    assert (cleaned, problems) == ({"kind": "internal", "owner_id": owner}, [])
    _, bad = clean_vendor({"kind": "partner", "owner_id": "someone"})
    assert {(p.field, p.code) for p in bad} == {
        ("kind", "invalid_value"),
        ("owner_id", "invalid_value"),
    }
    assert clean_vendor({"owner_id": None}) == ({"owner_id": None}, [])  # cleared


def test_a_new_contact_says_who_or_how_to_reach_them() -> None:
    cleaned, problems = clean_contact(
        {"name": "  Sara  Khan ", "email": "sara@acme.test", "notes": "  "}, creating=True
    )
    assert problems == []
    assert cleaned == {"name": "Sara  Khan", "email": "sara@acme.test", "notes": None}
    _, empty = clean_contact({"job_title": "Buyer"}, creating=True)
    assert [(p.field, p.code) for p in empty] == [("name", "vendor_contact_empty")]
    _, wrong = clean_contact({"email": "not-an-address", "phone": "call me"}, creating=True)
    assert {(p.field, p.code) for p in wrong} == {
        ("email", "invalid_email"),
        ("phone", "invalid_phone"),
    }
    # A change may send a single field; the service checks the result says something.
    assert clean_contact({"job_title": "Buyer"}, creating=False) == ({"job_title": "Buyer"}, [])
    assert not contact_says_something({"job_title": "Buyer"})
    assert contact_says_something({"phone": "+92 51 1"})


def test_the_starting_categories_are_haiders_list() -> None:
    assert BUILT_IN_CATEGORIES == (
        "hardware",
        "software",
        "services",
        "maintenance",
        "telecom",
        "consulting",
    )
