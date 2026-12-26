"""Locate quoted passages in a PDF and render the page they appear on."""

from __future__ import annotations

import unicodedata
from collections import Counter
from difflib import SequenceMatcher

import pymupdf as fitz

from ragflow.pdf_reader import PDF_LOCK, page_text, scan_info

_MIN_QUOTE_CHARS = 5  # Anything shorter matches almost any page.
_MAX_IMAGE_PX = 2000
_CLOSE_MATCH = 0.6  # Share of a quote's words that must appear together, in order.
_MIN_CLOSE_WORDS = 4
_CHAR_MAP = str.maketrans({
    "‘": "'", "’": "'", "“": '"', "”": '"',
    "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-", "−": "-",
    "\u00ad": None,  # soft hyphen
})


def match_quote(pdf_path: str, page_num: int, quote: str) -> str | None:
    """Check how *quote* appears on a page.

    Returns:
        "exact" if it is there word for word, "close" if most of its words are
        there together, such as a sentence whose equation is a drawing in the
        PDF, "unplaced" if Gemini read it from a scan so its position is
        unknown, or None.
    """
    with PDF_LOCK, fitz.open(pdf_path) as doc:
        if not 1 <= page_num <= len(doc):
            return None
        return _locate(doc[page_num - 1], quote, scan_info(doc).get(page_num))[1]


def read_page(pdf_path: str, page_num: int, with_image: bool = False) -> tuple[str, bytes | None, bool]:
    """Return a page's text, a JPEG of it if asked, and whether it is a scan.

    Equations and diagrams are often drawings, which the text leaves out.

    Raises:
        IndexError: If the page does not exist.
    """
    with PDF_LOCK, fitz.open(pdf_path) as doc:
        if not 1 <= page_num <= len(doc):
            raise IndexError(f"Page {page_num} does not exist.")
        page = doc[page_num - 1]
        image = None
        if with_image:
            zoom = min(1.6, _MAX_IMAGE_PX / max(page.rect.width, page.rect.height))
            image = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom)).tobytes("jpeg")
        scan = scan_info(doc).get(page_num)
        return page_text(page, scan), image, scan is not None


def render_page(
    pdf_path: str, page_num: int, quote: str = ""
) -> tuple[bytes, list[list[float]], str | None, int, bool]:
    """Render a page and find where *quote*, if any, appears on it.

    Returns:
        PNG bytes, one ``[left, top, width, height]`` box per highlighted line
        as fractions of the page size, how the quote matched (see
        :func:`match_quote`), the number of pages in the document, and
        whether the page is a scan.

    Raises:
        IndexError: If the page does not exist.
    """
    with PDF_LOCK, fitz.open(pdf_path) as doc:
        if not 1 <= page_num <= len(doc):
            raise IndexError(f"Page {page_num} does not exist.")
        page = doc[page_num - 1]
        width, height = page.rect.width, page.rect.height
        zoom = min(2.0, _MAX_IMAGE_PX / max(width, height))
        png = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom)).tobytes("png")
        boxes = []
        scan = scan_info(doc).get(page_num)
        rects, match = _locate(page, quote, scan)
        for rect in rects:
            # Text coordinates ignore page rotation; the image does not.
            rect = rect * page.rotation_matrix
            boxes.append([rect.x0 / width, rect.y0 / height, rect.width / width, rect.height / height])
        return png, boxes, match, len(doc), scan is not None


def _locate(page, quote: str, scan: dict | None) -> tuple[list, str | None]:
    """Return one rectangle per line covered by *quote*, and how it matched."""
    words = page.get_text("words")
    span, match = _find_exact(words, quote), "exact"
    if span is None:
        span, match = _find_close(words, quote), "close"
    if span is None:
        transcript = [("", "", "", "", word) for word in (scan or {}).get("text", "").split()]
        found = _find_exact(transcript, quote) or _find_close(transcript, quote)
        return [], "unplaced" if found else None

    lines: dict[tuple[int, int], fitz.Rect] = {}
    for x0, y0, x1, y1, _, block, line, *_ in words[span[0]:span[1] + 1]:
        key = (block, line)
        lines[key] = lines.get(key, fitz.Rect()) | fitz.Rect(x0, y0, x1, y1)
    return list(lines.values()), match


