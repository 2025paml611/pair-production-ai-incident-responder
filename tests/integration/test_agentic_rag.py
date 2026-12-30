from typing import Any

from pair.rag.retriever import AgenticRAGRetriever


class _InMemoryStore:
    def __init__(self, items: list[dict[str, Any]]) -> None:
        self.items = items

    def query_by_service(self, service: str, query: str, top_k: int = 10) -> list[dict[str, Any]]:
        return [item for item in self.items if item.get("service") == service][:top_k]


def test_three_tier_fallback_ordering_and_service_isolation() -> None:
    store = _InMemoryStore(
        [
            {
                "chunk_id": "c-other-svc",
                "doc_id": "rb-other",
                "source_type": "runbook",
                "service": "checkout-service",
                "version": "2.0.0",
                "file_path": "checkout.md",
                "content": "HTTP 500 timeout",
            },
            {
                "chunk_id": "c-unver",
                "doc_id": "own-orders",
                "source_type": "service_ownership",
                "service": "orders-service",
                "version": "unversioned",
                "file_path": "ownership.json",
                "content": "HTTP 500 owner is team-orders",
            },
            {
                "chunk_id": "c-old-1-2",
                "doc_id": "rb-1-2",
                "source_type": "runbook",
                "service": "orders-service",
                "version": "1.2.0",
                "file_path": "rb_1_2.md",
                "content": "HTTP 500 old runbook",
            },
            {
                "chunk_id": "c-old-1-10",
                "doc_id": "rb-1-10",
                "source_type": "runbook",
                "service": "orders-service",
                "version": "1.10.0",
                "file_path": "rb_1_10.md",
                "content": "HTTP 500 newer historical runbook",
            },
        ]
    )

    retriever = AgenticRAGRetriever(store=store)
    result = retriever.retrieve(service="orders-service", target_version="2.0.0", query="HTTP 500")

    assert result.status == "EXACT_VERSION_DOCS_MISSING"
    assert result.exact_version_missing is True
    assert result.rewrite_attempts == 2
    assert [c.chunk_id for c in result.chunks] == ["c-old-1-10", "c-old-1-2", "c-unver"]
    assert result.chunks[0].label == "HISTORICAL - version 1.10.0"
    assert result.chunks[0].is_historical is True
    assert result.chunks[2].label == "UNVERSIONED / INVALID_VERSION"
    assert result.chunks[2].is_historical is False
    assert all(c.service == "orders-service" for c in result.chunks)


def test_no_relevant_knowledge_when_empty() -> None:
    retriever = AgenticRAGRetriever(store=_InMemoryStore([]))
    result = retriever.retrieve(service="orders-service", target_version="1.0.0", query="deadlock")
    assert result.status == "NO_RELEVANT_KNOWLEDGE"
    assert result.chunks == []
