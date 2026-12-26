"""Flask server for the RAGFlow document chatbot."""

from __future__ import annotations

import base64
import glob
import os
import logging
import re
import secrets
import tempfile

from dotenv import load_dotenv
from flask import Flask, Response, g, request, jsonify, send_from_directory
from flask_cors import CORS
from werkzeug.exceptions import RequestEntityTooLarge

from ragflow.pdf_reader import extract_pages
from ragflow.chunker import chunk_document
from ragflow.scans import IMAGE_EXTENSIONS, image_to_pdf, read_scans
from ragflow.store import VectorStore
from ragflow.citations import match_quote, render_page
from ragflow.confidence import rate_answer, split_statements
from ragflow.figures import crop_page, locate_figure
from ragflow.gemini import explain_error
from ragflow.small_talk import reply_to_small_talk
from ragflow.workspaces import KEEP_DAYS, Workspace, Workspaces

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
)
logger = logging.getLogger(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
STATIC_DIR = os.path.join(BASE_DIR, "static")
VISITORS_DIR = os.path.join(UPLOAD_DIR, "visitors")
SAMPLE_PDFS = sorted(glob.glob(os.path.join(glob.escape(BASE_DIR), "sample", "*.pdf")))
VISITOR_COOKIE = "ragflow_visitor"

# Most pages the confidence check reads, to bound its cost.
MAX_CHECK_PAGES = 100
# Keep in step with MAX_UPLOAD_MB in static/app.js.
MAX_UPLOAD_MB = 50

os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(STATIC_DIR, exist_ok=True)

# ---------------------------------------------------------------------------
# App & shared instances
# ---------------------------------------------------------------------------

app = Flask(__name__, static_folder=STATIC_DIR)
CORS(app)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024

# Whether each browser gets its own documents. On unless the app is started with
# "python server.py", which only this computer can reach, so a deployment can
# never share documents between visitors by accident.
app.config["PRIVATE_VISITORS"] = True

shared_workspace = Workspace(VectorStore(), UPLOAD_DIR)
visitor_workspaces = Workspaces(shared_workspace.store, VISITORS_DIR, SAMPLE_PDFS)


@app.before_request
def identify_visitor():
    """Recognise the browser by its cookie, or prepare a new ID."""
    visitor_id = request.cookies.get(VISITOR_COOKIE, "")
    known = re.fullmatch(r"[A-Za-z0-9_-]{43}", visitor_id)
    g.visitor_id = visitor_id if known else secrets.token_urlsafe(32)


@app.after_request
def remember_visitor(response: Response) -> Response:
    """Set or renew the cookie, and keep caches from mixing up visitors."""
    if app.config["PRIVATE_VISITORS"] and request.endpoint != "static":
        https = request.is_secure or request.headers.get("X-Forwarded-Proto") == "https"
        response.set_cookie(
            VISITOR_COOKIE, g.visitor_id, max_age=KEEP_DAYS * 86400,
            httponly=True, samesite="Lax", secure=https,
        )
        response.headers["Cache-Control"] = "private, no-cache"
    return response


def _workspace() -> Workspace:
    """The documents this request may use."""
    if not app.config["PRIVATE_VISITORS"]:
        return shared_workspace
    return visitor_workspaces.open(g.visitor_id, _server_key())


def _server_key() -> str:
    """The key visitors share, or "" when each visitor must enter their own."""
    return os.getenv("GEMINI_API_KEY", "").strip()


def _json_body() -> dict:
    """The request's JSON object, or an empty one if it sent anything else."""
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _get_api_key(from_json: dict | None = None) -> str:
    """Resolve the API key from the request payload or environment.

    Priority: request payload → environment variable.

    Raises:
        ValueError: If no API key can be resolved.
    """
    key = None
    if from_json and isinstance(from_json, dict):
        key = from_json.get("api_key")
    if not key:
        key = _server_key()
    if not key:
        raise ValueError("Missing API key. Provide 'api_key' in the request or set GEMINI_API_KEY env var.")
    return key


def _safe_filename(raw: str) -> str:
    """Reduce a client-supplied filename to a plain name inside UPLOAD_DIR.

    Unlike werkzeug's ``secure_filename`` this keeps spaces and non-English
    characters, so distinct documents don't collapse to the same name.

    Raises:
        ValueError: If no usable filename remains.
    """
    name = raw.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if ch.isprintable()).strip()
    if not name.lower().removesuffix(".pdf").strip(". "):
        raise ValueError("Invalid filename.")
    if len(name.encode("utf-8")) > 255:
        raise ValueError("Filename is too long.")
    return name


