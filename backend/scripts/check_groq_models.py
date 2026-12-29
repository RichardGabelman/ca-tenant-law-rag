#!/usr/bin/env python3
"""Check that the Groq models configured in this repo are still available.

Exit codes:
  0 - all configured models are available
  1 - one or more configured models are missing (retired or no access)
  2 - could not run the check (missing GROQ_API_KEY or API error)
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
MODELS_API = "https://api.groq.com/openai/v1/models"
USER_AGENT = "Mozilla/5.0 (compatible; ca-tenant-law-rag-model-check/1.0)"


def _read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip().strip('"').strip("'")
    return values


def _default_from_source(path: Path, var: str) -> str | None:
    text = path.read_text(encoding="utf-8")
    m = re.search(rf'{var}\s*=\s*os\.getenv\(\s*"[A-Z_]+"\s*,\s*"([^"]+)"\s*\)', text)
    return m.group(1) if m else None


def configured_models() -> dict[str, str]:
    env = _read_env(BACKEND_DIR / ".env")
    defaults = {
        "RAG_MODEL (/ask)": _default_from_source(BACKEND_DIR / "api/main.py", "RAG_MODEL"),
        "ENRICH_MODEL (ingestion)": _default_from_source(
            BACKEND_DIR / "ingest/summarize.py", "MODEL"
        ),
    }
    models: dict[str, str] = {}
    for label, default in defaults.items():
        if default:
            models[label] = default
    for label, env_var in [
        ("RAG_MODEL (/ask)", "RAG_MODEL"),
        ("ENRICH_MODEL (ingestion)", "ENRICH_MODEL"),
    ]:
        if os.getenv(env_var) or env.get(env_var):
            models[label] = os.getenv(env_var) or env[env_var]
    return models


def active_models(api_key: str) -> list[str]:
    req = urllib.request.Request(
        MODELS_API,
        headers={
            "Authorization": f"Bearer {api_key}",
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return sorted(str(m["id"]) for m in data.get("data", []) if m.get("id"))


def main() -> int:
    api_key = os.getenv("GROQ_API_KEY") or _read_env(BACKEND_DIR / ".env").get(
        "GROQ_API_KEY", ""
    )
    if not api_key:
        print("GROQ_API_KEY is not configured; cannot check Groq models.")
        return 2

    models = configured_models()
    if not models:
        print("Could not determine configured model IDs from source.")
        return 2

    try:
        available = active_models(api_key)
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")[:500]
        except Exception:
            pass
        detail = f": {body}" if body else ""
        print(f"Failed to query Groq Models API: HTTP {e.code} {e.reason}{detail}")
        return 2
    except Exception as e:
        print(f"Failed to query Groq Models API: {e}")
        return 2

    print(f"Active Groq models for this key: {', '.join(available)}")
    missing = [(label, model) for label, model in models.items() if model not in available]
    for label, model in models.items():
        status = "OK" if model not in [m for _, m in missing] else "MISSING"
        print(f"{status}: {label} -> {model}")

    if missing:
        print(
            "\nOne or more configured Groq models are unavailable (retired or no access). "
            "Update the model ID in backend/api/main.py or backend/ingest/summarize.py "
            "(or RAG_MODEL/ENRICH_MODEL in .env)."
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
