"""ChromaDB-backed vector store for RAGFlow documents."""

from __future__ import annotations

import os
import logging
from typing import Any

import chromadb

from ragflow.chunker import Chunk
from ragflow.embeddings import embed_texts

logger = logging.getLogger(__name__)

_CHROMA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "chroma_data")
_COLLECTION_NAME = "ragflow_docs"


class VectorStore:
    """Persistent vector store wrapping ChromaDB.

    All document chunks of one store are in a single collection with metadata
    tracking the source document name, page number, and chunk ID.
    """

    def __init__(self, name: str = _COLLECTION_NAME, client=None) -> None:
        """Get or create the collection, opening the database if no client is given."""
        if client is None:
            os.makedirs(_CHROMA_DIR, exist_ok=True)
            client = chromadb.PersistentClient(path=_CHROMA_DIR)
            logger.info("VectorStore initialised (dir=%s, collection=%s)", _CHROMA_DIR, name)
        self._client = client
        self._collection = client.get_or_create_collection(
            name=name,
            metadata={"hnsw:space": "cosine"},
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def sibling(self, name: str) -> VectorStore:
        """Return a separate store with its own documents, in the same database."""
        return VectorStore(name, self._client)

    def drop_sibling(self, name: str) -> None:
        """Delete a separate store and everything in it."""
        if name in [c.name for c in self._client.list_collections()]:
            self._client.delete_collection(name)

    def is_empty(self) -> bool:
        """Whether nothing is stored."""
        return self._collection.count() == 0

    def copy_from(self, other: VectorStore) -> None:
        """Add everything in another store, without embedding it again."""
        self._collection.upsert(
            **{
                key: value
                for key, value in other._collection.get(
                    include=["embeddings", "documents", "metadatas"]
                ).items()
                if key in ("ids", "embeddings", "documents", "metadatas")
            }
        )

    def add_document(self, doc_name: str, chunks: list[Chunk], api_key: str) -> None:
        """Embed and store document chunks, replacing any previous version.

        Args:
            doc_name: Logical document name (used for filtering & IDs).
            chunks: Pre-chunked text with metadata.
            api_key: Google AI API key forwarded to the embedding function.
        """
        if not chunks:
            logger.warning("add_document called with empty chunk list for '%s'", doc_name)
            return

        texts = [c.text for c in chunks]
        embeddings = embed_texts(texts, api_key)

        ids = [f"{doc_name}_{c.chunk_id}" for c in chunks]
        metadatas = [
            {
                "text": c.text,
                "page_num": c.page_num,
                "doc_name": c.doc_name,
                "chunk_id": c.chunk_id,
            }
            for c in chunks
        ]

        existing_ids = self._collection.get(where={"doc_name": doc_name}, include=[])["ids"]

        self._collection.upsert(
            ids=ids,
            embeddings=embeddings,
            documents=texts,
            metadatas=metadatas,
        )

        # Drop leftovers when the previous version had more chunks.
        stale_ids = list(set(existing_ids) - set(ids))
        if stale_ids:
            self._collection.delete(ids=stale_ids)
        logger.info("Stored %d chunks for document '%s'", len(chunks), doc_name)

    def search(
        self, query: str, api_key: str, top_k: int = 5, doc_names: list[str] | None = None
    ) -> list[dict]:
        """Retrieve the most relevant chunks for a query.

        Args:
            query: User query string.
            api_key: Google AI API key.
            top_k: Maximum number of results to return.
            doc_names: Only search these documents. Searches all when empty.

        Returns:
            A list of dicts with keys: text, page, score, doc_name.
            Results are sorted best-match-first.
        """
        if self._collection.count() == 0:
            return []

        query_embedding = embed_texts([query], api_key)[0]

        results = self._collection.query(
            query_embeddings=[query_embedding],
            n_results=min(top_k, self._collection.count()),
            where={"doc_name": {"$in": doc_names}} if doc_names else None,
            include=["documents", "metadatas", "distances"],
        )

        hits: list[dict] = []
        documents = results.get("documents", [[]])[0]
        metadatas = results.get("metadatas", [[]])[0]
        distances = results.get("distances", [[]])[0]

        for doc_text, meta, distance in zip(documents, metadatas, distances):
            # ChromaDB cosine distance is in [0, 2]; convert to similarity score.
            score = 1.0 - (distance / 2.0)
            hits.append({
                "text": meta.get("text", doc_text),
                "page": meta.get("page_num", 0),
                "score": round(score, 4),
                "doc_name": meta.get("doc_name", ""),
            })

        return hits

    def get_pages(self, doc_names: list[str]) -> list[tuple[str, int]]:
        """Return ``(document, page)`` for every page with text, in reading order."""
        metadatas = self._collection.get(
            where={"doc_name": {"$in": doc_names}}, include=["metadatas"]
        )["metadatas"]
        return sorted({(m["doc_name"], m["page_num"]) for m in metadatas})

    def delete_document(self, doc_name: str) -> None:
        """Remove all chunks belonging to a document.

        Args:
            doc_name: The document name whose chunks should be deleted.
        """
        # Fetch IDs that match the document name via metadata filter.
        results = self._collection.get(
            where={"doc_name": doc_name},
            include=[],
        )
        ids_to_delete = results.get("ids", [])
        if ids_to_delete:
            self._collection.delete(ids=ids_to_delete)
            logger.info("Deleted %d chunks for document '%s'", len(ids_to_delete), doc_name)
        else:
            logger.warning("No chunks found for document '%s'", doc_name)

    def list_documents(self) -> list[dict]:
        """Return unique document names with their chunk counts.

        Returns:
            A list of dicts: [{name: str, chunks_count: int}, ...].
        """
        all_meta = self._collection.get(include=["metadatas"])
        metadatas = all_meta.get("metadatas", [])

        doc_counts: dict[str, int] = {}
        for meta in metadatas:
            name = meta.get("doc_name", "unknown")
            doc_counts[name] = doc_counts.get(name, 0) + 1

        return [
            {"name": name, "chunks_count": count}
            for name, count in sorted(doc_counts.items())
        ]