def _known_documents(space: Workspace, names) -> list[str]:
    """Check document names sent by the page.

    Raises:
        ValueError: If there are none, or one is not an uploaded document.
    """
    if not isinstance(names, list) or not names:
        raise ValueError("Choose at least one document.")
    known = {d["name"] for d in space.store.list_documents()}
    for name in names:
        if not isinstance(name, str) or name not in known:
            raise ValueError(f"'{name}' is no longer uploaded.")
    return names


def _match_citation(space: Workspace, citation: dict) -> str | None:
    """Check a citation's quote against the stored PDF, not the model's word."""
    try:
        path = os.path.join(space.upload_dir, _safe_filename(citation["doc_name"]))
        return match_quote(path, citation["page"], citation["quote"])
    except Exception:
        # An unreadable PDF means "not found"; the answer itself is still useful.
        logger.exception("Could not check a quote in '%s'", citation["doc_name"])
        return None


def _locate_figures(space: Workspace, figures: list[dict]) -> list[dict]:
    """Find the exact place of each diagram Gemini pointed to, without repeats."""
    located, seen = [], set()
    for figure in figures:
        try:
            path = os.path.join(space.upload_dir, _safe_filename(figure["doc_name"]))
            parts = locate_figure(path, figure["page"], figure["box"])
        except Exception:
            # The answer is still useful without its diagram.
            logger.exception("Could not find a diagram in '%s'", figure["doc_name"])
            continue
        key = (figure["doc_name"], str(parts))
        if parts and key not in seen:
            seen.add(key)
            located.append({"doc_name": figure["doc_name"], "caption": figure["caption"], "parts": parts})
    return located


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    """Serve the frontend SPA."""
    return send_from_directory(STATIC_DIR, "index.html")


@app.route("/api/config", methods=["GET"])
def config():
    """Tell the page how the app is set up. Never sends the key itself."""
    return jsonify({
        "has_server_key": bool(_server_key()),
        "private_visitors": app.config["PRIVATE_VISITORS"],
    })


@app.errorhandler(RequestEntityTooLarge)
def too_large(_exc):
    """Answer in JSON, since that is what the page reads."""
    message = f"This file is too large. The limit is {MAX_UPLOAD_MB} MB."
    return jsonify({"success": False, "message": message}), 413


@app.route("/api/upload", methods=["POST"])
def upload_document():
    """Upload and index a PDF or photo.

    Expects multipart/form-data with:
        - file: a PDF, JPG or PNG file
        - api_key: (optional) form field
    """
    try:
        # --- file ---
        if "file" not in request.files:
            return jsonify({"success": False, "message": "No file provided."}), 400
        file = request.files["file"]
        if not file.filename:
            return jsonify({"success": False, "message": "Empty filename."}), 400
        try:
            doc_name = _safe_filename(file.filename)
            is_image = doc_name.lower().endswith(IMAGE_EXTENSIONS)
            if is_image:  # Photos are stored as PDFs, so everything else works the same.
                doc_name = _safe_filename(doc_name + ".pdf")
        except ValueError as exc:
            return jsonify({"success": False, "message": str(exc)}), 400
        if not doc_name.lower().endswith(".pdf"):
            return jsonify({"success": False, "message": "Only PDF, JPG and PNG files are supported."}), 400

        # --- api key ---
        api_key_data: dict = {}
        if request.form.get("api_key"):
            api_key_data["api_key"] = request.form["api_key"]
        try:
            api_key = _get_api_key(api_key_data)
        except ValueError as exc:
            return jsonify({"success": False, "message": str(exc)}), 400

        # --- process ---
        # Work on a temporary copy so a failed upload never replaces a good one.
        space = _workspace()
        save_path = os.path.join(space.upload_dir, doc_name)
        with tempfile.TemporaryDirectory(dir=space.upload_dir) as tmp_dir:
            tmp_path = os.path.join(tmp_dir, "upload.pdf")
            if is_image:
                image_path = os.path.join(tmp_dir, "photo")
                file.save(image_path)
                try:
                    image_to_pdf(image_path, tmp_path)
                except RuntimeError:  # PyMuPDF errors are RuntimeErrors
                    return jsonify({"success": False, "message": "This photo could not be opened."}), 400
            else:
                file.save(tmp_path)
            scans = read_scans(tmp_path, lambda image: space.brain.transcribe_page(image, api_key))
            chunks = chunk_document(extract_pages(tmp_path), doc_name)
            if not chunks:
                return jsonify({
                    "success": False,
                    "message": "No readable text found in this file.",
                }), 400
            space.store.add_document(doc_name, chunks, api_key)
            os.replace(tmp_path, save_path)
        logger.info("Saved upload to %s", save_path)

        return jsonify({
            "success": True,
            "document_name": doc_name,
            "chunks_count": len(chunks),
            "scanned_pages": len(scans["ocr"]) + len(scans["gemini"]),
            "unread_pages": scans["unread"],
            "message": f"Document '{doc_name}' uploaded and indexed ({len(chunks)} chunks).",
        })

    except RequestEntityTooLarge:
        raise
    except Exception as exc:
        logger.exception("Upload failed")
        return jsonify({"success": False, "message": f"Upload failed: {explain_error(exc)}"}), 500


