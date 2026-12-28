"""Vendor fields and their rules (REQ-PUR-001), pure: no I/O."""

import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from datetime import date
from enum import StrEnum
from typing import Any

NAME_MAX = 200
TEXT_MAX = 2000
SHORT_MAX = 120
URL_MAX = 300
EMAIL_MAX = 254

CURRENCY = re.compile(r"^[A-Z]{3}$")
# One address, plainly shaped: the mail module checks deliverability when it sends.
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE = re.compile(r"^[0-9+()\-.\s]{3,40}$")
WEBSITE = re.compile(r"^https?://[^\s]+$", re.IGNORECASE)

# The text fields, with their limits; blank text is stored as NULL.
TEXT_FIELDS: Mapping[str, int] = {
    "contact_person": SHORT_MAX,
    "address": TEXT_MAX,
    "description": TEXT_MAX,
    "email": EMAIL_MAX,
    "phone": SHORT_MAX,
    "fax": SHORT_MAX,
    "website": URL_MAX,
}
FIELDS = ("name", "currency", "is_active", "kind", "owner_id", *TEXT_FIELDS)


class VendorKind(StrEnum):
    """An outside supplier, or an in-house one billing internally (item 34, VMQA-84)."""

    EXTERNAL = "external"
    INTERNAL = "internal"


# Item 34 (Haider Q1): the starting category list, built-ins by label; several per vendor.
BUILT_IN_CATEGORIES = ("hardware", "software", "services", "maintenance", "telecom", "consulting")
CATEGORY_LANGUAGES = ("en", "ar", "ur")
CATEGORY_COLOURS = ("grey", "blue", "teal", "green", "amber", "red", "purple")
CATEGORIES_MAX = 20  # categories on one vendor

# A contact's fields (item 34): several per vendor, one primary; blank text is NULL.
CONTACT_TEXT: Mapping[str, int] = {
    "name": SHORT_MAX,
    "job_title": SHORT_MAX,
    "email": EMAIL_MAX,
    "phone": SHORT_MAX,
    "notes": TEXT_MAX,
}
# What an erasure blanks (Haider Q4): every personal field; is_primary stays.
CONTACT_PERSONAL = ("name", "job_title", "email", "phone", "notes")
CONTACTS_MAX = 50  # contacts on one vendor


@dataclass(frozen=True, slots=True)
class Problem:
    """One refusal: the field, a code (`errors.field.<code>`) and its params."""

    field: str
    code: str
    params: Mapping[str, Any] = dataclass_field(default_factory=dict)


def _text(value: object) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split()) if not isinstance(value, str) else value.strip()
    return text or None


_PATTERNS = {"email": EMAIL, "phone": PHONE, "fax": PHONE, "website": WEBSITE}


def _clean_text_fields(
    values: Mapping[str, Any], cleaned: dict[str, Any], problems: list[Problem]
) -> None:
    for name, limit in TEXT_FIELDS.items():
        if name not in values:
            continue
        text = _text(values[name])
        if text is not None and len(text) > limit:
            problems.append(Problem(name, "value_too_long", {"max": limit}))
            continue
        pattern = _PATTERNS.get(name)
        if text is not None and pattern is not None and not pattern.match(text):
            problems.append(Problem(name, f"invalid_{'phone' if name == 'fax' else name}"))
            continue
        cleaned[name] = text


def clean_vendor(values: Mapping[str, Any]) -> tuple[dict[str, Any], list[Problem]]:
    """The sent fields, trimmed (blank → None), and what is wrong with them."""
    cleaned: dict[str, Any] = {}
    problems: list[Problem] = []
    if "name" in values:
        name = _text(values["name"])
        if name is None:
            problems.append(Problem("name", "required"))
        elif len(name) > NAME_MAX:
            problems.append(Problem("name", "value_too_long", {"max": NAME_MAX}))
        else:
            cleaned["name"] = " ".join(name.split())
    if "currency" in values:
        currency = _text(values["currency"])
        if currency is not None and not CURRENCY.match(currency):
            problems.append(Problem("currency", "invalid_currency"))
        else:
            cleaned["currency"] = currency
    if "is_active" in values:
        cleaned["is_active"] = bool(values["is_active"])
    _clean_kind_and_owner(values, cleaned, problems)
    _clean_text_fields(values, cleaned, problems)
    return cleaned, problems


