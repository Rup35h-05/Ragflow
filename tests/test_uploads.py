"""Uploading, replacing and naming documents."""

import pytest

from helpers import make_pdf


def test_chunks_keep_their_page_numbers(app):
    long_page = " ".join(f"bravo sentence number {i}." for i in range(80))
    assert app.upload("a.pdf", make_pdf("alpha short.", long_page, "charlie short.")).status_code == 200
    chunks = app.chunks("a.pdf")
    pages = {"alpha": 1, "bravo": 2, "charlie": 3}
    for text, meta in zip(chunks["documents"], chunks["metadatas"]):
        assert [pages[word] for word in pages if word in text] == [meta["page_num"]]


def test_uploading_again_replaces_the_old_version(app):
    app.upload("a.pdf", make_pdf("one", "two", "three"))
    app.upload("a.pdf", make_pdf("delta new version."))
    assert app.chunks("a.pdf")["documents"] == ["delta new version."]


@pytest.mark.parametrize("new_page, embed_error, status", [
    ("echo", RuntimeError("down"), 500),
    ("", None, 400),  # No text to read
])
def test_failed_upload_keeps_the_old_version(app, gemini, new_page, embed_error, status):
    first = make_pdf("delta")
    app.upload("a.pdf", first)
    gemini.embed_error = embed_error
    assert app.upload("a.pdf", make_pdf(new_page)).status_code == status
    assert app.chunks("a.pdf")["documents"] == ["delta"]
    assert (app.uploads / "a.pdf").read_bytes() == first
    assert [f.name for f in app.uploads.iterdir()] == ["a.pdf"], "temporary files left behind"


def test_upload_cannot_leave_its_folder(app):
    assert app.upload("../../evil.pdf", make_pdf("x")).json["document_name"] == "evil.pdf"
    assert list(app.uploads.parent.parent.rglob("evil.pdf")) == [app.uploads / "evil.pdf"]


def test_file_names(app):
    safe = app.server._safe_filename
    assert safe("..\\..\\w.pdf") == "w.pdf"
    assert safe("/etc/报告 1.pdf") == "报告 1.pdf"
    for bad in ("..", "../", ".pdf", "a" * 300 + ".pdf"):
        with pytest.raises(ValueError):
            safe(bad)
