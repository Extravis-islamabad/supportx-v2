"""A service request's answers as a notification table (WP-047b S2b; REQ-CAT-010 AC2).

`service_request.answers`: the requester's own questions and their answers, one row each, a
repeating-rows answer as a table inside its cell (one level, as TableValue allows). Default deny,
as the portal (`portal._answers_for`): only questions the item shows its requesters, so a
technician's or an approver's answer never goes out. Words, never codes: a choice in the item's
own words per language, yes/no as labels, a person by name; files are left out (no link here).
Given only to the request's requesters and its approvers (lane B's condition 6): see
`request_notifications.recipient_variables`.
"""

import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import service_catalog
from app.modules.identity_access import user_names
from app.modules.work_items.infra.models import WorkItem
from app.shared.notifications.ports import LabelRef, Localised, TableCell, TableValue

ANSWERS = "service_request.answers"
# The list separator per language (Arabic and Urdu use the Arabic comma).
_SEPARATOR = {"ar": "\u060c ", "ur": "\u060c "}
_HEADERS = (LabelRef("notification.answers.question"), LabelRef("notification.answers.answer"))


def _words(texts: Mapping[str, str] | None, fallback: str) -> Localised:
    """Per-language words an admin wrote, English when a language is missing."""
    own = {k: v for k, v in (texts or {}).items() if v}
    return Localised(own or {"en": fallback})


def _choice(question: Mapping[str, Any], code: str) -> Localised:
    return _words((question.get("option_labels") or {}).get(code), code)


def _choices(question: Mapping[str, Any], codes: Sequence[str]) -> Localised:
    """Several choices, each in its words, per language (the item's own option words)."""
    languages = {"en"} | {
        lang for code in codes for lang in ((question.get("option_labels") or {}).get(code) or {})
    }
    return Localised(
        {
            lang: _SEPARATOR.get(lang, ", ").join(
                ((question.get("option_labels") or {}).get(code) or {}).get(lang)
                or ((question.get("option_labels") or {}).get(code) or {}).get("en")
                or code
                for code in codes
            )
            for lang in sorted(languages)
        }
    )


def _cell(question: Mapping[str, Any], value: Any, names: Mapping[str, str]) -> TableCell:  # noqa: ANN401 - JSON; one return per kind
    kind = question.get("kind")
    if kind == "choice" and isinstance(value, str):
        return _choice(question, value)
    if kind == "multi_choice" and isinstance(value, list):
        return _choices(question, [str(v) for v in value])
    if kind == "yes_no" and isinstance(value, bool):
        return LabelRef("history.yes" if value else "history.no")
    if kind == "person" and isinstance(value, str):
        return names.get(value) or LabelRef("notification.answers.someone")
    if isinstance(value, bool | int | float | str):
        return str(value)
    return None


def _table(question: Mapping[str, Any], rows: Any) -> TableValue | None:  # noqa: ANN401 - JSON
    columns = list(question.get("columns") or [])
    if not columns or not isinstance(rows, list):
        return None
    return TableValue(
        columns=tuple(_words(c.get("label"), str(c.get("key"))) for c in columns),
        rows=tuple(
            tuple(_cell(c, row.get(c.get("key")), {}) for c in columns)
            for row in rows
            if isinstance(row, Mapping)
        ),
    )


async def answers_table(session: AsyncSession, record: WorkItem) -> TableValue | None:
    """The request's answers to its requester's questions, or None when there are none."""
    if record.catalog_item_id is None or not record.answers:
        return None
    questions = await service_catalog.requester_questions(
        session, record.catalog_item_id, record.catalog_item_version
    )
    answers = dict(record.answers)
    people = [
        str(answers[q["key"]])
        for q in questions
        if q.get("kind") == "person" and isinstance(answers.get(q["key"]), str)
    ]
    names = await user_names(session, people) if people else {}
    rows: list[tuple[TableCell | TableValue, ...]] = []
    for q in questions:
        value = answers.get(q["key"])
        if value in (None, "", []) or q.get("kind") == "attachment":
            continue
        label = _words(q.get("label"), str(q["key"]))
        cell = _table(q, value) if q.get("kind") == "table" else _cell(q, value, names)
        if cell is not None:
            rows.append((label, cell))
    return TableValue(columns=_HEADERS, rows=tuple(rows)) if rows else None


def answer_readers(record: WorkItem, approvers: frozenset[uuid.UUID]) -> frozenset[uuid.UUID]:
    """Who may receive the answers: the requester, the person it is for, and its approvers."""
    people = {record.requester_id, record.on_behalf_of_id, *approvers}
    return frozenset(p for p in people if p is not None)