@app.route("/api/chat", methods=["POST"])
def chat():
    """Answer a question using RAG over uploaded documents."""
    try:
        data = _json_body()
        query = data.get("query")
        query = query.strip() if isinstance(query, str) else ""
        if not query:
            return jsonify({"answer": "", "sources": [], "message": "Empty query."}), 400

        space = _workspace()
        small_talk = reply_to_small_talk(query, [d["name"] for d in space.store.list_documents()])
        if small_talk:
            # Not an answer from the documents, so the page shows no confidence rating.
            return jsonify({
                "answered": False, "answer": small_talk, "citations": [], "figures": [], "sources": [],
            })

        try:
            api_key = _get_api_key(data)
        except ValueError as exc:
            return jsonify({"answer": "", "sources": [], "message": str(exc)}), 400

        conversation_history = data.get("conversation_history")
        result = space.brain.ask(query, api_key, conversation_history=conversation_history)

        for citation in result["citations"]:
            citation["match"] = _match_citation(space, citation)

        return jsonify({
            "answered": result["answered"],
            "answer": result["answer"],
            "citations": result["citations"],
            "figures": _locate_figures(space, result["figures"]),
            "sources": result["sources"],
        })

    except Exception as exc:
        logger.exception("Chat failed")
        return jsonify({"answer": "", "sources": [], "message": f"Chat error: {explain_error(exc)}"}), 500


@app.route("/api/exam/questions", methods=["POST"])
def exam_questions():
    """List the questions in an uploaded question bank."""
    data = _json_body()
    space = _workspace()
    try:
        name = _known_documents(space, [data.get("document")])[0]
        api_key = _get_api_key(data)
    except ValueError as exc:
        return jsonify({"message": str(exc)}), 400
    try:
        return jsonify(space.brain.find_questions(name, api_key))
    except Exception as exc:
        logger.exception("Could not read questions from '%s'", name)
        return jsonify({"message": f"Could not read the questions: {explain_error(exc)}"}), 500


@app.route("/api/exam/answer", methods=["POST"])
def exam_answer():
    """Answer one exam question from the chosen notes only."""
    data = _json_body()
    question, marks = data.get("question"), data.get("marks", 0)
    if not isinstance(question, str) or not question.strip() or not isinstance(marks, int):
        return jsonify({"message": "Expected a question, marks and documents."}), 400
    space = _workspace()
    try:
        names = _known_documents(space, data.get("documents"))
        api_key = _get_api_key(data)
    except ValueError as exc:
        return jsonify({"message": str(exc)}), 400
    try:
        result = space.brain.answer_exam(question.strip(), marks, names, api_key)
        for citation in result["citations"]:
            citation["match"] = _match_citation(space, citation)
        result["figures"] = _locate_figures(space, result["figures"])
        return jsonify(result)
    except Exception as exc:
        logger.exception("Exam answer failed")
        return jsonify({"message": f"Could not answer this question: {explain_error(exc)}"}), 500


