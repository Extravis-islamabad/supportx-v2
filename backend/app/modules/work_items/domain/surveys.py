"""Surveys: a definition's rules, pure (survey engine SV1; ADM-069 to ADM-073). No I/O.

A definition is what an admin designs (lane C's designer, on this module's public API): the
record types it serves, its questions, its rating scale, its sending rules and its texts. Here
are the checks a draft must pass to be saved or published (`problems`), shown inline by the
designer through the validate call, and the rendering a requester sees (`render`).

- **Texts are `{en, ar, ur}` maps** everywhere (questions, options, scale levels, messages);
  English is required, the others fall back to it when read (lane C's point 4).
- **Scale levels carry stable codes** from the first draft: answers store the code, so adding
  or relabelling a level never re-maps a past answer (ADM-070 AC3).
- **Conditions use the shared DSL** (app/shared/conditions.py) over the record's own facts and
  over earlier answers (`show_when`).
"""

import re
from collections.abc import Mapping, Sequence
from typing import Any

from app.shared.conditions import condition_problems

Problem = tuple[str, str]  # (field path, code)

LANGUAGES = ("en", "ar", "ur")
RECORD_TYPES = frozenset({"incident", "service_request"})
QUESTION_KINDS = frozenset({"rating", "single", "multi", "yes_no", "text"})
WITH_OPTIONS = frozenset({"single", "multi"})
SEND_MODES = frozenset({"every", "nth", "nth_requester"})
MESSAGE_KEYS = ("intro", "thanks", "expired", "answered")
STATUSES = frozenset({"draft", "published", "retired"})

CODE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
TEXT_MAX = 500
MESSAGE_MAX = 2000
QUESTIONS_MAX = 30
OPTIONS_MAX = 20
LEVELS_MIN, LEVELS_MAX = 2, 10
EXPIRY_MAX_DAYS = 60
COOLDOWN_MAX_DAYS = 365
NTH_MAX = 1000
# D-199: the fewest responses an anonymous survey's report group shows (the tenant may raise it).
ANONYMOUS_MIN_GROUP_DEFAULT = 5
ANONYMOUS_MIN_GROUP_MIN, ANONYMOUS_MIN_GROUP_MAX = 3, 50

# What a sending condition may read about the closed record.
RECORD_FACTS = frozenset(
    {"type", "template_id", "category_id", "group_id", "site_id", "priority", "channel"}
)


def texts_problems(
    value: object, path: str, *, required: bool, limit: int = TEXT_MAX
) -> list[Problem]:
    """A `{en, ar, ur}` map: English when required, known languages, non-empty text in limits."""
    if value is None and not required:
        return []
    if not isinstance(value, Mapping):
        return [(path, "invalid_type")]
    problems: list[Problem] = []
    for language, text in value.items():
        if language not in LANGUAGES:
            problems.append((f"{path}.{language}", "invalid_choice"))
        elif not isinstance(text, str) or not text.strip():
            problems.append((f"{path}.{language}", "required"))
        elif len(text) > limit:
            problems.append((f"{path}.{language}", "value_too_long"))
    if required and not str(value.get("en") or "").strip():
        problems.append((f"{path}.en", "required"))
    return problems


def closed_message(definition: Mapping[str, Any], kind: str, language: str) -> dict[str, str]:
    """The survey's own words for a closed link (ADM-072 AC1-AC2), as a refusal's params.

    `kind` is "expired" or "answered". In the reader's language, else English; empty when the
    admin wrote none, so the screen keeps its generic label. Plain text: shown as text, never HTML.
    """
    found = text_in((definition.get("messages") or {}).get(kind), language)
    return {"message": found} if found else {}


def text_in(value: Mapping[str, str] | None, language: str) -> str:
    """The text in `language`, else English (lane C's point 4), else empty."""
    if not value:
        return ""
    return value.get(language) or value.get("en") or ""


