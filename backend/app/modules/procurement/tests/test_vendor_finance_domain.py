"""Vendor tax, terms, address and bank detail rules (item 34 S3, D-256), no I/O."""

import pytest

from app.modules.procurement.domain.vendor_finance import (
    TERMS_DAYS_MAX,
    clean_bank_details,
    clean_vendor_details,
    iban_is_valid,
    iban_mask_of,
    normalise_iban,
)

# The published example IBANs (ISO 13616 registry and the State Bank of Pakistan's format).
PK = "PK36SCBL0000001123456702"
GB = "GB82WEST12345698765432"
DE = "DE89370400440532013000"


@pytest.mark.parametrize("iban", [PK, GB, DE])
def test_published_examples_pass_the_check(iban: str) -> None:
    assert iban_is_valid(iban)


@pytest.mark.parametrize(
    "iban",
    [
        "PK36SCBL0000001123456703",  # one digit off: mod-97 fails
        "PK36SCBL000000112345670",  # Pakistan's IBANs are 24 characters
        "GB82WEST1234569876543X",  # wrong check
        "1234567890123456",  # no country
        "PK36",  # too short
        "PK36SCBL00000011234567020000000000000",  # longer than any IBAN
        "PK36SCBL00000011234567@2",
    ],
)
def test_wrong_ibans_are_refused(iban: str) -> None:
    assert not iban_is_valid(iban)


def test_printed_form_is_normalised_before_the_check() -> None:
    assert normalise_iban("pk36 scbl-0000 0011 2345 6702") == PK


def test_the_mask_keeps_only_the_last_four() -> None:
    assert iban_mask_of(PK) == "6702"


def test_bank_details_are_cleaned_and_the_iban_checked() -> None:
    cleaned, problems = clean_bank_details(
        {"bank_name": "  Example  Bank ", "bank_account_title": "Acme Ltd", "bank_iban": PK.lower()}
    )
    assert problems == []
    assert cleaned == {
        "bank_name": "Example Bank",
        "bank_account_title": "Acme Ltd",
        "bank_iban": PK,
    }


def test_a_blank_iban_clears_it_and_a_wrong_one_is_named() -> None:
    assert clean_bank_details({"bank_iban": "  "}) == ({"bank_iban": None}, [])
    assert clean_bank_details({"bank_iban": None}) == ({"bank_iban": None}, [])
    _, problems = clean_bank_details({"bank_iban": "PK00SCBL0000001123456702"})
    assert [(p.field, p.code) for p in problems] == [("bank_iban", "vendor_iban_invalid")]


def test_only_the_bank_fields_sent_are_cleaned() -> None:
    assert clean_bank_details({"bank_name": None}) == ({"bank_name": None}, [])


def test_details_are_trimmed_upper_cased_where_codes() -> None:
    cleaned, problems = clean_vendor_details(
        {
            "ntn": " 1234567-8 ",
            "sales_tax_number": "",
            "payment_terms_days": 30,
            "payment_terms_note": " 50% advance ",
            "address_line1": "Plot 12,  Street 4",
            "city": "Islamabad",
            "country": "pk",
        }
    )
    assert problems == []
    assert cleaned == {
        "ntn": "1234567-8",
        "sales_tax_number": None,
        "payment_terms_days": 30,
        "payment_terms_note": "50% advance",
        "address_line1": "Plot 12, Street 4",
        "city": "Islamabad",
        "country": "PK",
    }


def test_wrong_details_are_named() -> None:
    _, problems = clean_vendor_details(
        {
            "ntn": "#bad",
            "payment_terms_days": TERMS_DAYS_MAX + 1,
            "postal_code": "x" * 21,
            "country": "PAK",
        }
    )
    assert {(p.field, p.code) for p in problems} == {
        ("ntn", "vendor_tax_number_invalid"),
        ("payment_terms_days", "out_of_range"),
        ("postal_code", "value_too_long"),
        ("country", "country_invalid"),
    }


@pytest.mark.parametrize("days", [-1, True, "30", 1.5])
def test_terms_must_be_whole_days_in_range(days: object) -> None:
    _, problems = clean_vendor_details({"payment_terms_days": days})
    assert [p.code for p in problems] == ["out_of_range"]


def test_terms_and_country_may_be_cleared() -> None:
    assert clean_vendor_details({"payment_terms_days": None, "country": None}) == (
        {"payment_terms_days": None, "country": None},
        [],
    )
