"""Gemini client setup shared by embedding and generation."""

from __future__ import annotations

from google import genai

# Without a limit, a stalled connection leaves the user waiting forever.
TIMEOUT_MS = 30_000


def make_client(api_key: str) -> genai.Client:
    """Create a client whose requests always give up eventually."""
    return genai.Client(api_key=api_key, http_options={"timeout": TIMEOUT_MS})


def is_timeout(exc: Exception) -> bool:
    """Whether a call failed because Gemini did not answer in time."""
    return "timeout" in type(exc).__name__.lower() or "504" in str(exc)


def explain_error(exc: Exception) -> str:
    """Say what went wrong in words a visitor can use, not Gemini's raw reply."""
    text = str(exc)
    if "RESOURCE_EXHAUSTED" in text:
        return "the Gemini key has reached its usage limit. Please try again later."
    if "UNAVAILABLE" in text:
        return "Gemini is overloaded right now. Please try again in a minute."
    if any(sign in text for sign in ("API_KEY_INVALID", "API key not valid", "PERMISSION_DENIED")):
        return "Gemini did not accept the API key."
    return text
