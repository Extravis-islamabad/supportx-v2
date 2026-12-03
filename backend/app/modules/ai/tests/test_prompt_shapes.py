"""The summary and reply-draft prompts' shapes (Haider, 2026-12-03). Pure."""

import uuid

from app.modules.ai.service.conversations import ConversationText
from app.modules.ai.service.summaries import SYSTEM, context_lines, prompt_text
from app.modules.ai.service.writing import messages_for


def _conversation(**context: str) -> ConversationText:
    return ConversationText(
        record_id=uuid.uuid4(),
        display_id="INC-7",
        title="Monitor flickers after the latest update",
        description="Since Tuesday.",
        entries=(),
        last_entry_id=None,
        names=(),
        private_included=False,
        **context,
    )


def test_the_summary_has_four_fixed_lines_and_a_grounded_next_step() -> None:
    for label in ("Problem:", "Tried:", "Status:", "Next step:"):
        assert label in SYSTEM, label
    assert "otherwise leave this line out" in SYSTEM  # never an invented fix
    assert "Do not repeat the title" in SYSTEM
    assert "⟦" not in SYSTEM  # the placeholder note comes from the gateway, masked calls only


def test_the_context_is_given_only_where_the_record_has_it() -> None:
    full = _conversation(requester="Ali Raza", priority="High", status="In progress", group="IT")
    assert context_lines(full) == (
        "Requester: Ali Raza\nPriority: High\nStatus: In progress\nGroup: IT"
    )
    assert "Priority: High" in prompt_text(full)
    assert context_lines(_conversation()) == ""


def _draft(kind: str, articles: tuple[str, ...] = ()) -> list[str]:
    return [
        m.content
        for m in messages_for(
            mode="draft",
            kind=kind,  # type: ignore[arg-type]  # the test passes both literals
            record_text="Record INC-7",
            instruction="Help",
            text=None,
            style=None,
            language="en",
            requester="Ali Raza",
            articles=articles,
        )
    ]


def test_a_reply_greets_by_first_name_and_carries_the_articles() -> None:
    system, record, knowledge, request = _draft("reply", ("Update the display driver.",))
    assert "first name is Ali." in system
    assert "greet the requester by first name" in system
    assert "Never just restate the problem" in system
    assert record.startswith("The record")
    assert "Article 1:\nUpdate the display driver." in knowledge
    assert request.endswith("Help")
    assert len(_draft("reply")) == 3  # no articles, no articles message


def test_a_note_keeps_the_plain_rules() -> None:
    system, *_ = _draft("note", ("Update the display driver.",))
    assert "greet" not in system
    assert "Never promise anything" in system
