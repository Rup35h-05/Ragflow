"""Exam mode: finding questions, and answering them from chosen notes."""

import json
import re

import pytest

from helpers import make_pdf

GOOD_ANSWER = {
    "found": True,
    "answer": "A perceptron is a neuron [[1]].",
    "citations": [{"id": 1, "excerpt": 1, "quote": "A perceptron is a single neuron classifier number"}],
    "missing": " No diagram. ",
}


@pytest.fixture
def exam(app, gemini):
    documents = {
        "QB.pdf": ["1. Define a perceptron. (5 marks) 2. Explain dropout. (10 marks)"],
        "notes.pdf": [f"Notes page {i}. A perceptron is a single neuron classifier number {i}. " * 12
                      for i in range(1, 31)],
        "other.pdf": ["Dropout switches off random units while the network is training."],
        "big QB.pdf": [f"{i}. Question number {i} asks about topic {i}?" for i in range(1, 31)],
    }
    for name, pages in documents.items():
        assert app.upload(name, make_pdf(*pages)).status_code == 200
    gemini.forget()
    gemini.replies["answer"] = GOOD_ANSWER
    return app


def find(app, document):
    return app.post("/api/exam/questions", document=document)


def answer(app, **body):
    return app.post("/api/exam/answer", **{"question": "Define a perceptron.", "documents": ["notes.pdf"], **body})


def test_questions_are_cleaned_up(exam, gemini):
    gemini.replies["questions"] = [
        {"number": " 1 ", "text": " Define a perceptron. ", "marks": 5},
        {"number": "", "text": "Explain dropout.", "marks": -3},
        {"number": "9", "text": " ", "marks": 0},
    ]
    assert find(exam, "QB.pdf").json == {
        "questions": [
            {"number": "1", "text": "Define a perceptron.", "marks": 5},
            {"number": "", "text": "Explain dropout.", "marks": 0},
        ],
        "pages_read": 1, "page_count": 1,
    }
    assert gemini.last.images > 0


def test_long_question_bank_is_read_in_batches(exam, gemini):
    def questions(prompt):
        found = [{"number": n, "text": f"Question {n}", "marks": 0}
                 for n in re.findall(r"Question number (\d+)", prompt)]
        return found + [{"number": "x", "text": "Repeated  question", "marks": 0}]

    gemini.replies["questions"] = questions
    result = find(exam, "big QB.pdf").json
    numbers = [q["number"] for q in result["questions"]]
    assert [n for n in numbers if n != "x"] == [str(i) for i in range(1, 25)]
    assert numbers.count("x") == 1, "repeats are merged"
    assert (result["pages_read"], result["page_count"]) == (24, 30)
    assert len(gemini.requests) == 4


@pytest.mark.parametrize("reply", [
    "not json", '{"a":1}', '[{"number":"1"}]', '[{"number":"1","text":null,"marks":1}]',
])
def test_unreadable_question_list_gives_a_clear_error(exam, gemini, reply):
    gemini.replies["questions"] = reply
    response = find(exam, "QB.pdf")
    assert response.status_code == 500
    assert "try again" in response.json["message"]


@pytest.mark.parametrize("document", ["no.pdf", None, 5, ["QB.pdf"], "../server.py"])
def test_unknown_question_bank(exam, document):
    assert find(exam, document).status_code == 400


def test_answer_comes_from_the_chosen_notes(exam, gemini):
    response = answer(exam, marks=5)
    result = response.json
    assert response.status_code == 200 and result["answered"]
    assert result["citations"][0]["match"] == "exact"
    assert result["missing"] == "No diagram."
    assert {s["doc_name"] for s in result["sources"]} == {"notes.pdf"}
    assert 1 <= len(result["sources"]) <= 8
    assert gemini.kinds.count("answer") == 1 and "plan" not in gemini.kinds
    assert "worth 5 marks" in gemini.last.prompt
    assert "missing" in gemini.last.config["response_schema"]["properties"]


def test_marks_are_optional(exam, gemini):
    answer(exam, marks=0)
    assert "medium length" in gemini.last.prompt
    assert "0 marks" not in gemini.last.prompt


def test_several_notes(exam):
    response = answer(exam, documents=["notes.pdf", "other.pdf"])
    assert response.status_code == 200
    assert {s["doc_name"] for s in response.json["sources"]} <= {"notes.pdf", "other.pdf"}


def test_question_the_notes_do_not_cover(exam, gemini):
    gemini.replies["answer"] = {
        "found": False, "answer": "I don't have enough information.", "citations": [], "missing": "All of it",
    }
    result = answer(exam, question="Explain dropout.", marks=10).json
    assert result["answered"] is False
    assert gemini.kinds.count("answer") == 1, "other documents must not be searched"
    assert {s["doc_name"] for s in result["sources"]} == {"notes.pdf"}


@pytest.mark.parametrize("body", [
    {"question": ""}, {"question": 5}, {"documents": []}, {"documents": None},
    {"documents": ["gone.pdf"]}, {"documents": "notes.pdf"}, {"marks": "5"}, {"api_key": ""},
], ids=json.dumps)
def test_bad_requests(exam, body):
    assert answer(exam, **body).status_code == 400


def test_chat_does_not_follow_exam_rules(exam, gemini):
    response = exam.ask("perceptron")
    assert response.status_code == 200
    assert "missing" not in response.json
    assert "EXAM ANSWER" not in gemini.last.prompt
    assert "missing" not in gemini.last.config["response_schema"]["properties"]