def _find_exact(words: list, quote: str) -> tuple[int, int] | None:
    """Find the first and last word of a word-for-word match."""
    needle = "".join(ch for ch, _ in _normalise([quote]))
    if len(needle) < _MIN_QUOTE_CHARS:
        return None
    chars = _normalise([w[4] for w in words])
    haystack = "".join(ch for ch, _ in chars)
    start = haystack.find(needle)
    while start != -1:
        end = start + len(needle)
        if _is_whole_match(chars, start, end):
            return chars[start][1], chars[end - 1][1]
        start = haystack.find(needle, start + 1)
    return None


def _find_close(words: list, quote: str) -> tuple[int, int] | None:
    """Find the stretch of the page sharing the most words with *quote*."""
    def simplify(word: str) -> str:
        # Lone symbols like "x" or "0" come from equations the page text lacks.
        text = "".join(ch for ch, _ in _normalise([word]) if ch.isalnum())
        return text if len(text) > 1 else ""

    wanted = [w for w in map(simplify, quote.split()) if w]
    on_page = [(w, i) for i, word in enumerate(words) if (w := simplify(word[4]))]
    needed = max(_MIN_CLOSE_WORDS, _CLOSE_MATCH * len(wanted))
    size = len(wanted) + len(wanted) // 4
    counts = Counter(wanted)
    matcher = SequenceMatcher(autojunk=False)
    matcher.set_seq2(wanted)

    best, best_score = None, 0
    for start in range(max(1, len(on_page) - size + 1)):
        window = [w for w, _ in on_page[start:start + size]]
        # Cheap upper bound first: comparing word order is much slower.
        if (Counter(window) & counts).total() < max(needed, best_score + 1):
            continue
        matcher.set_seq1(window)
        blocks = [b for b in matcher.get_matching_blocks() if b.size]
        score = sum(b.size for b in blocks)
        if score >= needed and score > best_score:
            best_score = score
            last = blocks[-1]
            best = on_page[start + blocks[0].a][1], on_page[start + last.a + last.size - 1][1]
    return best


def _normalise(words: list[str]) -> list[tuple[str, int]]:
    """Flatten text to ``(character, word index)`` pairs without whitespace.

    Ignores differences that come from PDF layout rather than wording: line
    breaks, ligatures, curly quotes, letter case and hyphenation.
    """
    chars = [
        (ch, i)
        for i, word in enumerate(words)
        for ch in unicodedata.normalize("NFKD", word.translate(_CHAR_MAP)).casefold()
        if not ch.isspace()
    ]
    return [
        pair for n, pair in enumerate(chars)
        if not (
            pair[0] == "-"
            and 0 < n < len(chars) - 1
            and chars[n - 1][0].isalpha()
            and chars[n + 1][0].isalpha()
        )
    ]


def _is_whole_match(chars: list[tuple[str, int]], start: int, end: int) -> bool:
    """Reject matches that cut a word or number, like "30 days" in "130 days"."""
    def neighbour(pos: int, edge: int) -> str:
        same_word = 0 <= pos < len(chars) and chars[pos][1] == chars[edge][1]
        return chars[pos][0] if same_word else ""

    def joined(a: str, b: str) -> bool:
        # Scripts from Thai onwards (including Chinese and Japanese) are mostly
        # written without spaces, so a "word" there can be a whole line.
        return a.isalnum() and b.isalnum() and ord(a) < 0x0E00 and ord(b) < 0x0E00

    first, last = chars[start][0], chars[end - 1][0]
    before, after = neighbour(start - 1, start), neighbour(end, end - 1)
    if joined(before, first) or joined(last, after):
        return False
    if first.isdigit() and before in (".", ",", "-"):
        return False
    return not (last.isdigit() and after in (".", ",", "-") and neighbour(end + 1, end - 1).isdigit())
