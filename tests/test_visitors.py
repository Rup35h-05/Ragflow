"""Visitors are kept apart, and everyone starts with the sample documents."""

import os
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

import pytest

from helpers import SAMPLES, make_pdf
from live_server import Browser

SECRET = "The zebra password is stripes for tonight."


def folders(server) -> set[str]:
    return set(os.listdir(server.visitors)) if server.visitors.exists() else set()


@pytest.fixture
def owner(live_server):
    """A visitor who uploaded a secret, and the name of their folder."""
    before = folders(live_server)
    browser = Browser(live_server)
    assert browser.upload("secret.pdf", make_pdf(SECRET)).status == 200
    [folder] = folders(live_server) - before
    return browser, folder


def test_opening_the_page_creates_nothing(live_server):
    before = folders(live_server)
    assert b"RAGFlow" in Browser(live_server).get("/").data
    assert folders(live_server) == before


def test_cookie(visitor):
    cookie = visitor.get("/").headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie and "Secure" not in cookie
    behind_https = visitor.get("/", **{"X-Forwarded-Proto": "https"})
    assert "Secure" in behind_https.headers["Set-Cookie"]


def test_many_new_visitors_at_once_share_one_sample_index(own_live_server):
    visitors = [Browser(own_live_server) for _ in range(10)]
    for visitor in visitors:
        visitor.get("/")
    with ThreadPoolExecutor(10) as pool:
        assert list(pool.map(Browser.documents, visitors)) == [SAMPLES] * 10
        assert list(pool.map(Browser.documents, [visitors[0]] * 6)) == [SAMPLES] * 6
    assert len(own_live_server.embedded()) == len(SAMPLES), "samples were embedded more than once"


def test_uploads_are_private(owner, visitor):
    owner, folder = owner
    assert owner.documents() == [*SAMPLES, "secret.pdf"]
    assert visitor.documents() == SAMPLES
    assert owner.ask("what is the password").endswith("zebra=True")
    assert visitor.ask("what is the password").endswith("zebra=False")


def test_other_visitors_cannot_reach_a_file(owner, visitor):
    owner, folder = owner
    crop = "/api/documents/secret.pdf/pages/1/figure?box=0,0,1,1"
    assert owner.get(crop).status == 200
    assert visitor.get(crop).status == 404
    assert visitor.post("/api/documents/secret.pdf/pages/1").status == 404
    assert visitor.post("/api/exam/questions", document="secret.pdf").status == 400
    assert visitor.post("/api/exam/answer", question="x", marks=1, documents=["secret.pdf"]).status == 400
    check = visitor.post("/api/confidence", query="x", answer="Zebra.", pages=[{"doc_name": "secret.pdf", "page": 1}])
    assert check.status == 500 and "no longer available" in check.json["message"]
    for path in (f"..%2F{folder}%2Fsecret.pdf", f"..%5C{folder}%5Csecret.pdf",
                 f"%2e%2e/{folder}/secret.pdf", f"visitors%2F{folder}%2Fsecret.pdf"):
        assert visitor.post(f"/api/documents/{path}/pages/1").status in (404, 405)


def test_other_visitors_cannot_change_a_file(owner, visitor):
    owner, _ = owner
    visitor.delete("/api/documents/secret.pdf")
    assert owner.post("/api/documents/secret.pdf/pages/1").status == 200
    visitor.upload("secret.pdf", make_pdf("Plain text about lions and tigers here."))
    assert owner.ask().endswith("zebra=True")
    assert visitor.ask().endswith("zebra=False")


def test_deleting_a_sample_lasts_for_that_visitor_only(live_server, visitor):
    visitor.delete("/api/documents/" + quote(SAMPLES[0]))
    assert visitor.documents() == SAMPLES[1:]
    assert Browser(live_server).documents() == SAMPLES


def test_made_up_cookie_gets_a_fresh_space(live_server, visitor):
    before = folders(live_server)
    visitor.get("/api/documents", Cookie="ragflow_visitor=../../evil")
    assert len(folders(live_server) - before) == 1
    assert not list(live_server.folder.rglob("evil"))


def test_cookie_is_not_in_folder_names_or_the_log(owner, live_server):
    owner, _ = owner
    [cookie] = owner.cookies
    assert not any(cookie.value in name for name in folders(live_server))
    assert cookie.value not in live_server.log.read_text()


def test_documents_survive_a_restart_but_not_a_week_unused(own_live_server):
    server = own_live_server
    visitor = Browser(server)
    visitor.upload("secret.pdf", make_pdf(SECRET))
    server.stop()
    server.start()
    assert visitor.documents() == [*SAMPLES, "secret.pdf"]
    assert visitor.ask().endswith("zebra=True")

    [folder] = folders(server)
    long_ago = time.time() - 8 * 86400
    os.utime(server.visitors / folder, (long_ago, long_ago))
    Browser(server).documents()  # A new visitor sets off the cleaning
    assert folder not in folders(server)
    with sqlite3.connect(server.folder / "chroma_data" / "chroma.sqlite3") as db:
        indexes = [name for name, in db.execute("select name from collections")]
    assert folder not in indexes
    assert "ragflow_docs" in indexes, "the shared local space must stay"
    assert visitor.documents() == SAMPLES


def test_page_works_without_samples_while_gemini_is_down(own_live_server):
    embed_down, bank_down = own_live_server.folder / "embed_down", own_live_server.folder / "bank_down"
    embed_down.touch()
    visitor = Browser(own_live_server)
    assert visitor.documents() == []
    bank_down.touch()
    embed_down.unlink()
    assert visitor.documents() == [], "samples are shown all together or not at all"
    bank_down.unlink()
    assert visitor.documents() == SAMPLES
