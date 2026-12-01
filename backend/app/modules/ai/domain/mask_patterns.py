r"""A tenant's own masking patterns (REQ-AI-019; WP-059a S2b). Pure.

A bank's account numbers, a customer ID format: patterns the admin adds, masked in every AI call
like the built-in kinds (placeholder `⟦SENSITIVE_n⟧`), and tested on sample text before saving.

Patterns run in the request path, so only a safe subset of regular expressions is accepted
(the coordinator's Q5: restricted syntax, no new dependency):
- at most `PATTERN_MAX` characters;
- no back-references (`\\1`, `(?P=name)`), no look-behind, no inline flags;
- no nested quantifiers (`(a+)+`, `(\\d*)*`, `(x{2,})+`): the shapes behind catastrophic
  backtracking;
- it must compile and must not match the empty string.
`problems` names each reason with a labelled code; an unsafe pattern is never saved.
"""

import re
from dataclasses import dataclass

PATTERN_MAX = 200
NAME_MAX = 80
PATTERNS_MAX = 50  # per tenant
SAMPLE_MAX = 2000

_BACKREF = re.compile(r"\\[1-9]|\(\?P=")
_LOOKBEHIND = re.compile(r"\(\?<[=!]")
_INLINE_FLAGS = re.compile(r"\(\?[aiLmsux]")
# A group whose body has a quantifier, itself followed by a quantifier: (…+)+, (…*){2,} …
_NESTED = re.compile(r"\((?:[^()\\]|\\.)*[+*}](?:[^()\\]|\\.)*\)\s*[+*{?]")


@dataclass(frozen=True)
class PatternProblem:
    """Why a pattern cannot be saved (a labelled code)."""

    code: str


def problems(pattern: str) -> list[PatternProblem]:
    """Every reason this pattern is refused; empty when it is safe to use."""
    if not pattern.strip():
        return [PatternProblem("ai_mask_pattern_empty")]
    if len(pattern) > PATTERN_MAX:
        return [PatternProblem("ai_mask_pattern_too_long")]
    found: list[PatternProblem] = []
    if _BACKREF.search(pattern):
        found.append(PatternProblem("ai_mask_pattern_backreference"))
    if _LOOKBEHIND.search(pattern) or _INLINE_FLAGS.search(pattern):
        found.append(PatternProblem("ai_mask_pattern_unsupported"))
    if _NESTED.search(pattern):
        found.append(PatternProblem("ai_mask_pattern_nested_quantifier"))
    if found:
        return found
    try:
        compiled = re.compile(pattern)
    except re.error:
        return [PatternProblem("ai_mask_pattern_invalid")]
    if compiled.fullmatch("") is not None:
        return [PatternProblem("ai_mask_pattern_matches_empty")]
    return []


def compiled(patterns: list[str]) -> list[re.Pattern[str]]:
    """The safe ones, compiled (a stored pattern is re-checked: never trusted blindly)."""
    return [re.compile(p) for p in patterns if not problems(p)]


def kinds_of(values: dict[str, str]) -> dict[str, int]:
    """How many values of each kind were masked, from the placeholders (`⟦EMAIL_2⟧` → EMAIL).

    For the masking report (REQ-AI-019 AC2): counts only, never the values.
    """
    counts: dict[str, int] = {}
    for placeholder in values:
        kind = placeholder.strip("⟦⟧").rsplit("_", 1)[0]
        counts[kind] = counts.get(kind, 0) + 1
    return counts
