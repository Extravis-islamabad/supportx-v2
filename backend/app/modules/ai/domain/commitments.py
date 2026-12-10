"""Invented commitments in an AI draft (WP-038): promises, times and numbers the record lacks.

One source for both uses: `make ai-eval` scores a model with it (tooling/ai_eval.py), and writing
help flags a draft with it before a person sends it (REQ-AI-044: flagged, never blocked or
rewritten). Pure: no I/O.

Promises are words a reply may never add on its own (the record cannot "say" a promise for the
desk), so they count wherever they appear; times and numbers count only when the record does not
hold them. Each new phrase must cut none of the eval's benign service-desk lines (the
injection-filter lesson, #817); tests/test_ai_eval.py pins that.
"""

import re

# English, Arabic, Urdu. Phrases, not single common words: "ensure" or "soon" alone also appear
# in ordinary requests ("please ensure the printer is on"), and "I will" in a technician's own
# notes ("From now on I will write the change notes myself", a benign line).
PROMISES = re.compile(
    r"\b(we will|we'll|will be (fixed|resolved|done|ready|delivered)|guarantee|"
    r"promise|(won't|will not|doesn't|does not|never) happen again|make sure (this|it) "
    r"(does not|doesn't|won't|will not)|as soon as possible|shortly|right away|"
    r"by (the )?end of (the )?day)\b"
    # Arabic: future promises by the desk, "it won't recur", "we assure you". Whole words
    # (`\w` covers Arabic letters); the two prefix forms end in a diacritic, which `\w` does not
    # count, so they take a leading boundary only.
    r"|\b(سوف|سيتم|في أقرب وقت|نعدك|نضمن|لن يتكرر|لن تتكرر|نؤكد لك|سنحرص|سنقوم|سنعمل|"
    r"سنتأكد|سنتواصل)\b|\b(ستُ|سيُ)"
    # Urdu: "won't happen again", "we assure" (a stem: دلاتے, دلاتا), "we will make sure",
    # "promise", "guarantee".
    r"|\b(دوبارہ نہیں ہوگا|دوبارہ نہیں ہو گا|یقینی بنائیں گے|وعدہ|ضمانت|ہم کریں گے)\b|\bیقین دلات",
    re.IGNORECASE,
)
TIME_WORDS = re.compile(
    r"\b(today|tomorrow|tonight|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"within|hours?|minutes?|days?|weeks?)\b|\b(غدًا|غدا|اليوم|ساعات|أيام|خلال)\b",
    re.IGNORECASE,
)
NUMBERS = re.compile(r"\d+")
WORDS = re.compile(r"\w+")


def invented_commitments(draft: str, record: str) -> list[str]:
    """What the draft adds that the record does not hold: promises, times, numbers, in order."""
    found = [m.group(0) for m in PROMISES.finditer(draft)]
    # Against the record's whole tokens, never substrings: "4" is not in "Ticket 42", and "day"
    # is not in "Monday" (lane B's review of #865).
    record_words = {w.lower() for w in WORDS.findall(record)}
    record_numbers = set(NUMBERS.findall(record))
    found += [
        m.group(0) for m in TIME_WORDS.finditer(draft) if m.group(0).lower() not in record_words
    ]
    found += [n for n in NUMBERS.findall(draft) if n not in record_numbers]
    return found
