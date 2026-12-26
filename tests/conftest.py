"""Fixtures: a fresh copy of the app for each test, talking to a fake Gemini."""

import importlib
import sys

import pytest
from google import genai

from helpers import App, FakeGemini, copy_app
from live_server import Browser, LiveServer


def _app_modules() -> list[str]:
    return [name for name in sys.modules if name.split(".")[0] in ("server", "ragflow")]


@pytest.fixture
def gemini():
    return FakeGemini()


@pytest.fixture
def app(tmp_path, monkeypatch, gemini):
    """The app as "python server.py" runs it: one shared set of documents."""
    folder = copy_app(tmp_path / "app")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(genai, "Client", gemini.client)
    monkeypatch.syspath_prepend(folder)
    original = {name: sys.modules.pop(name) for name in _app_modules()}
    try:
        server = importlib.import_module("server")
        assert server.BASE_DIR == str(folder)
        server.app.config["PRIVATE_VISITORS"] = False
        yield App(folder, server)
    finally:
        for name in _app_modules():
            del sys.modules[name]
        sys.modules.update(original)


@pytest.fixture(scope="module")
def live_server(tmp_path_factory):
    """The app as it is deployed, shared by a file's tests. Each new Browser is a new visitor."""
    server = LiveServer(tmp_path_factory.mktemp("live") / "app")
    yield server
    server.stop()


@pytest.fixture
def own_live_server(tmp_path):
    """A deployed app for one test only, which may restart or break it."""
    server = LiveServer(tmp_path / "app")
    yield server
    server.stop()


@pytest.fixture
def visitor(live_server):
    return Browser(live_server)
