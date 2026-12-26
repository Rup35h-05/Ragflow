"""Runs the app with the Dockerfile's own command, and visits it like a browser."""

from __future__ import annotations

import http.cookiejar
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from types import SimpleNamespace

from helpers import REPO, copy_app

SERVER_KEY = "SERVERKEY"


class LiveServer:
    def __init__(self, folder: Path) -> None:
        self.folder = copy_app(folder)
        self.log = folder / "log"
        self.visitors = folder / "uploads" / "visitors"
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.start()

    def start(self) -> None:
        command = re.search(r"^CMD exec gunicorn (.*)$", (REPO / "Dockerfile").read_text(), re.M)[1]
        command = command.replace("server:app", "fake_app:app")
        env = {
            **os.environ,
            "PORT": str(self.port),
            "GEMINI_API_KEY": f" {SERVER_KEY} \n",
            "PYTHONPATH": str(REPO / "tests"),
        }
        with open(self.log, "a") as log:
            self.process = subprocess.Popen(
                ["sh", "-c", f'exec "{sys.executable}" -m gunicorn {command}'],
                cwd=self.folder, env=env, stdout=log, stderr=subprocess.STDOUT,
            )
        for _ in range(120):
            try:
                Browser(self).get("/static/app.js")
                return
            except OSError:
                if self.process.poll() is not None:
                    break
                time.sleep(.5)
        self.stop()
        raise RuntimeError("The server did not start:\n" + self.log.read_text())

    def stop(self) -> None:
        self.process.terminate()
        self.process.wait(20)

    def embedded(self) -> list[list[str]]:
        """The texts of every embedding request so far."""
        return [json.loads(line) for line in (self.folder / "embedded").read_text().splitlines()]


class Browser:
    """One visitor, with their own cookies."""

    def __init__(self, server: LiveServer) -> None:
        self._url = f"http://127.0.0.1:{server.port}"
        self.cookies = http.cookiejar.CookieJar()
        self._opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cookies))

    def request(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None):
        request = urllib.request.Request(self._url + path, data=body, headers=headers or {}, method=method)
        try:
            response = self._opener.open(request, timeout=60)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            data = response.read()
        try:
            parsed = json.loads(data)
        except ValueError:
            parsed = None
        return SimpleNamespace(status=response.status, headers=response.headers, data=data, json=parsed)

    def get(self, path: str, **headers):
        return self.request("GET", path, headers=headers)

    def post(self, path: str, **body):
        return self.request("POST", path, json.dumps(body).encode(), {"Content-Type": "application/json"})

    def delete(self, path: str):
        return self.request("DELETE", path)

    def upload(self, name: str, data: bytes):
        edge = uuid.uuid4().hex
        body = (
            f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n\r\n'.encode()
            + data + f"\r\n--{edge}--\r\n".encode()
        )
        return self.request("POST", "/api/upload", body, {"Content-Type": "multipart/form-data; boundary=" + edge})

    def documents(self) -> list[str]:
        return [d["name"] for d in self.get("/api/documents").json["documents"]]

    def ask(self, query: str = "What do my notes say?", **body) -> str:
        return self.post("/api/chat", query=query, **body).json["answer"]
