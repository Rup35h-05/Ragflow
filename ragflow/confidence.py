"""Rate how well an answer is backed by the document pages it was built from."""

from __future__ import annotations

import re

MARKER_RE = re.compile(r"\[\[(\d+(?:\s*,\s*\d+)*)\]\]")
_LIST_BULLET_RE = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
# Ends of sentences, keeping any citation markers with the sentence they follow.
_SENTENCE_RE = re.compile(r"(?:[.!?](?:\s*\[\[[\d,\s]+\]\])*(?=\s)|[。！？](?:\s*\[\[[\d,\s]+\]\])*)")

VERDICTS = ("supported", "partly", "unsupported", "contradicted", "not_a_claim")


def split_statements(answer: str) -> list[dict]:
    """Break an answer into sentences and list items.

    Done here rather than by the model, so none can be skipped unnoticed.

    Returns:
        Dicts with keys text (markers and Markdown removed) and citation_ids.
    """
    statements = []
    for line in answer.splitlines():
        line = _LIST_BULLET_RE.sub("", line)
        start = 0
        ends = [m.end() for m in _SENTENCE_RE.finditer(line)] + [len(line)]
        for end in ends:
            part, start = line[start:end], end
            text = MARKER_RE.sub("", part).replace("**", "").replace("`", "")
            text = re.sub(r"\s+([.,;:!?])", r"\1", text).strip(" #*\t")
            if any(ch.isalnum() for ch in text):
                ids = [int(i) for group in MARKER_RE.findall(part) for i in group.split(",")]
                statements.append({"text": text, "citation_ids": ids})
    return statements


def rate_answer(statements: list[dict], verdicts: dict[int, dict]) -> dict | None:
    """Combine the verdicts on each statement into a rating.

    Args:
        statements: Output of :func:`split_statements`.
        verdicts: Dicts with keys verdict and reason, keyed by the statement's
            position counting from 1. Missing ones count as unchecked.

    Returns:
        None when the answer makes no claims, such as "I don't have enough
        information". Otherwise a dict with level, supported, total and claims.
    """
    claims = []
    for number, statement in enumerate(statements, 1):
        found = verdicts.get(number, {})
        status = found.get("verdict")
        if status == "not_a_claim":
            continue
        if status not in VERDICTS:
            status = "unchecked"
        claims.append({**statement, "status": status, "reason": found.get("reason", "")})
    if not claims:
        return None

    total = len(claims)
    supported = sum(c["status"] == "supported" for c in claims)
    partly = sum(c["status"] == "partly" for c in claims)
    if supported == total:
        level = "high"
    elif supported + partly / 2 < total / 2 or any(c["status"] == "contradicted" for c in claims):
        level = "low"
    else:
        level = "medium"
    return {"level": level, "supported": supported, "total": total, "claims": claims}
