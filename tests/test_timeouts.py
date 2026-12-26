"""Gemini stalling: the real SDK against a local server, with shorter time limits."""

import json
import sys
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from google import genai

from helpers import make_pdf

STALL_S = 6


class StallingGemini:
    """A local server in place of Google's."""

    def __init__(self) -> None:
        self.stalls = Counter()  # How many of the next requests of a kind get no reply
        self.answer_delay = 0.0
        self.kinds: list[str] = []
        self.clients_without_limit = 0
        self._real_client = genai.Client
        gemini = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                reply = gemini.reply(self.path, body)
                if reply is None:
                    return
                data = json.dumps(reply).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def reply(self, path: str, body: dict) -> dict | None:
        if "batchEmbed" in path:
            return {"embeddings": [{"values": [1.0, 2.0]} for _ in body["requests"]]}
        prompt = body["contents"][0]["parts"][0]["text"]
        kind = "plan" if prompt.startswith("Prepare a document search") else "answer"
        self.kinds.append(kind)
        if self.stalls[kind]:
            self.stalls[kind] -= 1
            time.sleep(STALL_S)
            return None
        if kind == "answer":
            time.sleep(self.answer_delay)
            data = {"found": True, "answer": "OK", "citations": []}
        else:
            data = {"search_query": "q", "documents": [], "whole_document": False}
        return {"candidates": [{"content": {"role": "model", "parts": [{"text": json.dumps(data)}]}}]}

    def client(self, api_key: str, http_options: dict | None = None):
        self.clients_without_limit += not (http_options or {}).get("timeout")
        url = f"http://127.0.0.1:{self.server.server_port}"
        return self._real_client(api_key=api_key, http_options={**(http_options or {}), "base_url": url})


@pytest.fixture
def gemini():
    fake = StallingGemini()
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


@pytest.fixture
def timed_ask(app, gemini, monkeypatch):
    """Ask a question that needs a plan, and return the response and the seconds it took."""
    brain = sys.modules["ragflow.brain"]
    monkeypatch.setattr(sys.modules["ragflow.gemini"], "TIMEOUT_MS", 4000)
    monkeypatch.setattr(brain, "_FIRST_TIMEOUT_MS", 700)
    monkeypatch.setitem(brain._PLAN_CONFIG["http_options"], "timeout", 1000)
    assert app.upload("big.pdf", make_pdf(*[f"Text {i}" for i in range(26)])).status_code == 200

    def ask():
        start = time.monotonic()
        response = app.ask()
        return response, time.monotonic() - start
    return ask


def test_limits_fit_together():
    from ragflow import brain, gemini as client
    # Gemini rejects limits under 10 seconds.
    assert 10_000 < brain._FIRST_TIMEOUT_MS < client.TIMEOUT_MS
    assert brain._PLAN_CONFIG["http_options"]["timeout"] >= 10_000


def test_every_client_has_a_limit(timed_ask, gemini):
    timed_ask()
    assert gemini.clients_without_limit == 0


def test_stalled_plan_still_gets_an_answer(timed_ask, gemini):
    gemini.stalls["plan"] = 1
    response, seconds = timed_ask()
    assert response.json["answer"] == "OK"
    assert seconds < STALL_S


def test_stalled_answer_is_retried_early(timed_ask, gemini):
    gemini.stalls["answer"] = 1
    response, seconds = timed_ask()
    assert response.json["answer"] == "OK"
    assert gemini.kinds.count("answer") == 2
    assert seconds < 4, "waited for the full limit"


def test_answer_slower_than_the_first_limit_still_arrives(timed_ask, gemini):
    gemini.answer_delay = 1.1
    assert timed_ask()[0].json["answer"] == "OK"


def test_answer_stalling_twice_gives_a_clear_error(timed_ask, gemini):
    gemini.stalls["answer"] = 2
    response, seconds = timed_ask()
    assert response.status_code == 500
    assert "too long" in response.json["message"]
    assert seconds > 4
