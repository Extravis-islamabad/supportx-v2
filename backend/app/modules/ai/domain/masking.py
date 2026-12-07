"""Personal data masked before a model sees it, restored after (REQ-AI-018). Pure.

Masked: IP addresses, card numbers (Luhn-checked), national ID numbers in the common regional
formats, and the names the caller knows are on the record (the requester, technicians, people
mentioned). Each distinct value becomes a stable placeholder such as `⟦PERSON_1⟧`, the same value
always the same placeholder within one call, so the model can still refer to "the same person".
The result is restored before anyone sees it.

Contact details are never sent to any model, whatever the masking setting (D-207): every e-mail
address and phone number becomes a fixed `⟦EMAIL⟧` or `⟦PHONE⟧` that is never restored, in a
masked call (`mask`) and in an unmasked local one (`strip_contacts`) alike.

Fields marked sensitive in the field designer and tenant-defined patterns join through
`extra_values` and `extra_patterns` when those settings exist.
"""

import ipaddress
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from functools import partial

OPEN, CLOSE = "⟦", "⟧"
# Contact details removed (D-207): fixed, never numbered, never restored, so the model can't put
# them back and `scrub` takes any it repeats out of the answer.
EMAIL_REMOVED = f"{OPEN}EMAIL{CLOSE}"
_SENSITIVE = f"{OPEN}SENSITIVE_"  # a tenant pattern's or sensitive value's placeholder
PHONE_REMOVED = f"{OPEN}PHONE{CLOSE}"

# Any script and a domain with or without a dot (ali@intranet, علي@مثال.مصر): lane B, #750.
_EMAIL = re.compile(r"[\w.%+-]+@[\w-]+(?:\.[\w-]+)*")
_IPV4 = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b")
# IPv6 candidates (with :: compression), kept only when they parse as an address.
_IPV6 = re.compile(r"(?<![\w:])[0-9A-Fa-f]{0,4}(?::[0-9A-Fa-f]{0,4}){2,7}(?![\w:])")
# Pakistan CNIC 12345-1234567-1, UAE Emirates ID 784-1990-1234567-1, Saudi ID 1/2 + 9 digits.
_NATIONAL_ID = re.compile(r"\b(?:\d{5}-\d{7}-\d|784-\d{4}-\d{7}-\d|[12]\d{9})\b")
# 13 to 19 digits, optionally grouped by spaces or dashes; kept only when the Luhn check passes.
_CARD = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")
# International or local phone numbers: at least 7 digits, with + ( ) - . and spaces between.
_PHONE = re.compile(r"(?<![\w+])\+?\(?\d[\d ()\-.]{6,}\d(?!\w)")


# Shapes the phone pattern also matches that are no phone: an IPv4 address and a date
# (2026-12-04, 04.12.2026, 2026.12.04).
_NOT_PHONE = re.compile(
    r"(?:\d{1,3}\.){3}\d{1,3}|\d{4}[-.]\d{1,2}[-.]\d{1,2}|\d{1,2}[-.]\d{1,2}[-.]\d{4}"
)


_CARD_DIGITS = range(13, 20)  # a card number has 13 to 19 digits
_PHONE_MIN_DIGITS = 7
_NAME_MIN_LENGTH = 2
_LUHN_FOLD = 9


