"""Scanned pages and photos: Tesseract first, Gemini as backup."""

import io
import shutil

import pymupdf
import pytest
from PIL import Image, ImageFilter

from ragflow import scans
from ragflow.citations import match_quote, render_page
from ragflow.pdf_reader import SCAN_ATTACHMENT, extract_pages

pytestmark = pytest.mark.skipif(not shutil.which("tesseract"), reason="Tesseract is not installed")

NOTE = "Handwritten note: backpropagation computes gradients layer by layer using the chain rule."
LINES = [
    "Neural networks learn patterns directly from data.",
    "They generalise well to inputs never seen before.",
    "Parallel hardware makes their training much faster.",
    "Fault tolerance is another important benefit here.",
]
DPI = 200


def photo_of_text() -> Image.Image:
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((60, 120), LINES, fontsize=15, lineheight=1.8)
        return Image.open(io.BytesIO(page.get_pixmap(dpi=DPI).tobytes("png"))).convert("RGB")


def encode(image: Image.Image, kind: str = "JPEG", **options) -> bytes:
    data = io.BytesIO()
    image.save(data, kind, **options)
    return data.getvalue()


CLEAR = photo_of_text()
BLURRED = CLEAR.filter(ImageFilter.GaussianBlur(14))


def highlight(path, page: int, quote: str):
    """The kind of match, whether the page is a scan, and the share of its ink highlighted."""
    png, boxes, match, _, scanned = render_page(str(path), page, quote)
    if not boxes:
        return match, scanned, None
    image = Image.open(io.BytesIO(png)).convert("L")
    left, top, width, height = boxes[0]
    box = image.crop((int(left * image.width), int(top * image.height),
                      int((left + width) * image.width), int((top + height) * image.height)))

    def ink(part):
        return sum(part.histogram()[:120])
    return match, scanned, ink(box) / ink(image)


@pytest.fixture(scope="module")
def scanned(tmp_path_factory):
    """A PDF of ordinary, scanned, blurred and blank pages, and how each was read."""
    path = str(tmp_path_factory.mktemp("pdf") / "s.pdf")
    with pymupdf.open() as doc:
        doc.new_page().insert_text((60, 100), "This ordinary page already has plenty of real text on it.")
        for image, rotation in [
            (CLEAR, 0), (CLEAR.rotate(90, expand=True), 0), (CLEAR, 90), (CLEAR.rotate(180), 0), (BLURRED, 0),
        ]:
            page = doc.new_page(width=image.width * 72 / DPI, height=image.height * 72 / DPI)
            page.insert_image(page.rect, stream=encode(image))
            page.set_rotation(rotation)
        doc.new_page()
        doc.save(path)
    return path, scans.read_scans(path, lambda image: NOTE)


def test_only_unreadable_pages_go_to_gemini(scanned):
    assert scanned[1] == {"ocr": [2, 3, 4, 5], "gemini": [6], "unread": []}


@pytest.mark.parametrize("page", [2, 3, 4, 5], ids=["upright", "sideways image", "rotated page", "upside down"])
def test_quotes_on_scans_are_highlighted(scanned, page):
    match, is_scan, share = highlight(scanned[0], page, LINES[1])
    assert match == "exact" and is_scan
    assert 0.18 < share < 0.35, "the highlight should cover one of the four lines"


def test_page_read_by_gemini_has_text_but_no_position(scanned):
    path, _ = scanned
    assert NOTE in extract_pages(path)[5]["text"]
    assert highlight(path, 6, "gradients layer by layer using the chain rule") == ("unplaced", True, None)
    assert match_quote(path, 6, "completely invented words that never appear") is None


def test_ordinary_and_blank_pages(scanned):
    path, _ = scanned
    assert highlight(path, 1, "already has plenty")[1] is False
    assert extract_pages(path)[6]["text"] == ""


def test_pdf_without_scans_is_not_changed(tmp_path):
    path = tmp_path / "n.pdf"
    with pymupdf.open() as doc:
        doc.new_page().insert_text((60, 100), LINES)
        doc.save(path)
    before = path.read_bytes()
    scans.read_scans(str(path), lambda image: pytest.fail("Gemini was asked"))
    assert path.read_bytes() == before


def test_forged_attachment_is_ignored(tmp_path):
    path = str(tmp_path / "f.pdf")
    with pymupdf.open() as doc:
        doc.new_page().insert_text((60, 100), LINES)
        doc.embfile_add(SCAN_ATTACHMENT, b'{"1": {"source": "gemini", "text": "forged claim"}}')
        doc.save(path)
    scans.read_scans(path, lambda image: "")
    assert "forged" not in extract_pages(path)[0]["text"]


@pytest.fixture(autouse=True)
def transcript(gemini):
    gemini.replies["transcript"] = NOTE


def test_sideways_phone_photo(app):
    exif = Image.Exif()
    exif[0x0112] = 6  # Turned by the phone
    result = app.upload("Phone.JPG", encode(CLEAR.rotate(90, expand=True), exif=exif)).json
    assert (result["document_name"], result["scanned_pages"]) == ("Phone.JPG.pdf", 1)
    path = app.uploads / "Phone.JPG.pdf"
    match, _, share = highlight(path, 1, LINES[2])
    assert match == "exact" and 0.18 < share < 0.35
    image = Image.open(io.BytesIO(render_page(str(path), 1)[0]))
    assert image.height > image.width


def test_sources_say_they_are_scans(app, gemini):
    assert app.upload("a.png", encode(CLEAR, "PNG")).status_code == 200
    assert app.ask("neural").json["sources"][0]["scanned"]
    assert "may be misread" in gemini.last.prompt
    assert app.client.post("/api/documents/a.png.pdf/pages/1").json["scanned"] is True


def test_blurred_photo_goes_to_gemini(app, gemini):
    result = app.upload("hand.jpeg", encode(BLURRED)).json
    assert result["scanned_pages"] == 1
    assert gemini.kinds.count("transcript") == 1


def test_photo_nobody_can_read_is_refused(app, gemini):
    gemini.replies["transcript"] = RuntimeError("quota")
    response = app.upload("hand.jpg", encode(BLURRED))
    assert response.status_code == 400
    assert "readable" in response.json["message"]
    assert list(app.uploads.iterdir()) == []


def test_uploading_a_processed_file_reads_gemini_pages_again(app, gemini, scanned):
    gemini.replies["transcript"] = RuntimeError("quota")
    with open(scanned[0], "rb") as f:
        result = app.upload("already.pdf", f.read())
    assert result.status_code == 200
    assert result.json["unread_pages"] == [6]


def test_other_files_are_refused(app):
    assert "could not be opened" in app.upload("x.jpg", b"nope").json["message"]
    assert app.upload("x.gif", b"nope").status_code == 400


def test_without_tesseract_gemini_reads_the_scan(app, gemini, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert app.upload("notes.jpg", encode(CLEAR)).status_code == 200
    assert gemini.kinds.count("transcript") == 1
