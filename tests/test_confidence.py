"""The confidence rating."""

import json

import pytest

from helpers import make_pdf
from ragflow.confidence import rate_answer, split_statements

S, P, U, X, N = "supported", "partly", "unsupported", "contradicted", "not_a_claim"


@pytest.mark.parametrize("answer, statements", [
    ("Pay in 3.5 days [[1]]. Free. [[2, 3]] Done!",
     [("Pay in 3.5 days.", [1]), ("Free.", [2, 3]), ("Done!", [])]),
    ("## Topics\n\n1. **CNN** layers [[1]]\n- RNN\n---",
     [("Topics", []), ("CNN layers", [1]), ("RNN", [])]),
    ("三十天。[[1]]免费。", [("三十天。", [1]), ("免费。", [])]),
    ("", []),
    ("...", []),
])
def test_answers_are_split_into_statements(answer, statements):
    assert [(s["text"], s["citation_ids"]) for s in split_statements(answer)] == statements


def rate(*verdicts):
    statements = [{"text": "t", "citation_ids": []}] * len(verdicts)
    return rate_answer(statements, {
        i: {"verdict": verdict, "reason": "r"} for i, verdict in enumerate(verdicts, 1) if verdict
    })


@pytest.mark.parametrize("verdicts, level", [
    ([N, S, S], "high"),
    ([P], "medium"),
    ([S, S, S, U], "medium"),
    ([S, U], "medium"),
    ([S, U, U], "low"),
    ([U], "low"),
    ([P, U], "low"),
    ([S, S, S, X], "low"),  # One contradiction is enough
    ([S, None], "medium"),  # Not checked
    ([S, "great"], "medium"),  # Not a verdict
])
def test_levels(verdicts, level):
    assert rate(*verdicts)["level"] == level


def test_headings_are_not_counted():
    rating = rate(N, S, S)
    assert (rating["supported"], rating["total"]) == (2, 2)
    assert rate(N) is None


@pytest.fixture
def check(app, gemini):
    """Ask for a rating, checked against some pages of a 3-page document."""
    app.upload("qb.pdf", make_pdf(*[f"Q{i}. Explain topic {i}." for i in range(1, 4)]))
    gemini.forget()
    gemini.replies["answer"] = [{"number": 1, "reason": "Three listed", "verdict": S}]

    def post(*pages, name="qb.pdf"):
        return app.post("/api/confidence", query="how many?", answer="There are 3 questions [[1]].",
                        pages=[{"doc_name": name, "page": page} for page in pages])
    return post


def pages_sent(gemini):
    prompt = gemini.last.prompt
    return json.loads(prompt[prompt.index("\n{") + 1:])["pages"]


def test_checker_sees_each_page_once(check, gemini):
    assert check(2, 1, 2, 3).json["confidence"]["level"] == "high"
    pages = pages_sent(gemini)
    assert [p["page"] for p in pages] == [2, 1, 3]
    assert "Explain topic 3" in pages[2]["text"]
    assert gemini.last.images == 3


def test_page_limit_keeps_the_first(check, app, gemini):
    app.server.MAX_CHECK_PAGES = 1
    check(1, 2, 3)
    assert [p["page"] for p in pages_sent(gemini)] == [1]


def test_no_pages_means_no_rating_and_no_request(check, gemini):
    assert check().json == {"confidence": None}
    assert gemini.requests == []


@pytest.mark.parametrize("reply", ["", "nope", '[{"number":1}]', "[1]", "null", RuntimeError("down")])
def test_failed_check_is_an_error_not_a_rating(check, gemini, reply):
    gemini.replies["answer"] = reply
    response = check(1)
    assert response.status_code == 500
    assert "confidence" not in response.json


def test_bad_requests(check, app):
    assert app.post("/api/confidence", query="q", answer="a", pages="x").status_code == 400
    assert app.post("/api/confidence", query="q", answer="a", pages=[{"page": 1}]).status_code == 400
    assert app.client.post("/api/confidence").status_code == 400
    assert check(1, name="gone.pdf").status_code == 500
