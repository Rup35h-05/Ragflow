"""The app as Docker runs it, with a key on the server."""

import pytest

from helpers import make_pdf
from live_server import SERVER_KEY


def test_config(visitor):
    assert visitor.get("/api/config").json == {"has_server_key": True, "private_visitors": True}


def test_visitors_need_no_key_but_may_use_their_own(visitor):
    assert visitor.upload("n.pdf", make_pdf("Some notes.")).status == 200
    assert visitor.ask(api_key="").startswith(f"key={SERVER_KEY} ")
    assert visitor.ask(api_key="mine").startswith("key=mine ")


@pytest.mark.parametrize("path", ["/", "/static/app.js", "/static/exam.js", "/api/config", "/api/documents"])
def test_key_is_never_sent_to_the_browser(visitor, path):
    response = visitor.get(path)
    assert response.status == 200
    assert SERVER_KEY.encode() not in response.data


@pytest.mark.parametrize("query, message", [("quota?", "usage limit"), ("badkey?", "did not accept")])
def test_gemini_errors_are_put_in_plain_words(visitor, query, message):
    text = visitor.post("/api/chat", query=query).json["message"]
    assert message in text
    assert "raw" not in text


@pytest.mark.parametrize("path", ["/api/chat", "/api/confidence", "/api/exam/answer", "/api/exam/questions"])
@pytest.mark.parametrize("body", [b"[1]", b'"x"', b"{bad", b'{"query":5}'])
def test_junk_requests(visitor, path, body):
    response = visitor.request("POST", path, body, {"Content-Type": "application/json"})
    assert response.status == 400
    assert response.json["message"]


def test_too_large_upload(visitor):
    try:
        response = visitor.upload("big.pdf", b"%PDF-" + b"0" * (51 * 1024 * 1024))
    except OSError:
        return  # Refused before everything was sent
    assert response.status == 413
    assert "50 MB" in response.json["message"]


def test_deleting_a_document(visitor, live_server):
    visitor.upload("gone.pdf", make_pdf("Some notes."))
    assert visitor.post("/api/documents/gone.pdf/pages/1").status == 200
    assert visitor.delete("/api/documents/gone.pdf").status == 200
    assert visitor.post("/api/documents/gone.pdf/pages/1").status == 404
    assert not list(live_server.folder.rglob("gone.pdf"))


def test_delete_cannot_leave_the_uploads_folder(visitor, live_server):
    visitor.delete("/api/documents/..%5C..%5Cserver.py")
    assert (live_server.folder / "server.py").exists()
