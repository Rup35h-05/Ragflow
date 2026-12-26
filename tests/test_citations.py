"""Checking quotes against the PDF, and highlighting them."""

import os

import pymupdf
import pytest

from ragflow.citations import match_quote, render_page

SENTENCE = "Refunds are accepted within 130 days of the international purchase date."


@pytest.fixture(scope="module")
def pdf(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("pdf") / "x.pdf")
    with pymupdf.open() as doc:
        doc.new_page().insert_text((50, 100), [
            "Refunds are accepted within 130 days of the inter-",
            "national purchase date. The well-known fee is 3.5 days.",
            'Loss was -5 percent; "quoted" text.',
        ], fontsize=12)
        doc.new_page().insert_text((50, 100), "合同的期限为三十天。退款需要书面申请。", fontname="china-s", fontsize=12)
        page = doc.new_page()
        page.insert_text((50, 100), "Rotated page sentence lives here.", fontsize=12)
        page.set_rotation(90)
        doc.save(path)
    return path


@pytest.mark.parametrize("page, quote", [
    (1, SENTENCE),  # Runs over a hyphenated line break
    (1, "the WELL-KNOWN fee"),
    (1, "“quoted” text"),
    (1, "130 days"),
    (1, "3.5 days"),
    (1, "-5 percent"),
    (2, "退款需要书面申请"),
])
def test_exact_quotes(pdf, page, quote):
    assert match_quote(pdf, page, quote) == "exact"


@pytest.mark.parametrize("page, quote", [
    (1, "30 days of the"),  # The page says 130
    (1, "5 days."),  # 3.5
    (1, "5 percent"),  # -5
    (1, "accepted within 140 days"),
    (1, "Refunds are accepted within 30 days of the international purchase date."),
    (1, ""),
    (1, "the"),
    (2, "130 days"),
    (9, "130 days"),
])
def test_wrong_quotes_are_never_exact(pdf, page, quote):
    assert match_quote(pdf, page, quote) != "exact"


def test_nearly_right_quotes_are_close(pdf):
    assert match_quote(pdf, 1, "Refunds are accepted within n = 130 days of the x = 5 purchase date") == "close"
    assert match_quote(pdf, 1, SENTENCE.replace("130", "30")) == "close"


def test_unrelated_or_short_text_has_no_match(pdf):
    assert match_quote(pdf, 1, "Shipping to every country is always completely free") is None
    assert match_quote(pdf, 1, "within 30 days") is None


def test_one_highlight_for_each_line(pdf):
    _, boxes, _, page_count, _ = render_page(pdf, 1, SENTENCE)
    assert len(boxes) == 2
    assert page_count == 3


def test_highlight_on_a_rotated_page_covers_the_words(pdf):
    png, boxes, _, _, _ = render_page(pdf, 3, "Rotated page sentence lives here.")
    image = pymupdf.Pixmap(png)
    left, top, width, height = boxes[0]
    ink = [
        (x / image.width, y / image.height)
        for y in range(0, image.height, 2) for x in range(0, image.width, 2)
        if sum(image.pixel(x, y)[:3]) < 300
    ]
    assert len(ink) > 50
    assert all(left <= x <= left + width and top <= y <= top + height for x, y in ink)


@pytest.fixture
def asked(app, gemini, pdf):
    """The app with the PDF uploaded, and the number of the excerpt from page 1."""
    with open(pdf, "rb") as f:
        app.upload("my doc.pdf", f.read())
    sources = app.ask().json["sources"]
    return app, next(n for n, s in enumerate(sources, 1) if s["page"] == 1)


def test_the_server_decides_what_is_verified(asked, gemini):
    app, excerpt = asked
    gemini.replies["answer"] = {"answer": "A [[1]] B [[2]] C [[3]]", "citations": [
        {"id": 1, "excerpt": excerpt, "quote": "within 130 days"},
        {"id": 2, "excerpt": excerpt, "quote": "within 30 days"},
        {"id": 3, "excerpt": 99, "quote": "z"},
    ]}
    citations = app.ask().json["citations"]
    assert [(c["id"], c["page"], c["match"]) for c in citations] == [(1, 1, "exact"), (2, 1, None)]


@pytest.mark.parametrize("reply", ["not json", "", "[]", '{"answer":null,"citations":[]}', '{"answer":"cut off'])
def test_unreadable_reply_is_handled(asked, gemini, reply):
    gemini.replies["answer"] = reply
    response = asked[0].ask()
    assert response.status_code == 200
    assert response.json["answer"].startswith("I was unable")


def test_missing_pdf_gives_no_false_source(asked, gemini):
    app, excerpt = asked
    os.remove(app.uploads / "my doc.pdf")
    gemini.replies["answer"] = {
        "answer": "A [[1]]", "citations": [{"id": 1, "excerpt": excerpt, "quote": "within 130 days"}],
    }
    response = app.ask()
    assert response.status_code == 200
    assert response.json["citations"] == []


def test_page_viewer(asked):
    app, _ = asked
    pages = "/api/documents/my%20doc.pdf/pages/"
    shown = app.client.post(pages + "1", json={"quote": "within 130 days"}).json
    assert shown["image"].startswith("data:image/png")
    assert len(shown["highlights"]) == 1
    browsed = app.client.post(pages + "2").json
    assert browsed["highlights"] == [] and browsed["page_count"] == 3
    assert app.client.post(pages + "9", json={"quote": "x"}).status_code == 404
    assert app.client.post(pages + "0").status_code == 404
    assert app.client.post(pages + "1", json={"quote": 5}).status_code == 400
    assert app.client.post("/api/documents/no.pdf/pages/1", json={"quote": "x"}).status_code == 404
