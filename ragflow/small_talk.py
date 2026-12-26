"""Instant replies to greetings, thanks and goodbyes, without asking Gemini."""

from __future__ import annotations

import re

# Longer messages are never only small talk.
_MAX_CHARS = 80

_GREETINGS = (
    "hi", "hii", "hello", "helo", "hey", "heyy", "heya", "hiya", "yo", "howdy", "greetings", "namaste",
    "good morning", "good afternoon", "good evening", "how are you", "how are you doing", "how r u",
    "hows it going", "whats up", "sup", "nice to meet you",
)
_THANKS = ("thanks", "thank you", "thank u", "thankyou", "thx", "ty", "tysm", "many thanks")
_GOODBYES = (
    "bye", "byee", "bye bye", "goodbye", "good bye", "good night", "see you", "see ya", "cya", "take care",
    "have a good day", "have a nice day", "have a great day",
)
# Words that go with the above, but are not small talk on their own.
_FILLERS = (
    "there", "ragflow", "bot", "again", "all", "everyone", "today", "friend", "bro", "sir", "ok", "okay",
    "oh", "great", "cool", "nice", "perfect", "awesome", "got it", "so much", "a lot", "very much",
    "for that", "for the help", "for your help", "for now", "now", "later", "soon", "tomorrow", "and",
)

# A question the sample document answers.
_SAMPLE = "Sample - How Neural Networks Learn.pdf"
_SAMPLE_QUESTION = "What are the parts of an artificial neuron?"


def _any_of(*phrases: str) -> str:
    return "(?:" + "|".join(sorted(phrases, key=len, reverse=True)) + ")"


_ONLY_SMALL_TALK = re.compile(f"(?:{_any_of(*_GREETINGS, *_THANKS, *_GOODBYES, *_FILLERS)} )+")
# The last thing said matters most, so "hi, thanks, bye" is a goodbye.
_KINDS = [
    (kind, re.compile(rf"\b{_any_of(*phrases)}\b"))
    for kind, phrases in (("goodbye", _GOODBYES), ("thanks", _THANKS), ("greeting", _GREETINGS))
]


def reply_to_small_talk(message: str, doc_names: list[str]) -> str | None:
    """Return a reply if the whole message is small talk, and None if it needs a real answer.

    Args:
        message: What the user typed.
        doc_names: The user's documents, to suggest what to do next.
    """
    if len(message) > _MAX_CHARS:
        return None
    words = re.sub(r"[\W_]+", " ", re.sub(r"['’]", "", message.lower())).strip()
    words = re.sub(r"(.)\1{2,}", r"\1", words)  # "hiiii" is "hi"
    if not _ONLY_SMALL_TALK.fullmatch(words + " "):
        return None
    kind = next((kind for kind, pattern in _KINDS if pattern.search(words)), None)
    if kind == "goodbye":
        return "Goodbye! Come back any time you have a question about your documents."
    if kind == "thanks":
        return "You're welcome! Ask me if anything else in your documents is unclear."
    if kind == "greeting":
        if not doc_names:
            return "Hi! Upload a PDF or a photo of your notes, then ask me anything about it."
        example = f', such as "{_SAMPLE_QUESTION}"' if _SAMPLE in doc_names else "."
        return f"Hi! Ask me anything about your documents{example}"
    return None
