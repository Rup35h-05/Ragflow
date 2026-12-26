"""PDF text extraction using PyMuPDF (fitz)."""

from __future__ import annotations

import json
import threading

import pymupdf as fitz

# PyMuPDF is not thread-safe, so every use of it must hold this lock.
PDF_LOCK = threading.Lock()

# Attachment in which ragflow.scans records the scanned pages of a PDF.
SCAN_ATTACHMENT = "ragflow-scans.json"


def scan_info(doc) -> dict[int, dict]:
    """Return ``{page number: {"source": "ocr" | "gemini", "text": ...}}``."""
    if SCAN_ATTACHMENT not in doc.embfile_names():
        return {}
    return {int(n): page for n, page in json.loads(doc.embfile_get(SCAN_ATTACHMENT)).items()}


def page_text(page, scan: dict | None) -> str:
    """Return a page's text, including text that Gemini read from a scan."""
    own = page.get_text("text").strip()
    return f"{own}\n{scan['text']}".strip() if scan and "text" in scan else own


def extract_pages(pdf_path: str) -> list[dict]:
    """Extract text from every page of a PDF file.

    Args:
        pdf_path: Absolute or relative path to the PDF file.

    Returns:
        A list of dicts, each containing:
            - page_num (int): 1-based page number.
            - text (str): Extracted text content (may be empty).

    Raises:
        FileNotFoundError: If *pdf_path* does not exist.
        RuntimeError: If the PDF cannot be opened or parsed.
    """
    with PDF_LOCK:
        try:
            doc = fitz.open(pdf_path)
        except Exception as exc:
            raise RuntimeError(f"Failed to open PDF '{pdf_path}': {exc}") from exc

        pages: list[dict] = []
        try:
            scans = scan_info(doc)
            for page_number in range(len(doc)):
                page = doc[page_number]
                pages.append({
                    "page_num": page_number + 1,  # 1-based
                    "text": page_text(page, scans.get(page_number + 1)),
                })
        finally:
            doc.close()

        return pages