def _codes(items: object, path: str, *, low: int, high: int) -> tuple[list[Problem], list[str]]:
    """A list of `{code, label}`: its size, each code's form and uniqueness, each label."""
    if not isinstance(items, list):
        return [(path, "invalid_type")], []
    problems: list[Problem] = []
    if not low <= len(items) <= high:
        problems.append((path, "invalid_count"))
    seen: list[str] = []
    for i, item in enumerate(items):
        where = f"{path}[{i}]"
        if not isinstance(item, Mapping):
            problems.append((where, "invalid_type"))
            continue
        code = item.get("code")
        if not isinstance(code, str) or not CODE.match(code):
            problems.append((f"{where}.code", "invalid_code"))
        elif code in seen:
            problems.append((f"{where}.code", "duplicate"))
        else:
            seen.append(code)
        problems += texts_problems(item.get("label"), f"{where}.label", required=True)
    return problems, seen


def scale_problems(scale: object) -> tuple[list[Problem], list[str]]:
    """The rating scale: 2 to 10 levels, lowest first, each with a stable code and a label."""
    return _codes(scale, "scale", low=LEVELS_MIN, high=LEVELS_MAX)


def _question_problems(i: int, q: object, earlier: set[str]) -> tuple[list[Problem], str | None]:
    where = f"questions[{i}]"
    if not isinstance(q, Mapping):
        return [(where, "invalid_type")], None
    problems: list[Problem] = []
    key = q.get("key")
    if not isinstance(key, str) or not CODE.match(key):
        problems.append((f"{where}.key", "invalid_code"))
        key = None
    kind = q.get("kind")
    if kind not in QUESTION_KINDS:
        problems.append((f"{where}.kind", "invalid_choice"))
    problems += texts_problems(q.get("label"), f"{where}.label", required=True)
    if not isinstance(q.get("required", False), bool):
        problems.append((f"{where}.required", "invalid_type"))
    if kind in WITH_OPTIONS:
        problems += _codes(q.get("options"), f"{where}.options", low=2, high=OPTIONS_MAX)[0]
    elif q.get("options"):
        problems.append((f"{where}.options", "not_allowed"))
    show_when = q.get("show_when")
    if show_when is not None:
        # Only answers to earlier questions may decide whether this one shows.
        fields = frozenset(f"answers.{k}" for k in earlier)
        problems += condition_problems(show_when, fields, f"{where}.show_when")
    return problems, key


def questions_problems(questions: object) -> list[Problem]:
    """1 to 30 questions, unique keys, each well formed; at most one is the headline rating."""
    if not isinstance(questions, list):
        return [("questions", "invalid_type")]
    problems: list[Problem] = []
    if not 1 <= len(questions) <= QUESTIONS_MAX:
        problems.append(("questions", "invalid_count"))
    earlier: set[str] = set()
    for i, q in enumerate(questions):
        found, key = _question_problems(i, q, earlier)
        problems += found
        if key is not None:
            if key in earlier:
                problems.append((f"questions[{i}].key", "duplicate"))
            earlier.add(key)
    ratings = [q for q in questions if isinstance(q, Mapping) and q.get("kind") == "rating"]
    if len(ratings) != 1:
        problems.append(("questions", "one_rating_required"))  # the level reports count by
    return problems


def rules_problems(rules: object) -> list[Problem]:
    """How often it is sent, to whom, and how long it stays open (ADM-073)."""
    if not isinstance(rules, Mapping):
        return [("rules", "invalid_type")]
    problems: list[Problem] = []
    mode = rules.get("mode")
    if mode not in SEND_MODES:
        problems.append(("rules.mode", "invalid_choice"))
    n = rules.get("n")
    if mode in {"nth", "nth_requester"} and not (isinstance(n, int) and 1 <= n <= NTH_MAX):
        problems.append(("rules.n", "out_of_range"))
    for name, high in (("cooldown_days", COOLDOWN_MAX_DAYS), ("expiry_days", EXPIRY_MAX_DAYS)):
        value = rules.get(name)
        low = 1 if name == "expiry_days" else 0
        if not (isinstance(value, int) and not isinstance(value, bool) and low <= value <= high):
            problems.append((f"rules.{name}", "out_of_range"))
    condition = rules.get("condition")
    if condition is not None:
        problems += condition_problems(condition, RECORD_FACTS, "rules.condition")
    return problems


