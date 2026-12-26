# RAGFlow 🔄📄

**RAG-Powered Document Intelligence** — Upload PDFs, ask questions, get answers with source citations.

**[Try the live demo](https://ragflow-vpom.onrender.com/)** — no sign-up or API key needed. Sample notes
and a question bank are ready, so you can ask "What are the parts of an artificial neuron?" or try Exam mode
straight away. The demo sleeps when nobody is using it, so the first visit can take about a minute.

![An answer in the dark theme, with numbered citations, a diagram from the PDF and a High confidence rating](docs/screenshots/chat-dark.jpg)

RAGFlow is a fully featured Retrieval-Augmented Generation chatbot that lets you have intelligent conversations with your documents. Built with Google's Gemini API for state-of-the-art language understanding and ChromaDB for efficient local vector search.

---

## Features

- **📄 PDF Upload & Processing** — Drag-and-drop PDF upload with intelligent page-aware text chunking
- **🧠 Gemini-Powered RAG** — Uses Gemini 3.1 Flash-Lite for generation and gemini-embedding-001 for semantic search
- **📷 Scans & Photos** — Reads scanned PDFs, JPG and PNG with Tesseract OCR, and falls back to Gemini for handwriting
- **🧮 Equations & Diagrams** — Gemini sees images of the relevant pages, not just their extracted text
- **🖼️ Diagrams in Answers** — Shows the matching diagrams and tables from your PDFs under each answer, rejoined if a page break split them
- **📍 Verified Citations** — Click a citation to open the PDF page with the quoted sentence highlighted; quotes that aren't in the PDF are flagged
- **👀 Document Preview** — Click a document to flip through its pages
- **🎯 Confidence Rating** — A second check rates each answer High, Medium or Low and lists statements the documents don't back up
- **📝 Exam Mode** — Answers every question in a question bank from your notes, with citations, a list of gaps and PDF export
- **💾 Local Vector Store** — ChromaDB runs locally, no external database accounts needed
- **📚 Multi-Document Support** — Upload and query across multiple documents
- **💬 Conversation Memory** — Multi-turn conversations with context awareness
- **🎨 Modern Chat UI** — Glassmorphism design with a purple dark theme and a sunset orange light theme
- **🔒 Private Visitors** — On a public site, each visitor has their own documents, plus sample notes and a question bank to try
- **🚀 Deploy-Ready** — Docker + Gunicorn configuration included

## Screenshots

**Clicking a citation** opens the page of the PDF with the quoted sentence highlighted.

![The PDF page viewer with the quoted sentence highlighted in yellow](docs/screenshots/citation-light.jpg)

**Exam mode** answers a question bank from your notes and lists what the notes don't cover.

![Exam mode with three questions answered, and question 3 listed as not in the notes](docs/screenshots/exam-light.jpg)

## Accuracy

RAGFlow handled **47 of 50 test questions correctly (94%)** in December 2026, using `gemini-3.1-flash-lite`.

| Measure | Result |
|---|---|
| Correct, when the documents held the answer | 38 of 39 |
| Handled properly, when they did not | 9 of 11 |
| Cited the right page | 38 of 38 answers |
| Quotes located on the cited page | 69 of 84 |
| "High confidence" answers that were correct | 39 of 40 |

**How it was measured:** the questions, correct answers and page numbers were fixed before the run. They cover
facts, equations, worked examples and reasons from a 26-page set of course notes and the sample notes, with three
question banks loaded alongside. Eleven questions had no answer in the documents, including near misses and a
false premise. Each question was asked once. Claude, the AI assistant used to build the project, wrote the questions
and graded the answers against the key.

**What failed:** one question timed out, one answer added details the documents don't give (rated Low confidence),
and one repeated an exam question instead of saying it had no answer (rated High confidence).

**Limits:** this is a small, single run on one subject, without independent grading. The 95%
confidence interval is about 84% to 98%, and results on other documents may differ.

---

## Quick Start

### 1. Clone & Install

```bash
git clone https://github.com/Rup35h-05/Ragflow.git
cd Ragflow

python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

pip install -r requirements.txt
```

To read scans and photos, also install Tesseract (`brew install tesseract` or
`apt install tesseract-ocr`). Without it, Gemini reads every scanned page, which uses more quota.

### 2. Get a Gemini API Key

Get your free API key from [Google AI Studio](https://aistudio.google.com/apikey).

To use one key for everyone, run `cp .env.example .env` and replace the placeholder in
`.env` with the key. The page then hides its key box. Git ignores `.env`, so the key stays out of your repository.

### 3. Run

```bash
python server.py
```

Open **http://localhost:5002** in your browser.

### 4. Use

1. Enter your Gemini API key in the sidebar (not needed if the server has one, see below)
2. Upload a PDF document
3. Start asking questions!

---

## Architecture

```
ragflow/
├── server.py              # Flask API server
├── ragflow/               # Core RAG engine
│   ├── pdf_reader.py      # PDF text extraction with page tracking
│   ├── citations.py       # Quote checking and page rendering
│   ├── confidence.py      # Confidence rating rules
│   ├── figures.py         # Finds and crops diagrams for answers
│   ├── scans.py           # OCR for scanned pages and photos
│   ├── chunker.py         # Sentence-aware text chunking with overlap
│   ├── gemini.py          # Gemini client with time limits
│   ├── embeddings.py      # Gemini embedding wrapper with retry logic
│   ├── workspaces.py      # Separate documents for each visitor
│   ├── small_talk.py      # Instant replies to greetings and thanks
│   ├── store.py           # ChromaDB vector store manager
│   └── brain.py           # RAG orchestrator (retrieval + generation)
├── static/                # Frontend SPA
│   ├── index.html         # Chat interface
│   ├── styles.css         # Dark and light glassmorphism themes
│   ├── exam.js            # Exam mode
│   └── app.js             # Client-side logic
├── sample/                # Documents every visitor starts with
├── .env.example           # Template for the server's API key
├── Dockerfile             # Production deployment
├── requirements.txt       # Python dependencies
├── requirements-dev.txt   # The same, plus what the tests need
└── tests/                 # Server tests (pytest) and page tests (Node)
```

### How RAG Works in RAGFlow

```
User Question
      │
      ▼
┌─────────────┐     ┌──────────────┐     ┌─────────────┐
│   Embed      │────▶│  ChromaDB    │────▶│  Top-K      │
│   Query      │     │  Search      │     │  Chunks     │
└─────────────┘     └──────────────┘     └──────┬──────┘
                                                 │
                                                 ▼
                                        ┌─────────────┐
                                        │   Gemini     │
                                        │   + Context  │
                                        │   + History  │
                                        └──────┬──────┘
                                                │
                                                ▼
                                        ┌─────────────┐
                                        │   Answer +   │
                                        │   Sources    │
                                        └─────────────┘
```

---

## Tech Stack

| Component | Technology |
|-----------|-----------|
| LLM | Google Gemini 3.1 Flash-Lite |
| Embeddings | Gemini gemini-embedding-001 |
| Vector Store | ChromaDB (local) |
| PDF Parsing | PyMuPDF |
| Backend | Flask |
| Frontend | Vanilla HTML/CSS/JS |
| Production | Gunicorn + Docker |

---

## Docker Deployment

```bash
docker build -t ragflow .
docker run -p 5001:5001 --env-file .env ragflow
```

Open **http://localhost:5001**. On a hosting service, add `GEMINI_API_KEY` to its environment
variables or secrets instead. The server also follows the host's `PORT` variable.

Before sharing a public link, know that:

- Everyone who opens it uses your key's quota. Use a key from a Google project without billing, so
  the worst case is reaching the free limit.
- Each visitor sees only their own uploads, plus the samples. They are recognised by a
  cookie, and their documents are deleted after about 7 days without a visit. You, as the owner of
  the server, can still open its files.
- The samples need `GEMINI_API_KEY` on the server. Every PDF in `sample/` is one, so replace them
  to use your own.
- Documents are kept in `uploads/` and `chroma_data/`. Without a persistent disk, they are lost
  whenever the host restarts the app.

---

## Tests

[![Tests](https://github.com/Rup35h-05/Ragflow/actions/workflows/tests.yml/badge.svg)](https://github.com/Rup35h-05/Ragflow/actions/workflows/tests.yml)

GitHub runs these on every push. They use a fake Gemini, so they need no API key, and a
temporary copy of the app, so they never touch your documents.

```bash
pip install -r requirements-dev.txt
python -m pytest
node --test tests/js/*.test.js
```

The scan tests need Tesseract and are skipped without it. The tests check the app around
Gemini; [Accuracy](#accuracy) covers how good Gemini's answers are.

---

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/` | GET | Serve the web UI |
| `/api/upload` | POST | Upload and process a PDF or photo |
| `/api/chat` | POST | Send a question, get an answer with sources |
| `/api/confidence` | POST | Rate how well an answer is backed by its pages |
| `/api/exam/questions` | POST | List the questions in a question bank |
| `/api/exam/answer` | POST | Answer one exam question from chosen documents |
| `/api/documents` | GET | List all indexed documents |
| `/api/documents/<name>/pages/<page>` | POST | Render a page, optionally locating a quote on it |
| `/api/documents/<name>/pages/<page>/figure?box=left,top,width,height` | GET | Crop a diagram out of a page |
| `/api/documents/<name>` | DELETE | Remove a document |

---

## License

MIT License — feel free to use, modify, and distribute.
