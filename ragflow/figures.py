"""Locate diagrams on PDF pages and crop them out."""

from __future__ import annotations

import pymupdf as fitz

from ragflow.pdf_reader import PDF_LOCK

_MIN_WIDTH, _MIN_HEIGHT = 60, 20  # Points. Smaller drawings are bullets, rules or symbols.
_MAX_PAGE_SHARE = 0.6  # Anything larger is a page background or a scanned page.
_PADDING = 6  # Points added around a position that only Gemini gave.
_EDGE = 0.12  # Share of the page height in which a split diagram ends or resumes.
_MAX_CROP_PX = 2000


def locate_figure(pdf_path: str, page_num: int, box: list) -> list[dict]:
    """Turn Gemini's rough position of a diagram into exact crops.

    Args:
        pdf_path: Path to the PDF.
        page_num: 1-based page number.
        box: Gemini's ``[top, left, bottom, right]``, from 0 to 1000.

    Returns:
        Dicts with keys page and box, where box is ``[left, top, width, height]``
        as fractions of the page. There are several, in order, when page breaks
        split the diagram, and none if the position makes no sense.
    """
    top, left, bottom, right = (min(max(float(v), 0), 1000) / 1000 for v in box)
    with PDF_LOCK, fitz.open(pdf_path) as doc:
        if not 1 <= page_num <= len(doc):
            return []
        page = doc[page_num - 1]
        width, height = page.rect.width, page.rect.height
        rough = fitz.Rect(left * width, top * height, right * width, bottom * height)
        if rough.width < _MIN_WIDTH / 2 or rough.height < _MIN_HEIGHT / 2:
            return []

        frames, drawings = _regions(page)
        frame = max(frames, key=lambda f: _shared_area(f, rough), default=None)
        if frame is None or _overlap(frame, rough) < 0.5:
            # Labels often sit outside the lines of a drawing, so keep both.
            exact = rough + (-_PADDING, -_PADDING, _PADDING, _PADDING)
            for region in frames + drawings:
                if _overlap(region, rough) >= 0.5:
                    exact |= region
            if page.get_pixmap(clip=exact).is_unicolor:
                return []  # Gemini pointed at blank paper.
            return [_part(page, exact)]

        parts = [_part(page, frame)]
        for step in (-1, 1):
            number, current = page_num, frame
            while (number := number + step) in range(1, len(doc) + 1):
                current = _continuation(doc[number - 1 - step], current, doc[number - 1], step)
                if current is None:
                    break
                parts.insert(0 if step < 0 else len(parts), _part(doc[number - 1], current))
        return parts


def crop_page(pdf_path: str, page_num: int, box: list[float]) -> bytes:
    """Return a PNG of part of a page. *box* is as in :func:`locate_figure`'s result.

    Raises:
        IndexError: If the page does not exist.
        ValueError: If the box is empty or outside the page.
    """
    left, top, width, height = box
    if not (0 <= left < 1 and 0 <= top < 1 and 0 < width <= 1 and 0 < height <= 1):
        raise ValueError("The box is outside the page.")
    with PDF_LOCK, fitz.open(pdf_path) as doc:
        if not 1 <= page_num <= len(doc):
            raise IndexError(f"Page {page_num} does not exist.")
        page = doc[page_num - 1]
        w, h = page.rect.width, page.rect.height
        clip = fitz.Rect(left * w, top * h, (left + width) * w, (top + height) * h) & page.rect
        if clip.width < 1 or clip.height < 1:
            raise ValueError("The box is too small.")
        zoom = min(2.0, _MAX_CROP_PX / max(clip.width, clip.height))
        return page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip).tobytes("png")


def _regions(page) -> tuple[list, list]:
    """Return the pictures and shaded or outlined boxes on a page, and its other drawings."""
    limit = _MAX_PAGE_SHARE * page.rect.get_area()

    def usable(rect) -> bool:
        return rect.width >= _MIN_WIDTH and rect.height >= _MIN_HEIGHT and rect.get_area() <= limit

    # Coordinates in the PDF ignore page rotation; rendered pages do not.
    turn = page.rotation_matrix
    drawings = [d for d in page.get_drawings() if d["rect"].get_area() <= limit]
    clusters = [r for r in page.cluster_drawings(drawings=drawings) if usable(r)]
    pictures = [r for r in (fitz.Rect(i["bbox"]) for i in page.get_image_info()) if usable(r)]
    # A box is one filled shape that spans its whole cluster, unlike a table or a graph.
    boxes = [
        c for c in clusters
        if any(d.get("fill") and d["rect"].get_area() >= 0.95 * c.get_area() for d in drawings)
    ]
    others = [c for c in clusters if c not in boxes]
    return [r * turn for r in pictures + boxes], [r * turn for r in others]


def _overlap(a, b) -> float:
    """Return the shared area as a share of the smaller rectangle."""
    return _shared_area(a, b) / min(a.get_area(), b.get_area())


def _shared_area(a, b) -> float:
    shared = fitz.Rect(a) & b
    return 0.0 if shared.is_empty else shared.get_area()


def _continuation(page, frame, other, step: int):
    """Return the rest of *frame* on the previous or next page, if a page break split it."""
    def at_break(rect, on_page, side: int) -> bool:
        height = on_page.rect.height
        return rect.y1 >= (1 - _EDGE) * height if side > 0 else rect.y0 <= _EDGE * height

    if not at_break(frame, page, step):
        return None
    for rect in _regions(other)[0]:
        if at_break(rect, other, -step) and abs(rect.x0 - frame.x0) < 2 and abs(rect.x1 - frame.x1) < 2:
            return rect
    return None


def _part(page, rect) -> dict:
    rect = rect & page.rect
    w, h = page.rect.width, page.rect.height
    box = [rect.x0 / w, rect.y0 / h, rect.width / w, rect.height / h]
    return {"page": page.number + 1, "box": [round(v, 4) for v in box]}
