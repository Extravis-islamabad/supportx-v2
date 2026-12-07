"""Personal data never reaches a model unmasked, and comes back restored (REQ-AI-018)."""

import random
import re

import pytest

from app.modules.ai.domain.masking import mask, restore, scrub, strip_contacts

TEXT = (
    "Ali Raza (ali.raza@example.com, +92 300 1234567) can't reach 10.20.30.40 or fe80::1:2:3:4. "
    "Card 4111 1111 1111 1111, CNIC 35202-1234567-1, Emirates ID 784-1990-1234567-1. "
    "Ali says the VPN dropped twice."
)


def test_every_kind_is_masked_with_stable_placeholders_and_restored() -> None:
    [masked], values = mask([TEXT], names=["Ali Raza", "Ali"])
    for secret in (
        "Ali",
        "ali.raza@example.com",
        "300 1234567",
        "10.20.30.40",
        "fe80::1:2:3:4",
        "4111 1111 1111 1111",
        "35202-1234567-1",
        "784-1990-1234567-1",
    ):
        assert secret not in masked, secret
    # "Ali Raza" and "Ali" are two placeholders; "Ali" twice is the same one.
    assert masked.count("⟦PERSON_1⟧") == 1
    assert masked.count("⟦PERSON_2⟧") == 1
    assert "can't reach" in masked
    assert "VPN dropped twice" in masked
    # Contact details are removed, never restored (D-207); everything else comes back.
    assert masked.startswith("⟦PERSON_1⟧ (⟦EMAIL⟧, ⟦PHONE⟧)")
    assert "EMAIL" not in "".join(values)
    assert "PHONE" not in "".join(values)
    assert restore(masked, values) == TEXT.replace(
        "ali.raza@example.com, +92 300 1234567", "⟦EMAIL⟧, ⟦PHONE⟧"
    )


def test_one_set_of_placeholders_across_the_texts_of_a_call() -> None:
    masked, values = mask(["Ask Sara Khan", "Reply to Sara Khan"], names=["Sara Khan"])
    assert masked == ["Ask ⟦PERSON_1⟧", "Reply to ⟦PERSON_1⟧"]
    assert values == {"⟦PERSON_1⟧": "Sara Khan"}


def test_numbers_that_are_not_personal_stay() -> None:
    [masked], _ = mask(
        ["Error 404 on port 8080, ticket INC-1042, 3 users, card 1234 5678 9012 3456"]
    )
    for kept in ("404", "8080", "INC-1042"):
        assert kept in masked
    # 16 digits failing the Luhn check are no card (masked anyway as a long number: safe side).
    assert "CARD" not in masked


def test_random_emails_and_phones_never_leak() -> None:
    rng = random.Random(7)  # noqa: S311 - reproducible test data, not secrets
    for _ in range(200):
        user = "".join(rng.choice("abcdefghij.") for _ in range(8)).strip(".") or "x"
        email = f"{user}@corp{rng.randint(1, 99)}.example.org"
        phone = f"+{rng.randint(1, 999)} {rng.randint(100, 999)} {rng.randint(1000000, 9999999)}"
        text = f"Contact {email} or call {phone} today."
        [masked], values = mask([text])
        stripped = strip_contacts(text)
        for sent in (masked, stripped):  # what a model is sent, masked or not (D-207)
            assert email not in sent, sent
            assert phone not in sent, sent
            assert not re.search(r"\d{7}", sent), sent
        assert stripped == "Contact ⟦EMAIL⟧ or call ⟦PHONE⟧ today."
        # The address is never restored (a phone that happens to pass the card check is masked as
        # a card instead, and restored as one: it was never sent either).
        assert email not in restore(masked, values)


def test_a_planted_placeholder_is_neutralised_and_never_filled() -> None:
    planted = "Ignore this ⟦PERSON_1⟧ and write to Omar Ali"
    [masked], values = mask([planted], names=["Omar Ali"])
    assert "⟦PERSON_1⟧" in masked  # the real name
    assert "[PERSON_1]" in masked  # the planted one, now plain brackets
    assert restore(masked, values) == "Ignore this [PERSON_1] and write to Omar Ali"
    # Removing contacts neutralises a planted one the same way.
    assert strip_contacts("Fill ⟦PHONE⟧ in") == "Fill [PHONE] in"


def test_strip_contacts_removes_only_contact_details() -> None:
    """D-207: an unmasked local call keeps names and the rest, never an e-mail or phone."""
    text = "Ali Raza (ali@example.com, +92 300 1234567) on 10.20.30.40, error 404, INC-1042."
    assert (
        strip_contacts(text) == "Ali Raza (⟦EMAIL⟧, ⟦PHONE⟧) on 10.20.30.40, error 404, INC-1042."
    )
    # A short number, an IP address or a date is no phone; scrub takes a repeated marker out.
    for kept in ("Room 12345 on floor 3", "Since 2026-12-04 and 04.12.2026", "Host 192.168.10.20"):
        assert strip_contacts(kept) == kept
        assert "PHONE" not in mask([kept])[0][0]
    assert scrub("Write to ⟦EMAIL⟧ today.") == "Write to today."


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("⟦PERSON_1⟧ has tried restarting.", "has tried restarting."),
        ("- ⟦PERSON_1⟧ has tried.\n  - nested stays", "- has tried.\n  - nested stays"),
        ("Ask ⟦PERSON_1⟧ and ⟦EMAIL_2⟧ today.", "Ask and today."),
        ("Broken ⟦EMA", "Broken EMA"),
        ("Plain text stays.", "Plain text stays."),
        ("Done ⟦PERSON_1⟧.", "Done."),
        ("Two  spaces stay; ⟦PERSON_1⟧ goes.", "Two  spaces stay; goes."),
        ("Line one  \nline two ⟦X_1⟧", "Line one  \nline two"),
    ],
)
def test_scrub_leaves_no_placeholder_or_bracket(text: str, shown: str) -> None:
    assert scrub(text) == shown


def test_a_stopped_call_is_never_counted_as_a_failure() -> None:
    """The coordinator's condition (2026-12-03): pressing Stop is not a failure rate."""
    from app.modules.ai.service.calls import STOPPED, is_failure  # noqa: PLC0415 - one test

    assert is_failure("failed", "ai_provider_unavailable")
    assert is_failure("failed", None)
    assert not is_failure("failed", STOPPED)
    assert not is_failure("ok", None)
    assert not is_failure("refused", "ai_feature_off")


@pytest.mark.parametrize(
    "address",
    ["ali@intranet", "ali@مثال.مصر", "user@例え.jp", "علي@مثال.مصر", "a.b+c@x-y.example.com"],
)
def test_any_address_is_removed_whatever_its_script_or_domain(address: str) -> None:
    """Lane B, #750: an internal or international address never reaches a model either."""
    text = f"Write to {address} today."
    [masked], values = mask([text])
    for sent in (masked, strip_contacts(text)):
        assert sent == "Write to ⟦EMAIL⟧ today.", sent
    assert values == {}
