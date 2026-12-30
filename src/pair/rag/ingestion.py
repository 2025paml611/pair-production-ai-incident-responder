from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pair.guardrails.masking import redact_secrets


@dataclass(frozen=True)
class KBChunk:
    """A preprocessed, secret-masked knowledge-base chunk with citation metadata."""

    chunk_id: str
    doc_id: str
    source_type: str
    service: str
    version: str
    file_path: str
    section: str
    content: str

    def to_metadata(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "source_type": self.source_type,
            "service": self.service,
            "version": self.version,
            "file_path": self.file_path,
            "section": self.section,
        }


def _extract_frontmatter_and_body(text: str) -> tuple[dict[str, str], str]:
    """Extract simple key: value YAML-style frontmatter if present."""
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    meta: dict[str, str] = {}
    for line in parts[1].splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip().lower()] = v.strip().strip("'\"")
    return meta, parts[2].strip()


def _chunk_text(
    text: str,
    chunk_size_chars: int = 1800,
    overlap_chars: int = 350,
) -> list[str]:
    """Split text into overlapping character chunks (~500 tokens, ~100-token overlap)."""
    normalized = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not normalized:
        return []
    if len(normalized) <= chunk_size_chars:
        return [normalized]

    chunks: list[str] = []
    start = 0
    step = max(1, chunk_size_chars - overlap_chars)
    while start < len(normalized):
        end = start + chunk_size_chars
        chunks.append(normalized[start:end].strip())
        if end >= len(normalized):
            break
        start += step
    return chunks


def load_knowledge_base_chunks(kb_dir: Path) -> list[KBChunk]:
    """Load and chunk runbooks, postmortems, and service_ownership from data/knowledge_base/."""
    if not kb_dir.is_dir():
        return []

    chunks: list[KBChunk] = []
    source_dirs = {
        "runbooks": "runbook",
        "postmortems": "postmortem",
        "service_ownership": "service_ownership",
    }

    for folder_name, source_type in source_dirs.items():
        sub_dir = kb_dir / folder_name
        if not sub_dir.is_dir():
            continue
        for file_path in sorted(sub_dir.glob("*")):
            if file_path.suffix.lower() not in {".md", ".json"}:
                continue
            raw_text = redact_secrets(file_path.read_text(encoding="utf-8"))
            if file_path.suffix.lower() == ".json":
                data = json.loads(raw_text)
                service = str(data.get("service", "unknown"))
                version = str(data.get("version", "unversioned"))
                doc_id = str(data.get("doc_id", file_path.stem))
                body = json.dumps(data, indent=2)
            else:
                meta, body = _extract_frontmatter_and_body(raw_text)
                service = meta.get("service", "unknown")
                version = meta.get("version", "unversioned")
                doc_id = meta.get("doc_id", file_path.stem)

            for idx, piece in enumerate(_chunk_text(body)):
                digest = hashlib.sha256(f"{file_path.name}:{idx}".encode()).hexdigest()[:8]
                chunk_id = f"{doc_id}-c{idx}-{digest}"
                section = f"{source_type} > {service} > chunk-{idx}"
                chunks.append(
                    KBChunk(
                        chunk_id=chunk_id,
                        doc_id=doc_id,
                        source_type=source_type,
                        service=service,
                        version=version,
                        file_path=str(file_path),
                        section=section,
                        content=piece,
                    )
                )
    return chunks
