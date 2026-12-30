from __future__ import annotations

import chromadb

from pair.config.settings import load_settings
from pair.rag.ingestion import load_knowledge_base_chunks


def ingest_to_chromadb() -> int:
    """Load knowledge-base chunks and persist them to local ChromaDB."""
    settings = load_settings()
    chunks = load_knowledge_base_chunks(settings.knowledge_base_dir)
    if not chunks:
        return 0

    settings.chroma_dir.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(settings.chroma_dir))
    collection = client.get_or_create_collection(name="pair_knowledge_base")
    collection.upsert(
        ids=[c.chunk_id for c in chunks],
        documents=[c.content for c in chunks],
        metadatas=[c.to_metadata() for c in chunks],
    )
    return len(chunks)


if __name__ == "__main__":
    count = ingest_to_chromadb()
    print(f"Indexed {count} knowledge-base chunks into ChromaDB.")
