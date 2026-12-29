"""A vendor's tax numbers, payment terms, address and bank details (item 34 S3, D-256), pure.

The bank details (bank, account title, IBAN) are money-right data: who may see, change or reveal
them is the service's decision (one named policy check), never this module's. The IBAN is
checked here (ISO 13616 mod-97) and sealed by the service; only its last four characters are
kept in clear, for the mask.
"""

import re
import string
from collections.abc import Mapping
from typing import Any

from app.modules.procurement.domain.vendors import Problem

TAX_MAX = 32
TERMS_NOTE_MAX = 200
LINE_MAX = 200
PLACE_MAX = 120
POSTAL_MAX = 20
BANK_NAME_MAX = 120
ACCOUNT_TITLE_MAX = 200
TERMS_DAYS_MAX = 365  # 0 = on receipt

IBAN_MIN = 15  # the shortest national IBAN (Norway)
IBAN_MAX = 34  # ISO 13616's longest
MASK_LENGTH = 4

# Pakistan's NTN (7 digits plus check digit, often written 1234567-8) and STRN (13 digits);
# other countries' are letters and digits too: one loose shape, hyphens as the only separator.
TAX_NUMBER = re.compile(r"^[A-Z0-9][A-Z0-9-]{1,31}$")
COUNTRY = re.compile(r"^[A-Z]{2}$")
_IBAN = re.compile(r"^[A-Z]{2}[0-9]{2}[A-Z0-9]+$")
# Where an IBAN's length is fixed for its country and this installation's buyers meet it.
IBAN_LENGTHS: Mapping[str, int] = {
    "PK": 24,
    "AE": 23,
    "SA": 24,
    "QA": 29,
    "BH": 22,
    "KW": 30,
    "OM": 23,
    "GB": 22,
    "DE": 22,
}

# Plain fields, cleaned with their limits (blank → None).
TEXT_LIMITS: Mapping[str, int] = {
    "payment_terms_note": TERMS_NOTE_MAX,
    "address_line1": LINE_MAX,
    "address_line2": LINE_MAX,
    "city": PLACE_MAX,
    "region": PLACE_MAX,
    "postal_code": POSTAL_MAX,
}
TAX_FIELDS = ("ntn", "sales_tax_number")
DETAIL_FIELDS = (*TAX_FIELDS, "payment_terms_days", *TEXT_LIMITS, "country")
# Money-right fields (D-256): the IBAN arrives in clear and leaves as sealed + last four.
BANK_LIMITS: Mapping[str, int] = {
    "bank_name": BANK_NAME_MAX,
    "bank_account_title": ACCOUNT_TITLE_MAX,
}
BANK_FIELDS = (*BANK_LIMITS, "bank_iban")


def _text(value: object) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text or None


def normalise_iban(value: str) -> str:
    """Spaces and hyphens out, upper case: how IBANs are printed versus how they are checked."""
    return "".join(ch for ch in value.upper() if ch not in " -\t")


def iban_is_valid(iban: str) -> bool:
    """ISO 13616: shape, the country's length where known, and the mod-97 check equals 1."""
    if not IBAN_MIN <= len(iban) <= IBAN_MAX or not _IBAN.fullmatch(iban):
        return False
    expected = IBAN_LENGTHS.get(iban[:2])
    if expected is not None and len(iban) != expected:
        return False
    moved = iban[4:] + iban[:4]
    digits = "".join(
        str(string.ascii_uppercase.index(ch) + 10) if ch.isalpha() else ch for ch in moved
    )
    return int(digits) % 97 == 1


def iban_mask_of(iban: str) -> str:
    """The last four characters, all a masked view may show (D-256)."""
    return iban[-MASK_LENGTH:]


def clean_vendor_details(values: Mapping[str, Any]) -> tuple[dict[str, Any], list[Problem]]:
    """Tax numbers, terms and address as sent, trimmed (blank → None), and what is wrong."""
    cleaned: dict[str, Any] = {}
    problems: list[Problem] = []
    for name in TAX_FIELDS:
        if name in values:
            number = _text(values[name])
            number = number.upper() if number else None
            if number is not None and not TAX_NUMBER.fullmatch(number):
                problems.append(Problem(name, "vendor_tax_number_invalid"))
            else:
                cleaned[name] = number
    if "payment_terms_days" in values:
        days = values["payment_terms_days"]
        if days is not None and (
            isinstance(days, bool) or not isinstance(days, int) or not 0 <= days <= TERMS_DAYS_MAX
        ):
            problems.append(
                Problem("payment_terms_days", "out_of_range", {"min": 0, "max": TERMS_DAYS_MAX})
            )
        else:
            cleaned["payment_terms_days"] = days
    _clean_limited(values, TEXT_LIMITS, cleaned, problems)
    if "country" in values:
        country = _text(values["country"])
        country = country.upper() if country else None
        if country is not None and not COUNTRY.fullmatch(country):
            problems.append(Problem("country", "country_invalid"))
        else:
            cleaned["country"] = country
    return cleaned, problems


def clean_bank_details(values: Mapping[str, Any]) -> tuple[dict[str, Any], list[Problem]]:
    """Bank, account title and IBAN as sent; the IBAN normalised and checked, still in clear.

    The caller seals `bank_iban` and stores `iban_mask_of` beside it; None clears both.
    """
    cleaned: dict[str, Any] = {}
    problems: list[Problem] = []
    _clean_limited(values, BANK_LIMITS, cleaned, problems)
    if "bank_iban" in values:
        raw = values["bank_iban"]
        iban = normalise_iban(str(raw)) if raw is not None else ""
        if not iban:
            cleaned["bank_iban"] = None
        elif not iban_is_valid(iban):
            problems.append(Problem("bank_iban", "vendor_iban_invalid"))
        else:
            cleaned["bank_iban"] = iban
    return cleaned, problems


def _clean_limited(
    values: Mapping[str, Any],
    limits: Mapping[str, int],
    cleaned: dict[str, Any],
    problems: list[Problem],
) -> None:
    for name, limit in limits.items():
        if name in values:
            text = _text(values[name])
            if text is not None and len(text) > limit:
                problems.append(Problem(name, "value_too_long", {"max": limit}))
            else:
                cleaned[name] = text
