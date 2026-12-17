"""Which files a request form's answers name (D-237): pure, no I/O."""

import uuid

from app.modules.work_items.domain.answer_files import AnswerFiles, answer_files, every_file

A, B, C = (uuid.UUID(int=n) for n in (1, 2, 3))


def test_questions_then_table_cells_each_file_once_in_order() -> None:
    answers = {
        "photo": [str(A), str(A), str(B)],  # a repeat within one answer counts once
        "devices": [{"name": "Laptop", "receipt": [str(C)]}, {"name": "Phone"}],
        "note": "not a file question",
    }
    found, problems = answer_files(answers, ["photo", "missing"], [("devices", ["receipt"])])
    assert problems == []
    assert found == [
        AnswerFiles("answers.photo", (A, B)),
        AnswerFiles("answers.devices.0.receipt", (C,)),
    ]
    assert every_file(found) == [A, B, C]


def test_the_same_file_under_a_second_answer_is_that_answers_problem() -> None:
    answers = {"photo": [str(A)], "proof": [str(B), str(A)]}
    found, problems = answer_files(answers, ["photo", "proof"], [])
    assert found == [AnswerFiles("answers.photo", (A,))]
    assert problems == [("answers.proof", "unknown_value")]


def test_empty_or_malformed_answers_name_no_files() -> None:
    answers = {"photo": [], "proof": "x", "bad": ["not-an-id"], "devices": "x"}
    found, problems = answer_files(answers, ["photo", "proof", "bad"], [("devices", ["r"])])
    assert (found, problems) == ([], [])
