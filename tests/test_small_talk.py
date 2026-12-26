"""Greetings, thanks and goodbyes are answered at once, without Gemini."""

import pytest

from helpers import SAMPLES, make_pdf
from ragflow.small_talk import reply_to_small_talk


@pytest.mark.parametrize("message, start", [
    ("hi", "Hi!"), ("Hi!", "Hi!"), ("HELLO", "Hi!"), ("hiiiii", "Hi!"), ("heyy", "Hi!"), ("hi 👋", "Hi!"),
    ("hey there, how are you?", "Hi!"), ("Good morning RAGFlow", "Hi!"), ("what's up", "Hi!"), ("what’s up", "Hi!"),
    ("thanks", "You're welcome"), ("ok thank you so much!!", "You're welcome"),
    ("Great, thanks for the help", "You're welcome"), ("hi, thanks", "You're welcome"),
    ("bye", "Goodbye"), ("Good night", "Goodbye"), ("thanks, see you tomorrow", "Goodbye"),
])
def test_small_talk(message, start):
    assert reply_to_small_talk(message, ["a.pdf"]).startswith(start)


@pytest.mark.parametrize("message", [
    "hi, what is backpropagation?",
    "hello world program",
    "what is a perceptron",
    "thanks, now explain dropout",
    "say hi in the notes",
    "good",
    "ok",  # May answer something said earlier
    "yes",
    "nice",
    "how are you calculating the loss?",
    "What does the letter say after good morning?",
    "highway",
    "hi " * 100,
    "?",
    "你好吗",
])
def test_everything_else_gets_a_real_answer(message):
    assert reply_to_small_talk(message, ["a.pdf"]) is None


def test_greeting_suggests_what_to_do_next():
    assert "Upload" in reply_to_small_talk("hi", [])
    assert "artificial neuron" in reply_to_small_talk("hi", SAMPLES)
    assert reply_to_small_talk("hi", ["mine.pdf"]) == "Hi! Ask me anything about your documents."


def test_chat_replies_without_gemini_or_a_key(app, gemini):
    app.upload("a.pdf", make_pdf("Some notes."))
    gemini.forget()
    response = app.client.post("/api/chat", json={"query": " hi "})
    assert response.status_code == 200
    assert response.json == {
        "answered": False, "answer": "Hi! Ask me anything about your documents.",
        "citations": [], "figures": [], "sources": [],
    }
    assert gemini.requests == []


def test_question_after_a_greeting_reaches_gemini(app, gemini):
    app.upload("a.pdf", make_pdf("Some notes."))
    gemini.forget()
    assert app.ask("hi, what is in my notes?").json["answer"] == "ANSWER"
    assert gemini.kinds == ["answer"]
