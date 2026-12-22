"""Embeds selected California law sections into a Chroma vector database."""

import os

import chromadb
from dotenv import load_dotenv
from sentence_transformers import SentenceTransformer

from ingest.load import build_chunks
from ingest.summarize import enrich_chunks

load_dotenv()

CHROMA_DIR = os.getenv("CHROMA_DIR", "../chroma_db")
MODEL_NAME = "all-MiniLM-L6-v2"
COLLECTION_NAME = "tenant_rights"


def build_chroma_db(
    *,
    pubinfo_dir: str | None = None,
    chroma_dir: str = CHROMA_DIR,
    collection_name: str = COLLECTION_NAME,
    code: str = "CIV",
    min_section: float = 1940.0,
    max_section: float = 1954.0,
    model_name: str = MODEL_NAME,
    cache_dir: str | None = None,
    reset: bool = True,
) -> dict:
    """Embed selected sections and store them in a Chroma DB directory."""
    model = SentenceTransformer(model_name)
    chunks = build_chunks(pubinfo_dir=pubinfo_dir or os.getenv("PUBINFO_DIR", "../../pubinfo_2025"), code=code, min_section=min_section, max_section=max_section)
    enriched = enrich_chunks(chunks, cache_dir=cache_dir)

    os.makedirs(chroma_dir, exist_ok=True)
    client = chromadb.PersistentClient(path=chroma_dir)

    if reset:
        try:
            client.delete_collection(collection_name)
        except (ValueError, Exception):
            # Missing collection or incompatible existing DB; treat as fresh build.
            pass

    collection = client.create_collection(
        collection_name, metadata={"hnsw:space": "cosine"}
    )

    embedded_sections = 0
    for chunk in enriched:
        section_num = chunk["section_num"]
        section_id = chunk["section_id"]

        metadata = {
            "section_num": section_num,
            "citation_url": chunk["citation_url"],
            "summary": chunk["summary"],
            "raw_text": chunk["full_text"],
            "code": chunk.get("code", code),
        }

        summary_embedding = model.encode(chunk["summary"]).tolist()
        collection.add(
            ids=[f"{section_id}_summary"],
            embeddings=[summary_embedding],
            documents=[chunk["summary"]],
            metadatas=[metadata],
        )

        for i, question in enumerate(chunk["questions"]):
            question_embedding = model.encode(question).tolist()
            collection.add(
                ids=[f"{section_id}_q{i}"],
                embeddings=[question_embedding],
                documents=[question],
                metadatas=[metadata],
            )

        embedded_sections += 1
        print(f"{chunk['section_num']} OK")

    count = collection.count()
    print(f"\nDone - {count} chunks stored in Chroma ({chroma_dir})")
    return {
        "chroma_dir": chroma_dir,
        "collection_name": collection_name,
        "sections_selected": len(chunks),
        "sections_embedded": embedded_sections,
        "documents": count,
        "model_name": model_name,
    }


def embed_chunks():
    """Backward-compatible default build."""
    return build_chroma_db()


if __name__ == "__main__":
    embed_chunks()