def messages_problems(messages: object) -> list[Problem]:
    """The survey's own texts (ADM-071, -072): each optional, a language map when given."""
    if messages is None:
        return []
    if not isinstance(messages, Mapping):
        return [("messages", "invalid_type")]
    problems: list[Problem] = []
    for key, value in messages.items():
        if key not in MESSAGE_KEYS:
            problems.append((f"messages.{key}", "invalid_choice"))
        else:
            problems += texts_problems(value, f"messages.{key}", required=False, limit=MESSAGE_MAX)
    return problems


def problems(draft: Mapping[str, Any]) -> list[Problem]:
    """Everything wrong with a definition's draft ([] when it may be published)."""
    found: list[Problem] = []
    found += texts_problems(draft.get("names"), "names", required=True, limit=200)
    types = draft.get("record_types")
    if not isinstance(types, list) or not types:
        found.append(("record_types", "required"))
    else:
        found += [
            (f"record_types[{i}]", "invalid_choice")
            for i, t in enumerate(types)
            if t not in RECORD_TYPES
        ]
    scale_found, levels = scale_problems(draft.get("scale"))
    found += scale_found
    found += questions_problems(draft.get("questions"))
    found += rules_problems(draft.get("rules"))
    found += messages_problems(draft.get("messages"))
    low = draft.get("low_rating_level")
    if low is not None and low not in levels:
        found.append(("low_rating_level", "invalid_choice"))
    return found


def dropped_levels(published: Sequence[str], draft: Sequence[str]) -> list[str]:
    """Levels a published scale had that the draft drops: their past answers still read."""
    return [code for code in published if code not in draft]


def render(definition: Mapping[str, Any], language: str) -> dict[str, Any]:
    """The survey as the requester sees it in `language` (the preview, ADM-074 AC1)."""

    def option(o: Mapping[str, Any]) -> dict[str, str]:
        return {"code": str(o["code"]), "label": text_in(o.get("label"), language)}

    return {
        "language": language,
        "name": text_in(definition.get("names"), language),
        "intro": text_in((definition.get("messages") or {}).get("intro"), language),
        # ADM-072: shown once answered; empty when the admin set none (the screen's own words).
        "thanks": text_in((definition.get("messages") or {}).get("thanks"), language),
        "scale": [option(level) for level in definition.get("scale") or []],
        "questions": [
            {
                "key": q["key"],
                "kind": q["kind"],
                "label": text_in(q.get("label"), language),
                "required": bool(q.get("required", False)),
                "options": [option(o) for o in q.get("options") or []],
                "conditional": q.get("show_when") is not None,
                # The condition itself (over `answers.<key>`, codes only): the answering page
                # shows the question only when it holds, as the server checks (`not_shown`).
                "show_when": q.get("show_when"),
            }
            for q in definition.get("questions") or []
        ],
    }


__all__ = [
    "ANONYMOUS_MIN_GROUP_DEFAULT",
    "ANONYMOUS_MIN_GROUP_MAX",
    "ANONYMOUS_MIN_GROUP_MIN",
    "LANGUAGES",
    "MESSAGE_KEYS",
    "QUESTION_KINDS",
    "RECORD_FACTS",
    "RECORD_TYPES",
    "SEND_MODES",
    "STATUSES",
    "Problem",
    "closed_message",
    "dropped_levels",
    "messages_problems",
    "problems",
    "questions_problems",
    "render",
    "rules_problems",
    "scale_problems",
    "text_in",
    "texts_problems",
]
