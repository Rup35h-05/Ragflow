"""Started by gunicorn in the deployment tests: the real app with a fake Gemini.

It runs in its own process, so tests steer it with files in its folder:
"embed_down" makes every embedding fail, and "bank_down" those of single texts.
"""

import json
import os
import time
from types import SimpleNamespace

from google import genai

from helpers import fake_embedding


class Models:
    def __init__(self, api_key):
        self.api_key = api_key

    def embed_content(self, model, contents):
        with open("embedded", "a") as f:
            f.write(json.dumps(contents) + "\n")
        if os.path.exists("embed_down") or (os.path.exists("bank_down") and len(contents) == 1):
            raise RuntimeError("down")
        time.sleep(.5)  # Long enough for visitors to arrive meanwhile
        return SimpleNamespace(embeddings=[fake_embedding(text) for text in contents])

    def generate_content(self, model, contents, config=None):
        prompt = contents if isinstance(contents, str) else contents[0]
        if "quota?" in prompt:
            raise RuntimeError("429 RESOURCE_EXHAUSTED {'error': raw}")
        if "badkey?" in prompt:
            raise RuntimeError("400 API key not valid. {'error': raw}")
        documents = prompt.split("=== USER QUESTION")[0].lower()
        answer = f"key={self.api_key} zebra={'zebra' in documents}"
        return SimpleNamespace(text=json.dumps({"found": True, "answer": answer, "citations": []}))


genai.Client = lambda api_key, **options: SimpleNamespace(models=Models(api_key))

from server import app  # noqa: E402, F401
