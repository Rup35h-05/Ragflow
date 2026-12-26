"""Which pages are read to answer a question."""

import os

import pytest

from helpers import make_pdf

SMALL = "DL question bank.pdf"
LARGE = "CS101 module 1(simple).pdf"
HISTORY = [
    {"role": "user", "content": "What is the refund policy?"},
    {"role": "assistant", "content": "30 days"},
]


@pytest.fixture
def library(app, gemini):
    """A 5-page and a 26-page document: too much to read whole."""
    app.upload(SMALL, make_pdf(*[f"Question {i}" for i in range(1, 6)]))
    app.upload(LARGE, make_pdf(*[f"Module text {i}" for i in range(1, 27)]))
    gemini.forget()
    return app


def plan(gemini, *documents, whole=False):
    gemini.replies["plan"] = {
        "search_query": "refund policy details", "documents": list(documents), "whole_document": whole,
    }


def refuse(gemini, times):
    """Have Gemini say it found no answer, this many times."""
    left = [False] * times
    gemini.replies["answer"] = lambda _: {"found": not left or left.pop(), "answer": "OK", "citations": []}


def test_small_library_is_read_whole(app, gemini):
    app.upload(SMALL, make_pdf(*[f"Question {i}" for i in range(1, 6)]))
    gemini.forget()
    reply = app.ask().json
    assert gemini.kinds == ["answer"]
    assert len(reply["sources"]) == 5


def test_follow_up_searches_for_the_rewritten_question(library, gemini):
    plan(gemini)
    reply = library.ask("explain that more", HISTORY).json
    assert gemini.embedded == [["refund policy details"]]
    assert "30 days" in gemini.last.prompt
    assert gemini.last.prompt.endswith("explain that more")
    assert reply["answer"] == "ANSWER"


def test_failed_rewrite_falls_back_to_the_question(library, gemini):
    gemini.replies["plan"] = RuntimeError("down")
    assert library.ask("explain that more", HISTORY).status_code == 200
    assert gemini.embedded == [["explain that more"]]


def test_named_document_is_read_whole_in_order(library, gemini):
    plan(gemini, SMALL)
    sources = library.ask("how many questions are there in dl question bank").json["sources"]
    assert gemini.kinds == ["plan", "answer"]
    assert [(s["doc_name"], s["page"]) for s in sources] == [(SMALL, i) for i in range(1, 6)]
    assert SMALL in gemini.requests[0].prompt and LARGE in gemini.requests[0].prompt


def test_large_named_document_is_searched(library, gemini):
    plan(gemini, LARGE)
    sources = library.ask("explain cs101").json["sources"]
    assert gemini.kinds == ["plan", "embed", "answer"]
    assert [s["doc_name"] for s in sources] == [LARGE] * 8
    assert gemini.last.images == 8


def test_counting_in_a_large_document_reads_every_page(library, gemini):
    plan(gemini, LARGE, whole=True)
    sources = library.ask("count all in cs 101").json["sources"]
    assert gemini.kinds == ["plan", "answer"]
    assert len(sources) == 26
    assert gemini.last.images == 0


def test_document_the_question_does_not_name_is_not_used_alone(library, gemini):
    plan(gemini, SMALL)
    sources = library.ask("5 benefits of neural network?").json["sources"]
    assert gemini.kinds == ["plan", "embed", "answer"]
    assert {s["doc_name"] for s in sources} != {SMALL}


def test_no_answer_in_the_named_document_searches_everything(library, gemini):
    plan(gemini, SMALL)
    refuse(gemini, 1)
    assert library.ask("how many in dl question bank").json["answered"] is True
    assert gemini.kinds == ["plan", "answer", "embed", "answer"]


def test_no_answer_anywhere_stops(library, gemini):
    plan(gemini, SMALL)
    refuse(gemini, 2)
    assert library.ask("how many in dl question bank").json["answered"] is False
    assert gemini.kinds.count("answer") == 2


def test_invented_document_name_is_ignored(library, gemini):
    plan(gemini, "invented.pdf")
    assert len(library.ask().json["sources"]) == 8


def test_missing_pdf_does_not_crash(library, gemini):
    os.remove(library.uploads / SMALL)
    plan(gemini, SMALL)
    reply = library.ask("how many in dl question bank")
    assert reply.status_code == 200
    assert reply.json["sources"] == []


def test_words_that_name_a_document():
    from ragflow.brain import _name_words as words
    assert words("cs 101 notes") & words(LARGE)
    assert words("the DL question bank") & words(SMALL)
    assert not words("5 benefits of neural network?") & (words(SMALL) | words(LARGE))
