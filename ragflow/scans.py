"""Make scanned pages and photos readable: Tesseract first, Gemini as backup.

Only pages without usable text are touched, so ordinary PDFs stay fast. The
OCR-fallback idea comes from the Infrragment project's ``pdf_extract.py``.

Tesseract's words are added to the page as invisible text in the right places,
so search, quotes and highlighting work as on any other page. Gemini's text has
no positions, so it is stored as an attachment inside the PDF instead.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import pymupdf as fitz

from ragflow.pdf_reader import PDF_LOCK, SCAN_ATTACHMENT

logger = logging.getLogger(__name__)

IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png")
# Most pages sent to Gemini for one upload, to protect the user's quota.
MAX_GEMINI_PAGES = 30

_MIN_TEXT_CHARS = 20  # Fewer letters and digits than this means "no usable text".
_OCR_DPI = 300
_MAX_OCR_PX = 3500
_OCR_TIMEOUT_S = 60
_WORKERS = 4
# Each Tesseract process needs 150 MB or more, so small hosts must run fewer at once.
# This counts for all uploads together.
_OCR_SLOTS = threading.BoundedSemaphore(max(1, int(os.getenv("OCR_WORKERS") or _WORKERS)))
# Handwriting and blurred pages come out of OCR as mostly low-confidence words.
_MIN_WORD_CONFIDENCE = 60
_MIN_GOOD_SHARE = 0.6


def image_to_pdf(image_path: str, pdf_path: str) -> None:
    """Turn a photo into a one-page PDF."""
    with PDF_LOCK, fitz.open(image_path) as image:
        data = image.convert_to_pdf()
    with open(pdf_path, "wb") as f:
        f.write(data)


def read_scans(pdf_path: str, transcribe: Callable[[bytes], str]) -> dict[str, list[int]]:
    """Add text to the scanned pages of a PDF, changing the file in place.

    Args:
        pdf_path: The PDF to update. Left untouched if nothing is scanned.
        transcribe: Reads a JPEG of a page and returns its text.

    Returns:
        Page numbers under "ocr", "gemini" and "unread".
    """
    result: dict[str, list[int]] = {"ocr": [], "gemini": [], "unread": []}
    with PDF_LOCK, fitz.open(pdf_path) as doc:
        scanned = [n for n in range(1, len(doc) + 1) if _is_scanned(doc[n - 1])]
        # Never trust an attachment of this name that came with the upload.
        forged = SCAN_ATTACHMENT in doc.embfile_names()
    if not scanned and not forged:
        return result

    if scanned and not shutil.which("tesseract"):
        logger.warning("Tesseract is not installed, so Gemini has to read every scanned page")

    with ThreadPoolExecutor(_WORKERS) as pool:
        layers = dict(zip(scanned, pool.map(lambda n: _ocr_page(pdf_path, n), scanned)))
        result["ocr"] = [n for n in scanned if layers[n]]
        rest = [n for n in scanned if not layers[n]]
        texts = dict(zip(rest, pool.map(
            lambda n: _transcribe_page(pdf_path, n, transcribe), rest[:MAX_GEMINI_PAGES]
        )))
    result["gemini"] = [n for n in rest if texts.get(n)]
    result["unread"] = [n for n in rest if not texts.get(n)]

    info = {str(n): {"source": "ocr"} for n in result["ocr"]}
    info |= {str(n): {"source": "gemini", "text": texts[n]} for n in result["gemini"]}
    out_path = pdf_path + ".new"
    with PDF_LOCK, fitz.open(pdf_path) as doc:
        for n in result["ocr"]:
            page = doc[n - 1]
            page.remove_rotation()  # The layer was read from the page as displayed.
            with fitz.open("pdf", layers[n]) as layer:
                page.show_pdf_page(page.rect, layer, 0, keep_proportion=False)
        if forged:
            doc.embfile_del(SCAN_ATTACHMENT)
        if info:
            doc.embfile_add(SCAN_ATTACHMENT, json.dumps(info, ensure_ascii=False).encode("utf-8"))
        doc.save(out_path, garbage=1, deflate=True)
    os.replace(out_path, pdf_path)
    return result


def _is_scanned(page) -> bool:
    """Whether a page shows something but has almost no text of its own."""
    letters = sum(ch.isalnum() for ch in page.get_text("text"))
    if letters >= _MIN_TEXT_CHARS:
        return False
    return bool(page.get_images()) or (letters == 0 and bool(page.get_drawings()))


def _page_image(
    pdf_path: str, page_num: int, dpi: int, max_px: int, kind: str, gray: bool = False
) -> tuple[bytes, int]:
    """Render a page. Returns the image and the resolution actually used."""
    with PDF_LOCK, fitz.open(pdf_path) as doc:
        page = doc[page_num - 1]
        zoom = min(dpi / 72, max_px / max(page.rect.width, page.rect.height))
        colors = fitz.csGRAY if gray else fitz.csRGB
        pixmap = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), colorspace=colors)
        image = pixmap.tobytes(kind)
        fitz.TOOLS.store_shrink(100)  # Decoded scans are large, and each is needed only once.
        return image, max(70, round(zoom * 72))


def _ocr_page(pdf_path: str, page_num: int) -> bytes | None:
    """Return a PDF holding only the page's invisible text, or None if unreadable."""
    if not shutil.which("tesseract"):
        return None
    with _OCR_SLOTS, tempfile.TemporaryDirectory() as tmp:
        image, dpi = _page_image(pdf_path, page_num, _OCR_DPI, _MAX_OCR_PX, "png", gray=True)
        base = os.path.join(tmp, "page")
        with open(base + ".png", "wb") as f:
            f.write(image)
        del image  # Not needed while Tesseract runs.
        try:
            subprocess.run(
                # psm 1 also detects pages that are sideways or upside down.
                ["tesseract", base + ".png", base, "--psm", "1", "--dpi", str(dpi),
                 "-c", "textonly_pdf=1", "pdf", "tsv"],
                capture_output=True, check=True, timeout=_OCR_TIMEOUT_S,
            )
            with open(base + ".tsv", encoding="utf-8") as f:
                readable = _is_readable(f.read())
            with open(base + ".pdf", "rb") as f:
                return f.read() if readable else None
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("OCR failed on page %d: %s", page_num, exc)
            return None


def _is_readable(tsv: str) -> bool:
    """Judge Tesseract's output by how sure it was of each word."""
    words = [
        (float(row["conf"]), sum(ch.isalnum() for ch in row["text"] or ""))
        for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE)
    ]
    total = sum(size for conf, size in words if conf >= 0)
    good = sum(size for conf, size in words if conf >= _MIN_WORD_CONFIDENCE)
    return good >= _MIN_TEXT_CHARS and good >= _MIN_GOOD_SHARE * total


def _transcribe_page(pdf_path: str, page_num: int, transcribe: Callable[[bytes], str]) -> str:
    """Read a page with Gemini. A failure only loses this page, not the upload."""
    image, _ = _page_image(pdf_path, page_num, 200, 2000, "jpeg")
    try:
        return transcribe(image).strip()
    except Exception as exc:
        logger.warning("Gemini could not read page %d: %s", page_num, exc)
        return ""
