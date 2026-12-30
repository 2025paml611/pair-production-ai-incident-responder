from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from pair.rag.formatting import RetrievedChunk
from pair.rag.versioning import is_exact_semver, is_older_valid_semver, parse_semver


class VectorStoreProtocol(Protocol):
    """Minimal vector store interface for querying by service."""

    def query_by_service(
        self,
        service: str,
        query: str,
        top_k: int = 10,
    ) -> list[dict[str, Any]]: ...


@dataclass(frozen=True)
class RetrievalResult:
    """Structured result from the three-tier Agentic RAG retriever."""

    status: str  # "OK" | "EXACT_VERSION_DOCS_MISSING" | "NO_RELEVANT_KNOWLEDGE"
    chunks: list[RetrievedChunk] = field(default_factory=list)
    rewrite_attempts: int = 0
    exact_version_missing: bool = False


def default_keyword_grader(query: str, content: str) -> bool:
    """Deterministic fallback relevance grader based on query token overlap."""
    tokens = [t.lower() for t in query.split() if len(t) > 2]
    if not tokens:
        return True
    lowered = content.lower()
    return any(tok in lowered for tok in tokens)


def default_query_rewriter(query: str, attempt: int) -> str:
    """Deterministic fallback query rewriter broadening symptom terms."""
    return f"{query} root cause troubleshooting runbook attempt_{attempt}"


class AgenticRAGRetriever:
    """Three-tier SemVer-aware Agentic RAG retriever with grading and query rewriting."""

    def __init__(
        self,
        store: VectorStoreProtocol,
        grader: Callable[[str, str], bool] = default_keyword_grader,
        rewriter: Callable[[str, int], str] = default_query_rewriter,
        max_rewrites: int = 2,
        min_relevant_tier1: int = 2,
    ) -> None:
        self.store = store
        self.grader = grader
        self.rewriter = rewriter
        self.max_rewrites = max_rewrites
        self.min_relevant_tier1 = min_relevant_tier1

    def retrieve(
        self,
        service: str,
        target_version: str | None,
        query: str,
        top_k: int = 5,
    ) -> RetrievalResult:
        """Execute three-tier retrieval without ever relaxing the service filter."""
        # Tier 1: Exact service + exact SemVer (with up to max_rewrites)
        current_query = query
        tier1_hits: list[RetrievedChunk] = []
        rewrites_used = 0

        for attempt in range(self.max_rewrites + 1):
            candidates = self.store.query_by_service(
                service=service, query=current_query, top_k=top_k * 3
            )
            tier1_hits = self._filter_and_grade_tier1(
                candidates, service, target_version, current_query
            )
            if len(tier1_hits) >= self.min_relevant_tier1:
                return RetrievalResult(
                    status="OK",
                    chunks=tier1_hits[:top_k],
                    rewrite_attempts=rewrites_used,
                    exact_version_missing=False,
                )
            if attempt < self.max_rewrites:
                rewrites_used += 1
                current_query = self.rewriter(query, rewrites_used)

        # Tier 2: Valid older SemVer versions of the SAME service, newest to oldest
        all_candidates = self.store.query_by_service(
            service=service, query=current_query, top_k=top_k * 5
        )
        tier2_hits = self._filter_and_grade_tier2(
            all_candidates, service, target_version, current_query
        )

        # Tier 3: Unversioned or invalid-version docs of the SAME service (lower priority)
        tier3_hits = self._filter_and_grade_tier3(all_candidates, service, current_query)

        combined = tier1_hits + tier2_hits + tier3_hits
        if not combined:
            return RetrievalResult(
                status="NO_RELEVANT_KNOWLEDGE",
                chunks=[],
                rewrite_attempts=rewrites_used,
                exact_version_missing=True,
            )

        return RetrievalResult(
            status="EXACT_VERSION_DOCS_MISSING",
            chunks=combined[:top_k],
            rewrite_attempts=rewrites_used,
            exact_version_missing=True,
        )

    def _to_chunk(
        self,
        item: dict[str, Any],
        tier: int,
        label: str,
        is_historical: bool,
    ) -> RetrievedChunk:
        return RetrievedChunk(
            chunk_id=str(item["chunk_id"]),
            doc_id=str(item.get("doc_id", "")),
            source_type=str(item.get("source_type", "runbook")),
            service=str(item["service"]),
            source_version=str(item.get("version", "unversioned")),
            file_path=str(item.get("file_path", "")),
            section=str(item.get("section", "")),
            content=str(item["content"]),
            tier=tier,
            label=label,
            is_historical=is_historical,
        )

    def _filter_and_grade_tier1(
        self,
        candidates: list[dict[str, Any]],
        service: str,
        target_version: str | None,
        query: str,
    ) -> list[RetrievedChunk]:
        results: list[RetrievedChunk] = []
        for item in candidates:
            if item.get("service") != service:
                continue
            ver = item.get("version")
            if not is_exact_semver(ver, target_version):
                continue
            if self.grader(query, str(item.get("content", ""))):
                results.append(
                    self._to_chunk(
                        item, tier=1, label=f"EXACT - version {ver}", is_historical=False
                    )
                )
        return results

    def _filter_and_grade_tier2(
        self,
        candidates: list[dict[str, Any]],
        service: str,
        target_version: str | None,
        query: str,
    ) -> list[RetrievedChunk]:
        matched: list[tuple[Any, dict[str, Any]]] = []
        for item in candidates:
            if item.get("service") != service:
                continue
            ver = item.get("version")
            if not is_older_valid_semver(ver, target_version):
                continue
            if self.grader(query, str(item.get("content", ""))):
                parsed = parse_semver(ver)
                if parsed is not None:
                    matched.append((parsed, item))

        matched.sort(key=lambda pair: pair[0], reverse=True)
        return [
            self._to_chunk(
                item,
                tier=2,
                label=f"HISTORICAL - version {item.get('version')}",
                is_historical=True,
            )
            for _, item in matched
        ]

    def _filter_and_grade_tier3(
        self,
        candidates: list[dict[str, Any]],
        service: str,
        query: str,
    ) -> list[RetrievedChunk]:
        results: list[RetrievedChunk] = []
        for item in candidates:
            if item.get("service") != service:
                continue
            ver = item.get("version")
            if parse_semver(ver) is not None:
                continue
            if self.grader(query, str(item.get("content", ""))):
                results.append(
                    self._to_chunk(
                        item,
                        tier=3,
                        label="UNVERSIONED / INVALID_VERSION",
                        is_historical=False,
                    )
                )
        return results
