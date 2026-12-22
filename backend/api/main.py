import json
import logging
import os

import chromadb
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from groq import Groq
from pydantic import BaseModel, Field
from sentence_transformers import SentenceTransformer

load_dotenv()

logger = logging.getLogger(__name__)

CHROMA_DIR = os.getenv("CHROMA_DIR", "../chroma_db")
ALLOWED_ORIGINS = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
RAG_MODEL = os.getenv("RAG_MODEL", "openai/gpt-oss-120b")
TOP_K_FETCH = 10
TOP_K_CONTEXT = 3
MAX_QUESTION_LENGTH = 1500

origins = [origin.strip() for origin in ALLOWED_ORIGINS.split(",") if origin.strip()]

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

embedder: SentenceTransformer | None = None
collection = None
groq_client: Groq | None = None


def get_embedder() -> SentenceTransformer:
    global embedder
    if embedder is None:
        embedder = SentenceTransformer("all-MiniLM-l6-v2")
    return embedder


def get_collection():
    global collection
    if collection is None:
        client = chromadb.PersistentClient(path=CHROMA_DIR)
        collection = client.get_collection("tenant_rights")
    return collection


def get_groq_client() -> Groq:
    global groq_client
    if groq_client is None:
        if not GROQ_API_KEY:
            raise RuntimeError("GROQ_API_KEY is not configured")
        groq_client = Groq(api_key=GROQ_API_KEY)
    return groq_client


class SectionResult(BaseModel):
    section_num: str
    citation_url: str
    raw_text: str
    summary: str
    score: float


class QueryRequest(BaseModel):
    situation: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)


class QueryResponse(BaseModel):
    results: list[SectionResult]


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.post("/query", response_model=QueryResponse)
def query(request: QueryRequest):
    question = request.situation.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Please describe your situation.")

    sections = retrieve_sections(question, k_fetch=50, k_context=None)
    return QueryResponse(results=sections)


def retrieve_sections(
    question: str, k_fetch: int, k_context: int | None
) -> list[SectionResult]:
    """Embed the question, query Chroma, deduplicate by section, and optionally cap results."""
    embedding = get_embedder().encode(question).tolist()

    results = get_collection().query(
        query_embeddings=[embedding],
        n_results=k_fetch,
        include=["metadatas", "distances"],
    )
    metadatas = results.get("metadatas") or []
    distances = results.get("distances") or []
    if not metadatas or not distances:
        return []

    seen: set[str] = set()
    sections: list[SectionResult] = []

    for metadata, distance in zip(metadatas[0], distances[0]):
        section_num = str(metadata["section_num"])
        if section_num in seen:
            continue
        seen.add(section_num)

        sections.append(
            SectionResult(
                section_num=section_num,
                citation_url=str(metadata["citation_url"]),
                raw_text=str(metadata["raw_text"]),
                summary=str(metadata["summary"]),
                score=round(1 - float(distance), 3),
            )
        )

        if k_context is not None and len(sections) == k_context:
            break

    return sections


def retrieve_top_sections(
    question: str, k_fetch: int, k_context: int
) -> list[SectionResult]:
    """Backward-compatible wrapper used by tests and older callers."""
    return retrieve_sections(question, k_fetch=k_fetch, k_context=k_context)


def build_rag_prompt(question: str, sections: list[SectionResult]) -> str:
    context_blocks = "\n\n".join(
        f"--- California Civil Code § {s.section_num} ---\n{s.raw_text}"
        for s in sections
    )

    return f"""You are a legal information assistant helping California tenants understand their rights.
You are NOT a lawyer and must not provide legal advice. Provide clear, accurate information based only on the statutes provided.

A tenant has asked the following question:
"{question}"

Below are the relevant sections of California Civil Code. Use ONLY these sections to answer. If the answer cannot be determined from the provided text, say so clearly.

{context_blocks}

Respond ONLY with a JSON object in exactly this format, no preamble, no markdown:
{{
  "answer": "A plain-English explanation (3-6 sentences) a non-lawyer renter could understand. Do not invent anything not supported by the statutes above. End with a reminder that this is general legal information, not legal advice.",
  "cited_sections": ["1234", "1235"]
}}

cited_sections must contain only section numbers from the statutes provided above that you actually drew from to write the answer. Omit any that were not relevant."""


def call_groq_rag(prompt: str) -> tuple[str, list[str]]:
    try:
        kwargs = dict(
            model=RAG_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=1200 if "gpt-oss" in RAG_MODEL else 600,
            response_format={"type": "json_object"},
        )
        if "gpt-oss" in RAG_MODEL:
            kwargs["reasoning_effort"] = "low"
        response = get_groq_client().chat.completions.create(**kwargs)
    except HTTPException:
        raise
    except Exception:
        logger.exception("Groq chat completion failed")
        raise HTTPException(status_code=502, detail="LLM generation unavailable.")

    raw = str(response.choices[0].message.content)

    try:
        data = json.loads(raw)
        answer = str(data["answer"])
        cited = [str(s) for s in data.get("cited_sections", [])]
    except (json.JSONDecodeError, KeyError, TypeError):
        logger.exception("Groq returned malformed JSON: %s", raw[:500])
        raise HTTPException(status_code=502, detail="LLM generation unavailable.")

    return answer, cited


def validate_cited_sections(
    cited_sections: list[str], sections: list[SectionResult]
) -> list[str]:
    allowed = {section.section_num for section in sections}
    filtered: list[str] = []
    for section_num in cited_sections:
        if section_num in allowed and section_num not in filtered:
            filtered.append(section_num)
    return filtered


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_LENGTH)


class AskResponse(BaseModel):
    answer: str
    cited_sections: list[str]
    context_sections: list[SectionResult]
    llm_status: str = "ok"


@app.post("/ask", response_model=AskResponse)
def ask(request: AskRequest):
    question = request.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Please provide a question.")

    sections = retrieve_sections(question, TOP_K_FETCH, TOP_K_CONTEXT)

    if not sections:
        raise HTTPException(status_code=404, detail="No relevant sections found.")

    prompt = build_rag_prompt(question, sections)
    llm_status = "ok"
    try:
        answer, cited_sections = call_groq_rag(prompt)
        cited_sections = validate_cited_sections(cited_sections, sections)
    except HTTPException:
        logger.warning("Falling back to retrieval-only answer for /ask")
        answer = (
            "AI-generated summary is temporarily unavailable, but here are the relevant "
            "statute sections:"
        )
        cited_sections = [s.section_num for s in sections]
        llm_status = "fallback"

    return AskResponse(
        answer=answer,
        cited_sections=cited_sections,
        context_sections=sections,
        llm_status=llm_status,
    )
