"""Shared by the tests: a stand-in for Gemini, and small PDFs."""

from __future__ import annotations

import hashlib
import io
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pymupdf
from google.genai import types

REPO = Path(__file__).resolve().parent.parent
SAMPLES = ["Sample - How Neural Networks Learn.pdf", "Sample - Question Bank.pdf"]


def copy_app(folder: Path) -> Path:
    """Copy the app, so that tests never touch the real uploads, index or key."""
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO / "server.py", folder)
    for name in ("ragflow", "static", "sample"):
        shutil.copytree(REPO / name, folder / name, ignore=shutil.ignore_patterns("__pycache__"))
    return folder


def make_pdf(*pages: str) -> bytes:
    """A PDF with one page for each text."""
    with pymupdf.open() as doc:
        for text in pages:
            page = doc.new_page()
            if text:
                page.insert_textbox((40, 40, 550, 800), text, fontsize=9)
        return doc.tobytes()


def fake_embedding(text: str) -> SimpleNamespace:
    return SimpleNamespace(values=[b / 255 for b in hashlib.sha256(text.encode()).digest()])


class FakeGemini:
    """Answers like Gemini, without a network, and records every request.

    Each reply may be text, data to send as JSON, a function of the prompt, or
    an exception to raise.
    """

    _KINDS = {
        "Prepare a document search": "plan",
        "List every exam": "questions",
        "Transcribe": "transcript",
    }

    def __init__(self) -> None:
        self.replies = {
            "plan": {"search_query": "standalone query", "documents": [], "whole_document": False},
            "questions": [],
            "transcript": "",
            "answer": {"found": True, "answer": "ANSWER", "citations": []},
        }
        self.embed_error: Exception | None = None
        self.requests: list[SimpleNamespace] = []
        self.embedded: list[list[str]] = []
        self.client_options: list[dict] = []
        self.models = self

    def client(self, api_key: str, **options) -> FakeGemini:
        self.client_options.append(options)
        return self

    def embed_content(self, model, contents):
        if self.embed_error:
            raise self.embed_error
        self.embedded.append(list(contents))
        self.requests.append(SimpleNamespace(kind="embed"))
        return SimpleNamespace(embeddings=[fake_embedding(text) for text in contents])

    def generate_content(self, model, contents, config=None):
        types.GenerateContentConfig(**(config or {}))  # The real SDK must accept it.
        parts = [contents] if isinstance(contents, str) else list(contents)
        prompt = str(parts[0])
        kind = next((k for start, k in self._KINDS.items() if prompt.startswith(start)), "answer")
        images = sum(not isinstance(part, str) for part in parts)
        self.requests.append(SimpleNamespace(kind=kind, prompt=prompt, images=images, config=config))
        reply = self.replies[kind]
        if callable(reply):
            reply = reply(prompt)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(text=reply if isinstance(reply, str) else json.dumps(reply))

    @property
    def kinds(self) -> list[str]:
        """What was asked for, in order."""
        return [request.kind for request in self.requests]

    @property
    def last(self) -> SimpleNamespace:
        return self.requests[-1]

    def forget(self) -> None:
        """Clear the record, but keep the replies."""
        self.requests.clear()
        self.embedded.clear()


class App:
    """The app in its own folder, with shortcuts for its API."""

    def __init__(self, folder: Path, server) -> None:
        self.server = server
        self.client = server.app.test_client()
        self.uploads = folder / "uploads"

    def post(self, path: str, **body):
        return self.client.post(path, json={"api_key": "k", **body})

    def upload(self, name: str, data: bytes):
        form = {"api_key": "k", "file": (io.BytesIO(data), name)}
        return self.client.post("/api/upload", data=form)

    def ask(self, query: str = "q", history: list | None = None):
        return self.post("/api/chat", query=query, conversation_history=history or [])

    def chunks(self, name: str) -> dict:
        return self.server.shared_workspace.store._collection.get(where={"doc_name": name})
