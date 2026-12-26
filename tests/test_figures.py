"""Finding diagrams on a page, and cropping them."""

import pymupdf
import pytest

from helpers import make_pdf
from ragflow.figures import crop_page, locate_figure

WIDTH, HEIGHT = 595, 842
TEXT = "Some ordinary text about neurons on this page."
GREY = (.9, .9, .9)
BOX, LINES, PHOTO, ROTATED, PLAIN, SPLIT_START, SPLIT_END = range(1, 8)


@pytest.fixture(scope="module")
def pdf(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("pdf") / "n.pdf")
    with pymupdf.open() as doc:
        for _ in range(7):
            doc.new_page()
        for page in doc:
            page.insert_text((60, 200), TEXT)
        doc[BOX - 1].draw_rect((60, 300, 400, 400), fill=GREY)
        doc[BOX - 1].draw_rect((60, 410, 200, 440), fill=(.8, .9, .9))
        for start, end in [((100, 300), (100, 500)), ((100, 500), (400, 500)), ((100, 500), (400, 300))]:
            doc[LINES - 1].draw_line(start, end)
        photo = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 60, 40), False)
        photo.set_rect(photo.irect, (200, 30, 30))
        doc[PHOTO - 1].insert_image((100, 300, 400, 500), pixmap=photo)
        doc[ROTATED - 1].set_rotation(90)
        doc[ROTATED - 1].draw_rect((60, 300, 400, 400), fill=GREY)
        doc[SPLIT_START - 1].draw_rect((60, 700, 400, 830), fill=GREY)
        doc[SPLIT_END - 1].draw_rect((60, 20, 400, 120), fill=GREY)
        doc[SPLIT_END - 1].draw_rect((60, 400, 400, 500), fill=GREY)
        doc.save(path)
    return path


def gemini_box(left, top, right, bottom, width=WIDTH, height=HEIGHT):
    """A position in points, as Gemini gives it."""
    return [top / height * 1000, left / width * 1000, bottom / height * 1000, right / width * 1000]


def points(part, width=WIDTH, height=HEIGHT):
    """The position of a crop, in points: left, top, right, bottom."""
    left, top, w, h = part["box"]
    return [left * width, top * height, (left + w) * width, (top + h) * height]


@pytest.mark.parametrize("page, rough, exact", [
    (BOX, (90, 320, 380, 425), (60, 300, 400, 400)),
    (LINES, (70, 290, 390, 520), (64, 284, 400, 526)),  # Room for labels outside the lines
    (PHOTO, (150, 330, 350, 480), (100, 300, 400, 500)),
    (PLAIN, (60, 150, 300, 250), (54, 144, 306, 256)),  # Nothing to snap to
], ids=["box", "line drawing", "photo", "plain page"])
def test_rough_position_becomes_exact(pdf, page, rough, exact):
    [part] = locate_figure(pdf, page, gemini_box(*rough))
    assert points(part) == pytest.approx(exact, abs=4)


def test_rotated_page(pdf):
    with pymupdf.open(pdf) as doc:
        shown = pymupdf.Rect(60, 300, 400, 400) * doc[ROTATED - 1].rotation_matrix
    [part] = locate_figure(pdf, ROTATED, gemini_box(*shown, width=HEIGHT, height=WIDTH))
    assert points(part, HEIGHT, WIDTH) == pytest.approx(list(shown), abs=3)
    crop = pymupdf.Pixmap(crop_page(pdf, ROTATED, part["box"]))
    assert 225 <= crop.pixel(crop.width // 2, crop.height // 2)[0] < 235


def test_diagram_split_by_a_page_break_is_joined(pdf):
    first = locate_figure(pdf, SPLIT_START, gemini_box(70, 710, 390, 820))
    second = locate_figure(pdf, SPLIT_END, gemini_box(70, 30, 390, 110))
    assert [part["page"] for part in first] == [SPLIT_START, SPLIT_END]
    assert first == second


def test_whole_diagram_is_not_joined(pdf):
    assert len(locate_figure(pdf, SPLIT_END, gemini_box(70, 410, 390, 490))) == 1


@pytest.mark.parametrize("page, box", [
    (PLAIN, gemini_box(60, 300, 300, 400)),  # Blank paper
    (BOX, [0, 0, 0, 0]), (BOX, [900, 900, 100, 100]), (99, [0, 0, 900, 900]), (0, [0, 0, 900, 900]),
])
def test_senseless_positions_are_ignored(pdf, page, box):
    assert locate_figure(pdf, page, box) == []


def figure(excerpt, box, caption="A box"):
    return {"excerpt": excerpt, "box_2d": [round(v) for v in box], "caption": caption}


@pytest.fixture
def notes(app, gemini, pdf):
    """The app with the first five pages uploaded, few enough for Gemini to see them all."""
    with pymupdf.open(pdf) as doc:
        doc.select(range(5))
        assert app.upload("n.pdf", doc.tobytes()).status_code == 200
    gemini.replies["answer"] = {
        "found": True, "answer": "A box [[1]].", "missing": "",
        "citations": [{"id": 1, "excerpt": 1, "quote": TEXT}],
        "figures": [
            figure(1, gemini_box(90, 320, 380, 425)),
            figure(1, gemini_box(70, 305, 390, 395), "The same again"),
            figure(77, gemini_box(90, 320, 380, 425)),
            {"excerpt": 1, "box_2d": [1, 2], "caption": "x"}, {"excerpt": 1}, "junk",
            figure(3, gemini_box(150, 330, 350, 480)),
        ],
    }
    gemini.forget()
    return app


@pytest.mark.parametrize("path, body", [
    ("/api/chat", {"query": "q"}),
    ("/api/exam/answer", {"question": "q", "marks": 5, "documents": ["n.pdf"]}),
])
def test_answers_show_each_diagram_once(notes, gemini, path, body):
    figures = notes.post(path, **body).json["figures"]
    assert [(f["caption"], f["parts"][0]["page"]) for f in figures] == [("A box", 1), ("A box", 3)]
    assert gemini.kinds.count("answer") == 1
    assert "at most 4:" in gemini.last.prompt and "{figures}" not in gemini.last.prompt


def test_crops_are_served(notes):
    box = notes.ask().json["figures"][0]["parts"][0]["box"]
    crop = notes.client.get("/api/documents/n.pdf/pages/1/figure?box=" + ",".join(map(str, box)))
    assert crop.mimetype == "image/png"
    assert crop.data.startswith(b"\x89PNG")


@pytest.mark.parametrize("box", ["", "1,2", "a,b,c,d", "nan,0,1,1", "0,0,0,0", "-1,0,1,1", "0,0,inf,1", "0,0,9,9"])
def test_bad_crop(notes, box):
    assert notes.client.get(f"/api/documents/n.pdf/pages/1/figure?box={box}").status_code == 400


def test_crop_of_a_missing_page(notes):
    for page in ("n.pdf/pages/99", "zz.pdf/pages/1"):
        assert notes.client.get(f"/api/documents/{page}/figure?box=0,0,1,1").status_code == 404


def test_answers_without_diagrams(notes, gemini):
    reply = gemini.replies["answer"]
    gemini.replies["answer"] = {**reply, "found": False}
    assert notes.ask().json["figures"] == []
    gemini.replies["answer"] = {k: v for k, v in reply.items() if k != "figures"}
    assert notes.ask().json["figures"] == []


def test_no_diagrams_when_gemini_saw_no_pages(notes, gemini):
    notes.upload("big.pdf", make_pdf(*[f"Page {i}" for i in range(10)]))
    figures = notes.ask().json["figures"]
    assert gemini.last.images == 0
    assert figures == []
