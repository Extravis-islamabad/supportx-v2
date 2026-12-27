"""The files a request form's answers name (D-237; lane B's rules for file answers).

Pure: which file IDs each answer names, by its field path ("answers.photo", or a table cell
"answers.devices.0.receipt"), so the service can claim exactly those, from the requester's own
drafts, in the request's own transaction. A file repeated within one answer counts once; the
same file under a second answer is that answer's problem (`unknown_value`), since one file has
one place (lane B). The catalogue has already checked each answer's shape (a list of IDs).
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

Problem = tuple[str, str]
UNKNOWN = "unknown_value"  # worded like not found: never "someone else's file" (lane B, rule 1)


@dataclass(frozen=True)
class AnswerFiles:
    """One answer's files: where they are on the form, and which, in the order given."""

    field: str
    ids: tuple[uuid.UUID, ...]


def _ids(value: object) -> tuple[uuid.UUID, ...] | None:
    """The IDs of one answer, each once, in order; None when it is not a list of IDs."""
    if not isinstance(value, list):
        return None
    found: list[uuid.UUID] = []
    for item in value:
        try:
            file_id = uuid.UUID(str(item))
        except ValueError:
            return None
        if file_id not in found:
            found.append(file_id)
    return tuple(found)


def _cells(
    answers: Mapping[str, Any],
    questions: Sequence[str],
    columns: Sequence[tuple[str, Sequence[str]]],
) -> list[tuple[str, object]]:
    """Every place a file answer can be, in form order: questions, then table cells."""
    places: list[tuple[str, object]] = [
        (f"answers.{key}", answers[key]) for key in questions if key in answers
    ]
    for table, keys in columns:
        rows = answers.get(table)
        if not isinstance(rows, list):
            continue
        for n, row in enumerate(rows):
            if isinstance(row, Mapping):
                places += [(f"answers.{table}.{n}.{c}", row[c]) for c in keys if c in row]
    return places


def answer_files(
    answers: Mapping[str, Any],
    questions: Sequence[str],
    columns: Sequence[tuple[str, Sequence[str]]],
) -> tuple[list[AnswerFiles], list[Problem]]:
    """Each file answer's IDs, and the answers that repeat a file an earlier one already names."""
    found: list[AnswerFiles] = []
    problems: list[Problem] = []
    seen: set[uuid.UUID] = set()
    for field, value in _cells(answers, questions, columns):
        ids = _ids(value)
        if not ids:
            continue  # empty, or not IDs: the catalogue's own check says so
        if seen & set(ids):
            problems.append((field, UNKNOWN))
            continue
        seen.update(ids)
        found.append(AnswerFiles(field, ids))
    return found, problems


def every_file(found: Sequence[AnswerFiles]) -> list[uuid.UUID]:
    """All the files the answers name, each once, in form order."""
    return [file_id for answer in found for file_id in answer.ids]


__all__ = ["UNKNOWN", "AnswerFiles", "answer_files", "every_file"]