def _clean_kind_and_owner(
    values: Mapping[str, Any], cleaned: dict[str, Any], problems: list[Problem]
) -> None:
    """Item 34: the vendor's kind (a code) and its manager (an ID; who may be is the service's)."""
    if "kind" in values:
        if values["kind"] not in {k.value for k in VendorKind}:
            problems.append(Problem("kind", "invalid_value"))
        else:
            cleaned["kind"] = str(values["kind"])
    if "owner_id" in values:
        owner = values["owner_id"]
        if owner is not None and not isinstance(owner, uuid.UUID):
            problems.append(Problem("owner_id", "invalid_value"))
        else:
            cleaned["owner_id"] = owner


def clean_contact(
    values: Mapping[str, Any], *, creating: bool
) -> tuple[dict[str, Any], list[Problem]]:
    """A contact's sent fields, trimmed (blank → None), and what is wrong with them.

    A new contact says who or how to reach them: a name, an e-mail or a phone (the service checks
    the same of the result of a change).
    """
    cleaned: dict[str, Any] = {}
    problems: list[Problem] = []
    for name, limit in CONTACT_TEXT.items():
        if name not in values:
            continue
        text = _text(values[name])
        if text is not None and len(text) > limit:
            problems.append(Problem(name, "value_too_long", {"max": limit}))
            continue
        pattern = _PATTERNS.get(name)
        if text is not None and pattern is not None and not pattern.match(text):
            problems.append(Problem(name, f"invalid_{name}"))
            continue
        cleaned[name] = text
    if "is_primary" in values:
        cleaned["is_primary"] = bool(values["is_primary"])
    if creating and not problems and not contact_says_something(cleaned):
        problems.append(Problem("name", "vendor_contact_empty"))
    return cleaned, problems


def contact_says_something(fields: Mapping[str, Any]) -> bool:
    """Whether a contact has a name, an e-mail or a phone (the table's CHECK, as a rule)."""
    return any(fields.get(name) for name in ("name", "email", "phone"))


# --- documents (item 34 S2, Haider Q2: a type, an expiry date and reminders) ------------------


class DocumentType(StrEnum):
    """A vendor document's kind (labels `vendor_document_type.*`)."""

    TRADE_LICENCE = "trade_licence"
    TAX_REGISTRATION = "tax_registration"  # the NTN certificate, named generically
    INSURANCE = "insurance"
    NDA = "nda"
    BANK_LETTER = "bank_letter"
    OTHER = "other"


# Expiry reminders, days before (each sent once per period; the longer ones passed over when a
# document is added late). A procurement setting may override them later.
DOCUMENT_REMINDER_DAYS: tuple[int, ...] = (30, 7)
DOCUMENT_REFERENCE_MAX = SHORT_MAX
DOCUMENTS_MAX = 100  # documents on one vendor
EXPIRING_DAYS = 30  # the "Documents expiring" view: expired, or expiring within this many days


def _day(value: object) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def clean_document(
    values: Mapping[str, Any], *, creating: bool
) -> tuple[dict[str, Any], list[Problem]]:
    """A document's sent fields, trimmed, and what is wrong with them (a type when new)."""
    cleaned: dict[str, Any] = {}
    problems: list[Problem] = []
    if "document_type" in values:
        if values["document_type"] not in {t.value for t in DocumentType}:
            problems.append(Problem("document_type", "invalid_value"))
        else:
            cleaned["document_type"] = str(values["document_type"])
    elif creating:
        problems.append(Problem("document_type", "required"))
    for field, limit in (("reference", DOCUMENT_REFERENCE_MAX), ("notes", TEXT_MAX)):
        if field in values:
            text = _text(values[field])
            if text is not None and len(text) > limit:
                problems.append(Problem(field, "value_too_long", {"max": limit}))
            else:
                cleaned[field] = text
    for field in ("issued_on", "expires_on"):
        if field in values:
            try:
                cleaned[field] = _day(values[field])
            except ValueError:
                problems.append(Problem(field, "invalid_value"))
    return cleaned, problems


def dates_problem(issued_on: date | None, expires_on: date | None) -> Problem | None:
    """An expiry before the issue date (the table's CHECK, as a rule)."""
    if issued_on is not None and expires_on is not None and expires_on < issued_on:
        return Problem("expires_on", "vendor_document_expires_before_issued")
    return None
