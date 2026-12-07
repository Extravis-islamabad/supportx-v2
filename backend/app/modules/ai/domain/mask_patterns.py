r"""A tenant's own masking patterns (REQ-AI-019; WP-059a S2b). Pure.

A bank's account numbers, a customer ID format: patterns the admin adds, masked in every AI call
like the built-in kinds (placeholder `⟦SENSITIVE_n⟧`), and tested on sample text before saving.

Patterns run in the request path, so only a safe subset of regular expressions is accepted
(the coordinator's Q5: restricted syntax, no new dependency):
- at most `PATTERN_MAX` characters;
- no back-references (`\\1`, `(?P=name)`), no look-behind, no inline flags;
- no repeated group that holds a repeat, a choice or another group (`(a+)+`, `(a|aa)+`,
  `((a))+`): the shapes behind catastrophic backtracking (lane B's review of #669);
- at most one unbounded repeat (`*`, `+`, `{n,}`): `\\d+\\d+x` is polynomial, but hangs;
- a counted repeat `{n,m}` up to 64;
- it must compile and must not match the empty string.
`problems` names each reason with a labelled code; an unsafe pattern is never saved.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.modules.ai.domain.masking import EMAIL_REMOVED, PHONE_REMOVED

PATTERN_MAX = 200
NAME_MAX = 80
PATTERNS_MAX = 50  # per tenant
SAMPLE_MAX = 2000

_BACKREF = re.compile(r"\\[1-9]|\(\?P=")
_LOOKBEHIND = re.compile(r"\(\?<[=!]")
_INLINE_FLAGS = re.compile(r"\(\?[aiLmsux]")
# One: two adjacent unbounded repeats (`\\d+\\d+x`) hung on 24k characters in lane C's timing run;
# a single one is quadratic at worst (0.36 s at 24k). Bank ID formats use counted repeats.
UNBOUNDED_MAX = 1
COUNT_MAX = 64
_COUNTED = re.compile(r"\{(\d*)(,?)(\d*)\}")


@dataclass
class _Group:
    risky: bool = False  # holds a repeat, a choice (|) or another group


def _repeat_at(pattern: str, i: int) -> tuple[int, bool, bool, bool] | None:
    """The repeat at `i`: (its length, more than once, unbounded, variable width), else None.

    An exact count (`{4}`) has one width, so it cannot backtrack inside a repeated group.
    """
    if i >= len(pattern):
        return None
    char = pattern[i]
    if char in "*+":
        return 1, True, True, True
    if char == "?":
        return 1, False, False, True
    found = _COUNTED.match(pattern, i) if char == "{" else None
    if found is None or not (found.group(1) or found.group(3)):
        return None  # a literal brace
    low, comma, high = found.group(1), found.group(2), found.group(3)
    unbounded = bool(comma) and not high
    top = int(high or low or 0) if not unbounded else int(low or 0)
    exact = not comma
    return len(found.group(0)), unbounded or top > 1, unbounded, not exact


def _shape_problems(pattern: str) -> set[str]:  # noqa: C901, PLR0912 - one pass of a small scanner
    """The backtracking shapes, read in one pass (escapes and character classes skipped)."""
    found: set[str] = set()
    stack: list[_Group] = []
    unbounded = 0
    i = 0
    while i < len(pattern):
        char = pattern[i]
        closed: _Group | None = None
        if char == "\\":
            i += 2
        elif char == "[":
            i += 1
            if i < len(pattern) and pattern[i] == "^":
                i += 1
            if i < len(pattern) and pattern[i] == "]":
                i += 1
            while i < len(pattern) and pattern[i] != "]":
                i += 2 if pattern[i] == "\\" else 1
            i += 1
        elif char == "(":
            if stack:
                stack[-1].risky = True
            stack.append(_Group())
            i += 1
        elif char == ")":
            closed = stack.pop() if stack else _Group()
            i += 1
        else:
            if char == "|" and stack:
                stack[-1].risky = True
            i += 1
        repeat = None if char in "(|" else _repeat_at(pattern, i)
        if repeat is None:
            continue
        length, many, endless, variable = repeat
        if endless:
            unbounded += 1
        top = _COUNTED.match(pattern, i)
        if top and max(int(top.group(1) or 0), int(top.group(3) or 0)) > COUNT_MAX:
            found.add("ai_mask_pattern_repeat_too_large")
        if closed is not None and many and closed.risky:
            found.add("ai_mask_pattern_nested_quantifier")
        if stack and variable:
            stack[-1].risky = True
        i += length
        if i < len(pattern) and pattern[i] in "?+":  # lazy or possessive
            i += 1
    if unbounded > UNBOUNDED_MAX:
        found.add("ai_mask_pattern_too_many_repeats")
    return found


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
    found += [PatternProblem(code) for code in sorted(_shape_problems(pattern))]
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


def kinds_of(values: dict[str, str], texts: Sequence[str] = ()) -> dict[str, int]:
    """How many values of each kind were masked, from the placeholders (`⟦PERSON_2⟧` → PERSON).

    For the masking report (REQ-AI-019 AC2): counts only, never the values. E-mail addresses and
    phone numbers are removed, not masked (D-207), so they leave no restore value: they are
    counted from their fixed markers in the masked `texts` instead.
    """
    counts: dict[str, int] = {}
    for placeholder in values:
        kind = placeholder.strip("⟦⟧").rsplit("_", 1)[0]
        counts[kind] = counts.get(kind, 0) + 1
    for kind, marker in (("EMAIL", EMAIL_REMOVED), ("PHONE", PHONE_REMOVED)):
        found = sum(text.count(marker) for text in texts)
        if found:
            counts[kind] = counts.get(kind, 0) + found
    return counts