@app.route("/api/confidence", methods=["POST"])
def confidence():
    """Rate an answer from /api/chat. Separate so the answer can show first."""
    data = _json_body()
    try:
        query = str(data["query"])
        statements = split_statements(str(data["answer"]))
        wanted = list(dict.fromkeys((_safe_filename(str(p["doc_name"])), int(p["page"])) for p in data["pages"]))
    except (KeyError, TypeError, ValueError):
        return jsonify({"message": "Expected query, answer and pages."}), 400
    try:
        api_key = _get_api_key(data)
    except ValueError as exc:
        return jsonify({"message": str(exc)}), 400
    if not statements or not wanted:
        return jsonify({"confidence": None})

    try:
        brain = _workspace().brain
        sources, images = brain.load_pages(wanted[:MAX_CHECK_PAGES])
        if not sources:
            raise RuntimeError("the PDF pages are no longer available.")
        verdicts = brain.check_statements(
            query, [s["text"] for s in statements], sources, images, api_key
        )
        return jsonify({"confidence": rate_answer(statements, verdicts)})
    except Exception as exc:
        logger.exception("Confidence check failed")
        return jsonify({"message": f"Confidence check failed: {explain_error(exc)}"}), 500


@app.route("/api/documents", methods=["GET"])
def list_documents():
    """List all indexed documents with chunk counts."""
    try:
        docs = _workspace().store.list_documents()
        return jsonify({"documents": docs})
    except Exception as exc:
        logger.exception("Failed to list documents")
        return jsonify({"documents": [], "message": f"Error: {exc}"}), 500


@app.route("/api/documents/<name>/pages/<int:page_num>", methods=["POST"])
def view_page(name: str, page_num: int):
    """Render a PDF page and, if a quote is given, locate it on the page.

    POST keeps quoted document text out of URLs and access logs.
    """
    try:
        path = os.path.join(_workspace().upload_dir, _safe_filename(name))
    except ValueError as exc:
        return jsonify({"message": str(exc)}), 400
    if not os.path.isfile(path):
        return jsonify({"message": "This PDF is no longer available."}), 404

    quote = _json_body().get("quote", "")
    if not isinstance(quote, str):
        return jsonify({"message": "Quote must be text."}), 400
    try:
        png, highlights, match, page_count, scanned = render_page(path, page_num, quote)
    except IndexError as exc:
        return jsonify({"message": str(exc)}), 404
    except Exception as exc:
        logger.exception("Failed to render page %d of '%s'", page_num, name)
        return jsonify({"message": f"Could not open the page: {exc}"}), 500
    return jsonify({
        "image": "data:image/png;base64," + base64.b64encode(png).decode("ascii"),
        "highlights": highlights,
        "match": match,
        "page_count": page_count,
        "scanned": scanned,
    })


@app.route("/api/documents/<name>/pages/<int:page_num>/figure", methods=["GET"])
def view_figure(name: str, page_num: int):
    """Return part of a page as a PNG. Expects ?box=left,top,width,height as fractions."""
    try:
        path = os.path.join(_workspace().upload_dir, _safe_filename(name))
        box = [float(v) for v in request.args.get("box", "").split(",")]
        if len(box) != 4:
            raise ValueError("Expected a box of four numbers.")
        if not os.path.isfile(path):
            return jsonify({"message": "This PDF is no longer available."}), 404
        return Response(crop_page(path, page_num, box), mimetype="image/png")
    except IndexError as exc:
        return jsonify({"message": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"message": str(exc)}), 400
    except Exception as exc:
        logger.exception("Failed to crop page %d of '%s'", page_num, name)
        return jsonify({"message": f"Could not open the page: {exc}"}), 500


@app.route("/api/documents/<name>", methods=["DELETE"])
def delete_document(name: str):
    """Delete a document: its indexed chunks and the stored PDF."""
    try:
        space = _workspace()
        path = os.path.join(space.upload_dir, _safe_filename(name))
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400
    try:
        space.store.delete_document(name)
        if os.path.isfile(path):
            os.remove(path)
        return jsonify({"success": True, "message": f"Document '{name}' deleted."})
    except Exception as exc:
        logger.exception("Failed to delete document '%s'", name)
        return jsonify({"success": False, "message": f"Delete failed: {exc}"}), 500


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    # Local only: the debugger can run arbitrary code, so it must never be reachable
    # from the network. Set FLASK_DEBUG=1 to enable it; use gunicorn to serve others.
    app.config["PRIVATE_VISITORS"] = False
    app.run(host="127.0.0.1", port=5002)
