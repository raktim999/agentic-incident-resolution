"""Runbook vector store — loads Markdown runbooks and builds a FAISS index."""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import List

from langchain_community.document_loaders import DirectoryLoader, TextLoader
from langchain_community.vectorstores import FAISS
from langchain_core.documents import Document
from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

from src.utils.bedrock_client import get_embeddings_model

logger = logging.getLogger(__name__)

# Headers that delimit runbook sections
_MD_HEADERS = [
    ("#", "title"),
    ("##", "section"),
    ("###", "subsection"),
]

_CHUNK_SIZE = 800
_CHUNK_OVERLAP = 100


class RunbookStore:
    """
    Loads Markdown runbooks from disk, chunks them by header structure,
    embeds with Amazon Titan, and exposes a FAISS retriever.

    Usage::

        store = RunbookStore(runbook_dir="./runbooks")
        store.build()                          # first run
        # or
        store.load()                           # subsequent runs (from disk)

        docs = store.retrieve("high CPU on EC2", k=3)
    """

    def __init__(self, runbook_dir: str = "./runbooks", index_path: str = "./faiss_index") -> None:
        self.runbook_dir = Path(runbook_dir)
        self.index_path = Path(index_path)
        self._embeddings = get_embeddings_model()
        self._vectorstore: FAISS | None = None

    # ── Public API ────────────────────────────────────────────────────────────

    def build(self) -> None:
        """Load runbooks from disk, chunk, embed, and persist the index."""
        docs = self._load_and_chunk()
        logger.info("Embedding %d chunks from %s", len(docs), self.runbook_dir)
        self._vectorstore = FAISS.from_documents(docs, self._embeddings)
        self.index_path.mkdir(parents=True, exist_ok=True)
        self._vectorstore.save_local(str(self.index_path))
        logger.info("FAISS index saved to %s", self.index_path)

    def load(self) -> None:
        """Load an existing persisted FAISS index from disk."""
        if not self.index_path.exists():
            raise FileNotFoundError(
                f"No FAISS index found at {self.index_path}. Run build() first."
            )
        self._vectorstore = FAISS.load_local(
            str(self.index_path),
            self._embeddings,
            allow_dangerous_deserialization=True,
        )
        logger.info("Loaded FAISS index from %s", self.index_path)

    def build_or_load(self) -> None:
        """Load existing index if present, otherwise build from runbooks."""
        if self.index_path.exists():
            self.load()
        else:
            self.build()

    def retrieve(self, query: str, k: int = 4) -> List[Document]:
        """Return the *k* most relevant runbook chunks for *query*."""
        if self._vectorstore is None:
            raise RuntimeError("RunbookStore not initialised — call build_or_load() first.")
        return self._vectorstore.similarity_search(query, k=k)

    def retrieve_with_scores(self, query: str, k: int = 4):
        """Return (Document, relevance_score) pairs."""
        if self._vectorstore is None:
            raise RuntimeError("RunbookStore not initialised.")
        return self._vectorstore.similarity_search_with_relevance_scores(query, k=k)

    # ── Private helpers ───────────────────────────────────────────────────────

    def _load_and_chunk(self) -> List[Document]:
        """Load all .md files from runbook_dir and split into chunks."""
        loader = DirectoryLoader(
            str(self.runbook_dir),
            glob="**/*.md",
            loader_cls=TextLoader,
            loader_kwargs={"encoding": "utf-8"},
            show_progress=True,
        )
        raw_docs = loader.load()
        logger.info("Loaded %d runbook files", len(raw_docs))

        md_splitter = MarkdownHeaderTextSplitter(headers_to_split_on=_MD_HEADERS)
        char_splitter = RecursiveCharacterTextSplitter(
            chunk_size=_CHUNK_SIZE,
            chunk_overlap=_CHUNK_OVERLAP,
        )

        chunks: List[Document] = []
        for doc in raw_docs:
            sections = md_splitter.split_text(doc.page_content)
            for section in sections:
                # Propagate source filename into metadata
                section.metadata["source"] = doc.metadata.get("source", "unknown")
            sub_chunks = char_splitter.split_documents(sections)
            chunks.extend(sub_chunks)

        logger.info("Produced %d total chunks", len(chunks))
        return chunks
