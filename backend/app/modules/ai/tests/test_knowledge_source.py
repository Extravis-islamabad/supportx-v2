"""Knowledge articles in the AI index (REQ-AI-059): pieces and the workflow consumer. Pure.

The database side (the port's text, visibility before ranking, backfill paging) is covered by
tests/db/test_ai_knowledge_index.py.
"""

import uuid
from typing import Any

import pytest

from app.modules.ai.service import embeddings
from app.modules.ai.service.knowledge_source import (
    MAX_PIECES_PER_LANGUAGE,
    PIECE_CHARS,
    SOURCE_TYPE,
    pieces_of,
)
from app.shared.events import EventEnvelope


def test_a_short_article_is_one_piece_with_its_title() -> None:
    assert pieces_of("Reset your password", "Open the portal.\nChoose Forgot password.") == [
        "Reset your password\nOpen the portal.\nChoose Forgot password."
    ]


def test_a_long_article_is_cut_at_paragraphs_and_nothing_is_lost() -> None:
    paragraphs = [f"Step {n}: " + "x" * 400 for n in range(10)]
    pieces = pieces_of("Long guide", "\n".join(paragraphs))
    assert len(pieces) > 1
    assert all(len(p) <= PIECE_CHARS for p in pieces)
    assert pieces[0].startswith("Long guide\n")
    joined = "\n".join(pieces)
    assert all(p in joined for p in paragraphs)


def test_one_giant_paragraph_is_cut_not_dropped_and_pieces_are_capped() -> None:
    assert pieces_of("", "y" * (PIECE_CHARS * 5)) == ["y" * (PIECE_CHARS * 2)]
    many = "\n".join("z" * (PIECE_CHARS - 10) for _ in range(MAX_PIECES_PER_LANGUAGE + 5))
    assert len(pieces_of("T", many)) == MAX_PIECES_PER_LANGUAGE


def test_an_empty_article_has_only_its_title() -> None:
    assert pieces_of("Title only", "\n\n") == ["Title only"]
    assert pieces_of("", "") == []


def _envelope(step: str, article_id: uuid.UUID) -> EventEnvelope:
    return EventEnvelope.model_validate(
        {
            "event_id": str(uuid.uuid4()),
            "event_type": "knowledge.article.workflow",
            "schema_version": 1,
            "tenant_id": str(uuid.uuid4()),
            "actor": {"type": "user", "id": str(uuid.uuid4())},
            "aggregate_type": SOURCE_TYPE,
            "aggregate_id": str(article_id),
            "occurred_at": "2026-12-02T09:00:00Z",
            "payload": {"article_id": str(article_id), "step": step},
        }
    )


@pytest.mark.parametrize(
    ("step", "expected"),
    [
        ("approved", "reindex"),
        ("withdrawn", "reindex"),
        ("restored", "reindex"),
        ("deleted", "remove"),
        ("submitted", None),
        ("rejected", None),
        ("reviewed", None),
        ("review_due", None),
    ],
)
async def test_the_consumer_reindexes_on_reader_visible_steps_only(
    monkeypatch: pytest.MonkeyPatch, step: str, expected: str | None
) -> None:
    """Published text changes (or goes) on these steps; a draft's life never touches the index."""
    calls: list[tuple[str, str, uuid.UUID]] = []

    async def reindex(session: Any, tenant_id: uuid.UUID, source_type: str, rid: uuid.UUID) -> None:  # noqa: ANN401 - a stand-in session
        del session, tenant_id
        calls.append(("reindex", source_type, rid))

    async def remove(session: Any, *, source_type: str, source_id: uuid.UUID) -> None:  # noqa: ANN401 - a stand-in session
        del session
        calls.append(("remove", source_type, source_id))

    monkeypatch.setattr(embeddings, "_reindex", reindex)
    monkeypatch.setattr(embeddings, "remove_record", remove)
    article = uuid.uuid4()
    await embeddings.on_article_workflow(_envelope(step, article), object())  # type: ignore[arg-type]  # a stand-in session: nothing reads it here
    assert calls == ([] if expected is None else [(expected, SOURCE_TYPE, article)])
