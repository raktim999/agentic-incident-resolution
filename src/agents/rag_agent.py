"""RAG agent — retrieves relevant runbook context for an incident."""
from __future__ import annotations

import logging
import time
from typing import List

from langchain_core.documents import Document

from src.models.incident import Incident, IncidentStatus
from src.rag.runbook_store import RunbookStore

logger = logging.getLogger(__name__)


class RAGAgent:
    """
    Retrieves the most relevant runbook sections for a classified incident
    using semantic similarity search against the FAISS index.
    """

    def __init__(self, runbook_store: RunbookStore, top_k: int = 4) -> None:
        self.store = runbook_store
        self.top_k = top_k

    def retrieve(self, incident: Incident) -> Incident:
        """Populate *incident.runbook_content* with retrieved context."""
        incident.status = IncidentStatus.RETRIEVING_CONTEXT
        incident.add_audit_event("RAG_RETRIEVAL_STARTED", agent="RAGAgent")
        start = time.perf_counter()

        query = self._build_query(incident)

        try:
            docs_with_scores: List[tuple[Document, float]] = self.store.retrieve_with_scores(
                query, k=self.top_k
            )

            if not docs_with_scores:
                logger.warning("No runbook context found for incident %s", incident.incident_id)
                incident.runbook_content = "No matching runbook found. Escalating to human operator."
                incident.requires_human_approval = True
            else:
                context_blocks = []
                sources_seen: set[str] = set()

                for doc, score in docs_with_scores:
                    source = doc.metadata.get("source", "unknown")
                    header = doc.metadata.get("title") or doc.metadata.get("section", "")
                    if source not in sources_seen:
                        sources_seen.add(source)
                        incident.runbook_name = source

                    block = f"### {header}\n{doc.page_content}" if header else doc.page_content
                    context_blocks.append(f"[Source: {source} | Score: {score:.3f}]\n{block}")

                incident.runbook_content = "\n\n---\n\n".join(context_blocks)

            duration = time.perf_counter() - start
            incident.time_to_retrieve_seconds = duration

            incident.add_audit_event(
                "RAG_RETRIEVAL_COMPLETED",
                agent="RAGAgent",
                details={
                    "query": query,
                    "chunks_retrieved": len(docs_with_scores),
                    "runbook_name": incident.runbook_name,
                    "duration_seconds": duration,
                },
            )
            logger.info(
                "Retrieved %d chunks for incident %s in %.2fs",
                len(docs_with_scores), incident.incident_id, duration,
            )

        except Exception as exc:
            logger.error("RAG retrieval failed for %s: %s", incident.incident_id, exc)
            incident.runbook_content = "Retrieval error. Escalating to human operator."
            incident.requires_human_approval = True
            incident.add_audit_event(
                "RAG_RETRIEVAL_FAILED",
                agent="RAGAgent",
                details={"error": str(exc)},
            )

        return incident

    def _build_query(self, incident: Incident) -> str:
        """Construct a rich semantic query from incident attributes."""
        parts = [
            f"Incident type: {incident.incident_type or 'unknown'}",
            f"Metric: {incident.metric_name}",
            f"Namespace: {incident.namespace}",
            f"Severity: {incident.severity}",
            incident.description,
        ]
        if incident.dimensions:
            parts.append(f"Context: {incident.dimensions}")
        return " | ".join(parts)
