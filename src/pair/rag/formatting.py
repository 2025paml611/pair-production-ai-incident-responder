from __future__ import annotations

from dataclasses import dataclass

from pair.guardrails.injection import wrap_retrieved_document


@dataclass(frozen=True)
class RetrievedChunk:
    """A graded knowledge-base chunk with tier, label, and citation metadata."""

    chunk_id: str
    doc_id: str
    source_type: str
    service: str
    source_version: str
    file_path: str
    section: str
    content: str
    tier: int
    label: str
    is_historical: bool


def format_chunks_for_prompt(chunks: list[RetrievedChunk]) -> str:
    """Wrap retrieved chunks in untrusted-document XML delimiters after injection scanning."""
    if not chunks:
        return '<retrieved_documents status="NO_RELEVANT_KNOWLEDGE" />'

    blocks: list[str] = []
    for chunk in chunks:
        body = f"[{chunk.label}] (chunk_id={chunk.chunk_id})\n{chunk.content}"
        blocks.append(
            wrap_retrieved_document(
                source=chunk.file_path,
                version=chunk.source_version,
                historical=chunk.is_historical,
                content=body,
            )
        )
    return "\n\n".join(blocks)
