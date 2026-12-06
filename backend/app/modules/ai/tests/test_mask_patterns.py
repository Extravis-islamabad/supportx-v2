"""A tenant's masking patterns: only safe ones are accepted (REQ-AI-019; WP-059a S2b). Pure."""

import time

import pytest

from app.modules.ai.domain.mask_patterns import PATTERN_MAX, compiled, kinds_of, problems
from app.modules.ai.domain.masking import mask


@pytest.mark.parametrize(
    "pattern",
    [
        r"\bACC-\d{8}\b",
        r"\b[A-Z]{2}\d{6}\b",
        r"PK\d{2}[A-Z]{4}\d{16}",
        r"\bCUST-[0-9]{5}\b",
        r"\b(?:ACC|ACCT)-\d{8}\b",  # a choice, not repeated
        r"\b(?:\d{4}-){3}\d{4}\b",  # a counted group of plain parts
        r"\bREF[(|)*+]\d{6}",  # special characters in a class are plain
        r"\bID\{\d{6}\}",  # escaped braces
    ],
)
def test_ordinary_id_formats_are_accepted(pattern: str) -> None:
    assert problems(pattern) == []


@pytest.mark.parametrize(
    ("pattern", "code"),
    [
        ("", "ai_mask_pattern_empty"),
        ("a" * (PATTERN_MAX + 1), "ai_mask_pattern_too_long"),
        (r"(\d)\1", "ai_mask_pattern_backreference"),
        (r"(?P<x>a)(?P=x)", "ai_mask_pattern_backreference"),
        (r"(?<=ACC)\d+", "ai_mask_pattern_unsupported"),
        (r"(?i)acc\d+", "ai_mask_pattern_unsupported"),
        (r"(a+)+b", "ai_mask_pattern_nested_quantifier"),
        (r"(\d*)*x", "ai_mask_pattern_nested_quantifier"),
        (r"(x{2,})+", "ai_mask_pattern_nested_quantifier"),
        (r"([a-z]+\d+)*", "ai_mask_pattern_nested_quantifier"),
        # Lane B's review of #669: a choice or a group inside a repeated group, and many repeats.
        (r"(a|aa)+", "ai_mask_pattern_nested_quantifier"),
        (r"(\d|\d\d)*x", "ai_mask_pattern_nested_quantifier"),
        (r"((a+))+", "ai_mask_pattern_nested_quantifier"),
        (r"((ab))+", "ai_mask_pattern_nested_quantifier"),
        (r"(?:a|b){2,}", "ai_mask_pattern_nested_quantifier"),
        (r"\d*\d*\d*\d*\d*x", "ai_mask_pattern_too_many_repeats"),
        (r"\d+\d+x", "ai_mask_pattern_too_many_repeats"),
        (r"[a-z]+@[a-z]+", "ai_mask_pattern_too_many_repeats"),
        (r"\d{1,100}", "ai_mask_pattern_repeat_too_large"),
        (r"x{65}", "ai_mask_pattern_repeat_too_large"),
        (r"[unclosed", "ai_mask_pattern_invalid"),
        (r"\d*", "ai_mask_pattern_matches_empty"),
    ],
)
def test_an_unsafe_or_useless_pattern_is_refused_with_its_reason(pattern: str, code: str) -> None:
    assert code in {p.code for p in problems(pattern)}


def test_a_tenant_pattern_is_masked_like_a_built_in_kind_and_counted_by_kind() -> None:
    texts, values = mask(
        ["Customer CUST-12345 wrote from sara@bank.test about ACC-00112233."],
        names=(),
        extra_patterns=compiled([r"\bCUST-\d{5}\b", r"\bACC-\d{8}\b", r"(a+)+b"]),
    )
    assert "CUST-12345" not in texts[0]
    assert "ACC-00112233" not in texts[0]
    assert "sara@bank.test" not in texts[0]
    # The address is removed, not masked (D-207): counted from its marker, with no value kept.
    assert kinds_of(values, texts) == {"SENSITIVE": 2, "EMAIL": 1}
    assert kinds_of(values) == {"SENSITIVE": 2}


