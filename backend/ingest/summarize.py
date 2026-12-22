"""Generates plain-English summaries and example questions for each law chunk."""

import json
import os
import time

from dotenv import load_dotenv
from groq import Groq

from ingest.load import build_chunks

load_dotenv()

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
# Groq retired meta-llama/llama-4-scout-17b-16e-instruct on 2026-07-17;
# openai/gpt-oss-120b is the recommended production replacement.
MODEL = os.getenv("ENRICH_MODEL", "openai/gpt-oss-120b")
DELAY_SECONDS = float(os.getenv("ENRICH_DELAY_SECONDS", "3"))


def build_prompt(chunk: dict) -> str:
    code = chunk.get("code", "CIV")
    return f"""You are helping build a legal information tool for California tenants.

Below is the full text of California {code} § {chunk["section_num"]}.

Your task is to produce two things:
1. A plain-English summary (3-5 sentences) that a non-lawyer renter could understand. Cover the key rights and obligations this section establishes.
2. Exactly 5 example questions that a tenant might ask whose answer would be found in this section. Questions should be natural, conversational, and varied — not just paraphrases of each other.

Respond ONLY with a JSON object in exactly this format, no preamble, no markdown:
{{
  "summary": "...",
  "questions": [
    "...",
    "...",
    "...",
    "...",
    "..."
  ]
}}

California {code} § {chunk["section_num"]}:
{chunk["full_text"]}"""


def _cache_path(cache_dir: str | None, section_num: str) -> str | None:
    if not cache_dir:
        return None
    os.makedirs(cache_dir, exist_ok=True)
    safe = section_num.replace("/", "_")
    return os.path.join(cache_dir, f"{safe}.json")


def _load_cached(cache_dir: str | None, section_num: str) -> dict | None:
    path = _cache_path(cache_dir, section_num)
    if not path or not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data.get("summary"), str) and isinstance(data.get("questions"), list):
        return data
    return None


def _save_cached(cache_dir: str | None, section_num: str, data: dict) -> None:
    path = _cache_path(cache_dir, section_num)
    if not path:
        return
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _parse_enrichment(raw: str) -> tuple[str, list[str]]:
    """Validate/normalize a Groq JSON response into (summary, questions)."""
    data = json.loads(raw)
    # gpt-oss occasionally returns a JSON array instead of the requested object.
    if isinstance(data, list):
        candidates = [
            item
            for item in data
            if isinstance(item, dict)
            and isinstance(item.get("summary"), str)
            and isinstance(item.get("questions"), list)
        ]
        if not candidates:
            raise ValueError(
                f"unexpected JSON array ({len(data)} items) without summary/questions"
            )
        data = candidates[0]
    if not isinstance(data, dict):
        raise ValueError(f"unexpected JSON type: {type(data).__name__}")

    summary = data.get("summary")
    questions = data.get("questions")
    if not isinstance(summary, str) or not summary.strip():
        raise ValueError("missing summary")
    if not isinstance(questions, list) or not questions:
        raise ValueError("missing questions")
    cleaned = [str(q).strip() for q in questions if str(q).strip()]
    if not cleaned:
        raise ValueError("empty questions")
    return summary.strip(), cleaned


def enrich_chunks(
    chunks: list[dict],
    *,
    cache_dir: str | None = None,
    delay_seconds: float = DELAY_SECONDS,
    model: str = MODEL,
    max_attempts: int = 3,
) -> list[dict]:
    client = None
    enriched = []
    errors: list[str] = []

    for i, chunk in enumerate(chunks):
        section_num = chunk["section_num"]
        cached = _load_cached(cache_dir, section_num)
        if cached:
            chunk["summary"] = cached["summary"]
            chunk["questions"] = cached["questions"]
            enriched.append(chunk)
            print(f"[{i + 1}/{len(chunks)}] § {section_num}... cached")
            continue

        print(f"[{i + 1}/{len(chunks)}] § {section_num}...")
        if client is None:
            if not GROQ_API_KEY:
                raise RuntimeError("GROQ_API_KEY is required for enrichment")
            client = Groq(api_key=GROQ_API_KEY)
            # Fail fast if the configured model has been retired for this key/tier,
            # instead of making dozens of 404 calls.
            try:
                available = {m.id for m in client.models.list().data}
                if model not in available:
                    raise RuntimeError(
                        f"Groq model '{model}' is not available for this API key "
                        f"(retired or no access). Active models: {', '.join(sorted(available))}"
                    )
            except RuntimeError:
                raise
            except Exception as e:
                print(f" Could not verify model availability: {e}")

        last_error = None
        for attempt in range(1, max_attempts + 1):
            try:
                kwargs = dict(
                    model=model,
                    messages=[{"role": "user", "content": build_prompt(chunk)}],
                    temperature=0.3,
                    # Reasoning tokens count toward the budget on gpt-oss models.
                    max_tokens=1500 if "gpt-oss" in model else 500,
                    response_format={"type": "json_object"},
                )
                if "gpt-oss" in model:
                    kwargs["reasoning_effort"] = "low"
                response = client.chat.completions.create(**kwargs)

                summary, questions = _parse_enrichment(
                    str(response.choices[0].message.content)
                )
                chunk["summary"] = summary
                chunk["questions"] = questions
                _save_cached(
                    cache_dir,
                    section_num,
                    {"summary": summary, "questions": questions},
                )
                enriched.append(chunk)
                print(f" OK summary + {len(questions)} questions")
                break

            except (json.JSONDecodeError, KeyError, ValueError) as e:
                last_error = f"parse error - {e}"
            except Exception as e:
                # Don't spin through every section on auth/model/config errors.
                if getattr(e, "status_code", None) in (401, 403, 404, 422):
                    raise RuntimeError(
                        f"Groq API error ({getattr(e, 'status_code')}) at § {section_num}: {e}"
                    ) from e
                last_error = f"API error - {e}"

            if attempt < max_attempts:
                print(f" {last_error}; retrying ({attempt}/{max_attempts - 1})")
                time.sleep(2 * attempt)
            else:
                errors.append(f"§ {section_num}: {last_error}")
                print(f" {last_error}, skipping")

        if i < len(chunks) - 1:
            time.sleep(delay_seconds)

    print(f"\nEnriched {len(enriched)}/{len(chunks)} chunks")
    if errors:
        print(f"Failed {len(errors)} chunks; first errors: {errors[:3]}")
    if not enriched and chunks:
        raise RuntimeError(
            f"Enrichment failed for all {len(chunks)} chunks; first errors: {errors[:3]}"
        )
    return enriched


if __name__ == "__main__":
    chunks = build_chunks()
    enriched = enrich_chunks(chunks)

    if enriched:
        sample = enriched[0]
        print(f"\n--- Sample: {sample['section_num']} ---")
        print(f"Summary: {sample['summary'][:200]}...")
        print("Questions:")
        for q in sample["questions"]:
            print(f" - {q}")