def _luhn(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2 == 1:
            value *= 2
            if value > _LUHN_FOLD:
                value -= _LUHN_FOLD
        total += value
    return total % 10 == 0


@dataclass
class _Masker:
    by_value: dict[tuple[str, str], str] = field(default_factory=dict)
    counters: dict[str, int] = field(default_factory=dict)

    def placeholder(self, kind: str, value: str) -> str:
        key = (kind, value)
        found = self.by_value.get(key)
        if found is None:
            self.counters[kind] = self.counters.get(kind, 0) + 1
            found = f"{OPEN}{kind}_{self.counters[kind]}{CLOSE}"
            self.by_value[key] = found
        return found

    def values(self) -> dict[str, str]:
        return {placeholder: value for (_, value), placeholder in self.by_value.items()}


def _replace(masker: _Masker, kind: str, match: re.Match[str]) -> str:
    return masker.placeholder(kind, match.group(0))


def mask(
    texts: Sequence[str],
    *,
    names: Iterable[str] = (),
    extra_values: Iterable[str] = (),
    extra_patterns: Iterable[re.Pattern[str]] = (),
) -> tuple[list[str], dict[str, str]]:
    """Mask every text with one shared set of placeholders; returns the texts and the values."""
    masker = _Masker()

    def literal(kind: str, values: Iterable[str]) -> list[tuple[str, re.Pattern[str]]]:
        # Longest first, so "Ali Raza" is masked before "Ali".
        wanted = sorted(
            {v.strip() for v in values if len(v.strip()) >= _NAME_MIN_LENGTH}, key=len, reverse=True
        )
        return [(kind, re.compile(rf"(?<!\w){re.escape(v)}(?!\w)", re.IGNORECASE)) for v in wanted]

    def ipv6(match: re.Match[str]) -> str:
        try:
            ipaddress.IPv6Address(match.group(0))
        except ValueError:
            return match.group(0)
        return masker.placeholder("IP", match.group(0))

    def card(match: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", match.group(0))
        if len(digits) in _CARD_DIGITS and _luhn(digits):
            return masker.placeholder("CARD", match.group(0))
        return match.group(0)

    rules: list[tuple[str, re.Pattern[str]]] = [
        *literal("PERSON", names),
        *literal("SENSITIVE", extra_values),
        *(("SENSITIVE", pattern) for pattern in extra_patterns),
        ("NATIONAL_ID", _NATIONAL_ID),
        ("IP", _IPV4),
    ]
    out: list[str] = []
    for text in texts:
        # E-mail first, so a name inside an address is never masked on its own.
        result = _EMAIL.sub(EMAIL_REMOVED, _unplanted(text))
        for kind, pattern in rules:
            result = pattern.sub(partial(_replace, masker, kind), result)
        result = _IPV6.sub(ipv6, result)
        result = _CARD.sub(card, result)
        out.append(_PHONE.sub(_phone_removed, result))
    return out, _contacts_never_restored(masker.values())


def _contacts_never_restored(values: dict[str, str]) -> dict[str, str]:
    """D-207 over a tenant's own patterns (REQ-AI-019): they add masking, never weaken it.

    A tenant pattern or sensitive value runs before phone numbers are removed, so it may capture
    an e-mail address or phone number as a `⟦SENSITIVE_n⟧` placeholder. The model only ever sees
    the placeholder; here the value it restores loses its contact details, so they never come
    back either (the marker left in their place is scrubbed from the answer).
    """
    return {
        placeholder: strip_contacts(value) if placeholder.startswith(_SENSITIVE) else value
        for placeholder, value in values.items()
    }


def _unplanted(text: str) -> str:
    """Our own brackets in the text become plain ones (lane B, #188).

    So a person cannot plant "⟦PERSON_1⟧" and have restore fill in someone else's value.
    """
    return text.replace(OPEN, "[").replace(CLOSE, "]")


def _phone_removed(match: re.Match[str]) -> str:
    found = match.group(0)
    digits = re.sub(r"\D", "", found)
    # Never restored, so a date or an IP address mistaken for a phone would be lost for good.
    if len(digits) < _PHONE_MIN_DIGITS or _NOT_PHONE.fullmatch(found):
        return found
    return PHONE_REMOVED


def strip_contacts(text: str) -> str:
    """`text` with every e-mail address and phone number removed, nothing else (D-207).

    For a call that is otherwise unmasked (a local model with masking off): names and the rest go
    as they are, contact details never do. Planted brackets become plain ones, as in `mask`.
    """
    return _PHONE.sub(_phone_removed, _EMAIL.sub(EMAIL_REMOVED, _unplanted(text)))


def without_contacts(text: str) -> str:
    """`text` with its e-mail addresses and phone numbers removed, its placeholders untouched.

    For what a masked model wrote (the log, D-207): its own ⟦…⟧ placeholders stay as they are,
    unlike `strip_contacts`, which neutralises brackets in text that comes in.
    """
    return _PHONE.sub(_phone_removed, _EMAIL.sub(EMAIL_REMOVED, text))


def restore(text: str, values: dict[str, str]) -> str:
    """Put the masked values back (placeholders the model invented are left as they are)."""
    for placeholder, value in values.items():
        text = text.replace(placeholder, value)
    return text


# A placeholder-like token left after restore: one the model invented or copied, never filled.
_TOKEN = f"{OPEN}[^{OPEN}{CLOSE}\\s]{{0,40}}{CLOSE}"
# At a line's start (after any bullet), the token and the spaces after it go together.
_LEADING = re.compile(f"(?m)^([ \\t]*(?:[-*•][ \\t]+)?){_TOKEN}[ \\t]*")
# A token with the spaces around it: one space stays between the words it separated, none before
# punctuation (lane B, #713: only where a token went, never a deliberate double space elsewhere).
_LEFTOVER = re.compile(f"(?P<pre>[ \\t]*){_TOKEN}(?P<post>[ \\t]*)")


def _gap(match: re.Match[str]) -> str:
    pre, post = match.group("pre"), match.group("post")
    if pre and post:
        return " "
    return post if not pre else ""


def scrub(text: str) -> str:
    """Take out every placeholder restore could not fill, and any stray bracket (never shown)."""
    if OPEN not in text and CLOSE not in text:
        return text
    cleaned = _LEFTOVER.sub(_gap, _LEADING.sub(r"\1", text))
    return cleaned.replace(OPEN, "").replace(CLOSE, "")
