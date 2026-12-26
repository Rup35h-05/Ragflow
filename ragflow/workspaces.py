"""Keep each visitor's documents apart: a folder and a search index of their own."""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import threading
import time
from dataclasses import dataclass

from ragflow.brain import RAGFlowBrain
from ragflow.chunker import chunk_document
from ragflow.pdf_reader import extract_pages
from ragflow.store import VectorStore

logger = logging.getLogger(__name__)

# A visitor's documents are deleted once unused for this long.
KEEP_DAYS = 7
# Longest a page load waits for the sample to be indexed the first time.
_SAMPLE_WAIT_S = 10


@dataclass
class Workspace:
    """One set of documents, and everything needed to answer from it."""

    store: VectorStore
    upload_dir: str

    def __post_init__(self) -> None:
        self.brain = RAGFlowBrain(self.store, self.upload_dir)


class Workspaces:
    """Opens visitors' workspaces, creating them and clearing out old ones."""

    def __init__(self, store: VectorStore, folder: str, sample_pdf: str) -> None:
        """Set up without creating anything yet.

        Args:
            store: Any store of the database that holds the visitors' indexes.
            folder: Where visitors' folders are kept.
            sample_pdf: The document every visitor starts with.
        """
        self._store = store
        self._folder = folder
        self._sample_pdf = sample_pdf
        self._sample_name = os.path.basename(sample_pdf)
        with open(sample_pdf, "rb") as f:  # A changed sample gets a new index.
            self._sample_index = "sample_" + hashlib.sha256(f.read()).hexdigest()[:16]
        self._lock = threading.Lock()
        self._sample_lock = threading.Lock()
        self._sample_thread: threading.Thread | None = None

    def open(self, visitor_id: str, sample_key: str) -> Workspace:
        """Return a visitor's workspace, creating it on their first request.

        Args:
            visitor_id: The secret ID from the visitor's cookie.
            sample_key: Google AI API key for indexing the sample, or "" to do without.
        """
        # Hashed, so the ID cannot be read back from folder names or logs.
        name = "visitor_" + hashlib.sha256(visitor_id.encode()).hexdigest()[:32]
        folder = os.path.join(self._folder, name)
        with self._lock:
            if not os.path.isdir(folder):
                self._delete_unused()
                os.makedirs(folder)
            os.utime(folder)
            workspace = Workspace(self._store.sibling(name), folder)
        if sample_key:
            self._add_sample(workspace, sample_key)
        return workspace

    def _delete_unused(self) -> None:
        """Delete workspaces nobody has used for KEEP_DAYS."""
        if not os.path.isdir(self._folder):
            return
        cutoff = time.time() - KEEP_DAYS * 86400
        for entry in list(os.scandir(self._folder)):
            if entry.is_dir() and entry.stat().st_mtime < cutoff:
                self._store.drop_sibling(entry.name)
                shutil.rmtree(entry.path, ignore_errors=True)
                logger.info("Deleted unused workspace %s", entry.name)

    def _add_sample(self, workspace: Workspace, api_key: str) -> None:
        """Give a new workspace the sample, once, so that deleting it lasts."""
        done = os.path.join(workspace.upload_dir, ".sample-added")
        if os.path.exists(done):
            return
        sample = self._store.sibling(self._sample_index)
        if sample.is_empty():
            # Indexed once for everyone. If Gemini is slow or down, the visitor
            # starts without the sample and gets it on a later request.
            with self._sample_lock:
                if self._sample_thread is None or not self._sample_thread.is_alive():
                    self._sample_thread = threading.Thread(
                        target=self._index_sample, args=(sample, api_key), daemon=True
                    )
                    self._sample_thread.start()
                thread = self._sample_thread
            thread.join(_SAMPLE_WAIT_S)
            if sample.is_empty():
                return
        with self._lock:
            if os.path.exists(done):
                return
            shutil.copyfile(self._sample_pdf, os.path.join(workspace.upload_dir, self._sample_name))
            workspace.store.copy_from(sample)
            with open(done, "w"):
                pass

    def _index_sample(self, sample: VectorStore, api_key: str) -> None:
        if not sample.is_empty():
            return
        try:
            chunks = chunk_document(extract_pages(self._sample_pdf), self._sample_name)
            sample.add_document(self._sample_name, chunks, api_key)
        except Exception as exc:
            logger.warning("Could not index the sample document: %s", exc)
