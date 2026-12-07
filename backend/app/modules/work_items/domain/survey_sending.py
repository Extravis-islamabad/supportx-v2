"""Sending and answering surveys (survey engine SV2; ADM-073, ADM-076, PRT-012; D-191).

Pure rules, no I/O:

- `decide`: whether a closure sends an invite under the serving definition's rules (every time,
  every Nth, every Nth of a requester, a condition over the record, at most one per requester in
  N days). A skipped closure still moves the Nth counters (said in the admin help).
- `expires_at`: the invite's end, the definition's expiry capped at 14 days (D-191: the rating
  link is valid while the survey is open, up to 14 days).
- `new_token` / `token_hash`: the one-click mail link's token, stored only as its SHA-256.
- `answer_problems` / `normalise`: an answer checked against the invite's own version (never the
  definition as it is now), and split into the level, the coded answers (for reports) and free
  text (kept apart, never granted to reports).
"""

import hashlib
import secrets
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal

from app.shared.conditions import matches

LINK_DAYS_MAX = 14  # D-191
TEXT_ANSWER_MAX = 2000
TOKEN_BYTES = 32

Problem = tuple[str, str]
Skip = Literal["condition_false", "cooldown", "not_nth", "not_a_person"]


@dataclass(frozen=True)
class SendFacts:
    """What one closure brings to the decision."""

    record: Mapping[str, Any]  # RECORD_FACTS: type, template_id, category_id, group_id, ...
    requester_is_person: bool  # an active person who can be reached (portal or mail)
    counter_after: int  # the definition's closure count, this one included
    requester_count_after: int  # this requester's closures for the definition, this one included
    last_invite_at: datetime | None  # the requester's newest invite, any definition


@dataclass(frozen=True)
class Decision:
    """Whether to send, and why not."""

    send: bool
    skip: Skip | None = None


def decide(rules: Mapping[str, Any], facts: SendFacts, now: datetime) -> Decision:
    """Whether this closure sends a survey (the order is fixed: who, what, how often, how soon)."""
    if not facts.requester_is_person:
        return Decision(send=False, skip="not_a_person")
    condition = rules.get("condition")
    if condition is not None and not matches(condition, facts.record):
        return Decision(send=False, skip="condition_false")
    mode, n = rules.get("mode"), int(rules.get("n") or 1)
    if mode == "nth" and facts.counter_after % n != 0:
        return Decision(send=False, skip="not_nth")
    if mode == "nth_requester" and facts.requester_count_after % n != 0:
        return Decision(send=False, skip="not_nth")
    cooldown = int(rules.get("cooldown_days") or 0)
    if (
        cooldown
        and facts.last_invite_at is not None
        and now - facts.last_invite_at < timedelta(days=cooldown)
    ):
        return Decision(send=False, skip="cooldown")
    return Decision(send=True)


def expires_at(sent: datetime, expiry_days: int) -> datetime:
    """The invite's end: the definition's expiry, never more than 14 days (D-191)."""
    return sent + timedelta(days=max(1, min(expiry_days, LINK_DAYS_MAX)))


def new_token() -> tuple[str, str]:
    """A link token and the hash stored for it (the token itself is never stored or logged)."""
    token = secrets.token_urlsafe(TOKEN_BYTES)
    return token, token_hash(token)


def token_hash(token: str) -> str:
    """The stored form of a token (SHA-256, hex)."""
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass(frozen=True)
class Normalised:
    """An answer as it is stored."""

    level: str | None  # the headline rating's scale code
    coded: Sequence[tuple[str, str]]  # (question key, code): options, levels, yes / no
    free_text: Mapping[str, str] = field(default_factory=dict)


def _shown(question: Mapping[str, Any], answers: Mapping[str, Any]) -> bool:
    condition = question.get("show_when")
    if condition is None:
        return True
    return matches(condition, {f"answers.{k}": v for k, v in answers.items()})


def _value_problem(question: Mapping[str, Any], value: Any, scale: set[str]) -> str | None:  # noqa: ANN401, PLR0911 - JSON; one rule per kind
    kind = question.get("kind")
    options = {str(o.get("code")) for o in question.get("options") or []}
    if kind == "rating":
        return None if value in scale else "invalid_choice"
    if kind == "single":
        return None if value in options else "invalid_choice"
    if kind == "multi":
        ok = isinstance(value, list) and value and all(v in options for v in value)
        return None if ok and len(set(value)) == len(value) else "invalid_choice"
    if kind == "yes_no":
        return None if isinstance(value, bool) else "invalid_type"
    if kind == "text":
        if not isinstance(value, str):
            return "invalid_type"
        return "value_too_long" if len(value) > TEXT_ANSWER_MAX else None
    return "invalid_choice"  # pragma: no cover - versions are validated when published


def _empty(value: Any) -> bool:  # noqa: ANN401 - JSON
    return value is None or value == [] or (isinstance(value, str) and not value.strip())


def answer_problems(version: Mapping[str, Any], answers: Mapping[str, Any]) -> list[Problem]:
    """The answers against the invite's version: known questions, shown, required, valid."""
    questions = {q["key"]: q for q in version.get("questions") or []}
    scale = {str(level.get("code")) for level in version.get("scale") or []}
    found: list[Problem] = [
        (f"answers.{k}", "unknown_question") for k in answers if k not in questions
    ]
    for key, q in questions.items():
        value = answers.get(key)
        if not _shown(q, answers):
            if not _empty(value):
                found.append((f"answers.{key}", "not_shown"))
            continue
        if _empty(value):
            if q.get("required") or q.get("kind") == "rating":
                found.append((f"answers.{key}", "required"))
            continue
        if (code := _value_problem(q, value, scale)) is not None:
            found.append((f"answers.{key}", code))
    return found


def normalise(version: Mapping[str, Any], answers: Mapping[str, Any]) -> Normalised:
    """Checked answers as stored: the level, coded answers for reports, free text apart."""
    level: str | None = None
    coded: list[tuple[str, str]] = []
    free: dict[str, str] = {}
    for q in version.get("questions") or []:
        key, value = q["key"], answers.get(q["key"])
        if _empty(value):
            continue
        kind = q.get("kind")
        if kind == "rating":
            level = str(value)
            coded.append((key, str(value)))
        elif kind == "single":
            coded.append((key, str(value)))
        elif kind == "multi" and isinstance(value, list):
            coded += [(key, str(v)) for v in value]
        elif kind == "yes_no":
            coded.append((key, "yes" if value else "no"))
        elif kind == "text":
            free[key] = str(value).strip()
    return Normalised(level, tuple(coded), free)


__all__ = [
    "LINK_DAYS_MAX",
    "Decision",
    "Normalised",
    "SendFacts",
    "answer_problems",
    "decide",
    "expires_at",
    "new_token",
    "normalise",
    "token_hash",
]
