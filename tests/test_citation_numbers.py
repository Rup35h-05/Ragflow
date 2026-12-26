"""Matching the numbers in Gemini's answers to its quotes."""

import json

import pytest

from ragflow.brain import RAGFlowBrain

SOURCES = [{"doc_name": "d", "page": page} for page in range(1, 9)]

# Name: (answer, [(id, excerpt, quote)], expected answer, expected [(id, quote)])
CASES = {
    "correct numbers are untouched": (
        "a [[2]] b [[1]] c [[2]]", [(1, 1, "x"), (2, 2, "y")],
        "a [[2]] b [[1]] c [[2]]", [(1, "x"), (2, "y")]),
    "repeated ids: each marker gets its own quote": (
        "a [[1]] b [[2]] c [[1]]", [(1, 1, "x"), (1, 1, "z"), (2, 2, "y")],
        "a [[1]] b [[3]] c [[2]]", [(1, "x"), (2, "z"), (3, "y")]),
    "combined markers": (
        "a [[1, 2]] b [[1]]", [(1, 1, "x"), (2, 2, "y"), (1, 1, "z")],
        "a [[1, 2]] b [[3]]", [(1, "x"), (2, "y"), (3, "z")]),
    "one marker for two quotes offers both": (
        "a [[1]]", [(1, 1, "x"), (1, 1, "z")],
        "a [[1, 2]]", [(1, "x"), (2, "z")]),
    "a marker without a quote stays without one": (
        "a [[1]] b [[1]] c [[3]]", [(1, 1, "x"), (1, 1, "z")],
        "a [[1]] b [[2]] c [[5]]", [(1, "x"), (2, "z")]),
    "a quote from an unknown excerpt is dropped": (
        "a [[1]] b [[1]]", [(1, 99, "x"), (1, 1, "z")],
        "a [[1]] b [[2]]", [(2, "z")]),
    "numbered by excerpt": (
        "a [[2]] b [[1]] c [[2]]", [(1, 2, "x"), (2, 1, "y"), (3, 2, "z")],
        "a [[1]] b [[2]] c [[3]]", [(1, "x"), (2, "y"), (3, "z")]),
    "numbered by excerpt, one of which has no quote": (
        "a [[5]]. b [[8]]. c [[6]].", [(1, 5, "x"), (2, 8, "y")],
        "a [[1]]. b [[2]]. c [[8]].", [(1, "x"), (2, "y")]),
    "numbered by excerpt, one quote unused": (
        "a [[7]]", [(1, 7, "x"), (2, 8, "y")],
        "a [[1]]", [(1, "x"), (2, "y")]),
    "an unused quote is left alone": (
        "a [[1]]", [(1, 2, "x"), (2, 1, "y")],
        "a [[1]]", [(1, "x"), (2, "y")]),
    "more markers than quotes: the closest quote": (
        "Weights shift slowly [[2]] bias matters [[2]] weights matter [[2]]",
        [(1, 2, "weights shift"), (2, 2, "bias matters")],
        "Weights shift slowly [[1]] bias matters [[2]] weights matter [[1]]",
        [(1, "weights shift"), (2, "bias matters")]),
    "more quotes than markers: shared out by words": (
        "Speech is nonlinear [[2]]. Adaptive radio channels [[2]].",
        [(1, 2, "nonlinear neurons"), (2, 2, "speech recognition"),
         (3, 2, "adaptive networks"), (4, 2, "radio channels")],
        "Speech is nonlinear [[1, 2]]. Adaptive radio channels [[3, 4]].",
        [(1, "nonlinear neurons"), (2, "speech recognition"),
         (3, "adaptive networks"), (4, "radio channels")]),
    "joined markers": (
        "a [[1], [2]] b [[1],[2]]", [(1, 1, "x"), (2, 2, "y")],
        "a [[1, 2]] b [[1, 2]]", [(1, "x"), (2, "y")]),
    "joined markers, numbered by excerpt": (
        "a [[3], [4]].", [(1, 4, "x"), (2, 4, "y")],
        "a [[1, 2]].", [(1, "x"), (2, "y")]),
    "one stray number finds the quote from its excerpt": (
        "a [[1]] b [[2]] c [[8]]", [(1, 7, "x"), (2, 8, "y")],
        "a [[1]] b [[2]] c [[2]]", [(1, "x"), (2, "y")]),
    "meaningless numbers, one quote each: paired in order": (
        "a [[7]] b [[8]].", [(1, 8, "x"), (2, 8, "y")],
        "a [[1]] b [[2]].", [(1, "x"), (2, "y")]),
    "the same meaningless number twice": (
        "a [[5]] b [[5]].", [(1, 7, "x"), (2, 7, "y")],
        "a [[1]] b [[2]].", [(1, "x"), (2, "y")]),
    "excerpt numbers win over order": (
        "a [[7]] b [[8]].", [(1, 8, "x"), (2, 7, "y")],
        "a [[2]] b [[1]].", [(1, "x"), (2, "y")]),
    "meaningless numbers, counts differ: no guessing": (
        "a [[5]] b [[6]] c [[4]].", [(1, 7, "x"), (2, 7, "y")],
        "a [[7]] b [[8]] c [[6]].", [(1, "x"), (2, "y")]),
    "a matrix is not a citation": (
        "M = [[1, 2], [3, 4]] a [[1]]", [(1, 1, "x")],
        "M = [[1, 2], [3, 4]] a [[1]]", [(1, "x")]),
    "no citations": ("I don't know.", [], "I don't know.", []),
}


@pytest.mark.parametrize("answer, quotes, new_answer, new_quotes", CASES.values(), ids=CASES.keys())
def test_numbers(answer, quotes, new_answer, new_quotes):
    citations = [{"id": i, "excerpt": excerpt, "quote": quote} for i, excerpt, quote in quotes]
    reply = json.dumps({"found": True, "answer": answer, "citations": citations})
    _, got, citations, _ = RAGFlowBrain._parse_answer(reply, SOURCES)
    assert got == new_answer
    assert [(c["id"], c["quote"]) for c in citations] == new_quotes