GUARD_ACCEPTED = [
    r"\bACC-\d{8}\b",
    r"\b(?:\d{4}-){3}\d{4}\b",
    r"\d+x",
    r"[a-z]{1,64}@[a-z]{1,64}\.[a-z]{2,6}",
    r"(?:ab){2,}c",
]
# As long as a feature's input limit (24,000 characters): the worst a pattern ever reads.
GUARD_INPUTS = ["a" * 24_000 + "!", "1" * 24_000 + "!", "ab" * 12_000 + "!", "1-" * 12_000]


# A refused shape (nested or overlapping repeats) on these inputs runs for minutes or never ends;
# an accepted one finishes. Some accepted shapes are quadratic in Python's engine (`\d+x` over
# 24,000 digits is a fraction of a second of real work, more on a slow runner), so the bound sits
# far above that and far below any real hang. CPU time, not wall-clock time: a busy CI runner's
# waiting is not the pattern's work (a 1.5 s wall-clock bound dropped queue runs, 2026-12-06).
GUARD_CPU_SECONDS = 10.0


def test_accepted_patterns_stay_fast_on_the_inputs_that_hang_the_refused_shapes() -> None:
    """A CPU-time budget over hostile inputs: every accepted pattern finishes (lane B, #669)."""
    for pattern in GUARD_ACCEPTED:
        assert problems(pattern) == [], pattern
        compiled_pattern = compiled([pattern])[0]
        for text in GUARD_INPUTS:
            started = time.process_time()
            compiled_pattern.search(text)
            spent = time.process_time() - started
            assert spent < GUARD_CPU_SECONDS, (pattern, text[:10], round(spent, 2))


def test_d207_a_tenant_pattern_can_never_bring_an_email_or_phone_back() -> None:
    """D-207 with REQ-AI-019: a tenant's own pattern adds masking, never weakens it.

    A pattern that happens to capture a contact (a "staff line" with a phone number, an address
    after a label) masks it as its placeholder like any value, and its restore never gives the
    contact back: the model never sees it, and neither does the answer."""
    import re  # noqa: PLC0415 - this test only

    from app.modules.ai.domain.masking import mask, restore, scrub  # noqa: PLC0415

    staff_line = re.compile(r"Line: \+?[\d ]{9,}")
    contact = re.compile(r"Contact [\w.@]+")
    text = "Line: +92 300 1234567 and Contact ali@bank.example today. Ref AB-1234."
    [masked], values = mask([text], extra_patterns=[staff_line, contact])
    assert "1234567" not in masked
    assert "ali@bank.example" not in masked
    answer = scrub(restore(masked, values))
    assert "1234567" not in answer
    assert "ali@bank.example" not in answer
    assert "Ref AB-1234" in answer  # nothing else is lost
    for value in values.values():
        assert "1234567" not in value
        assert "@" not in value


def test_d207_a_tenant_pattern_can_never_unmask_a_contact() -> None:
    """The coordinator's #669 condition: a tenant pattern can only add masking. One aimed at the
    contact markers themselves, or at e-mail addresses and phone numbers again, never gets a
    contact back to the model or into the answer: the built-in removal runs first and wins."""
    import re  # noqa: PLC0415 - this test only

    from app.modules.ai.domain.masking import mask, restore, scrub  # noqa: PLC0415

    tries = [
        re.compile(r"⟦EMAIL⟧|⟦PHONE⟧"),  # the markers themselves
        re.compile(r"\S+@\S+"),  # an address again
        re.compile(r"\+?\d[\d ]{6,}\d"),  # a phone number again
    ]
    text = "Write to sara@bank.example or call +92 300 1234567."
    [masked], values = mask([text], extra_patterns=tries)
    answer = scrub(restore(masked, values))
    for secret in ("sara@bank.example", "1234567", "300 1234567"):
        assert secret not in masked
        assert secret not in answer
        assert all(secret not in v for v in values.values())
