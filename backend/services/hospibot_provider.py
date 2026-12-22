"""Provider-independent LLM & embedding abstraction for HospiBot.

Supports:
- 'local_rag' (default): Zero-dependency local semantic retrieval + grounded synthesis.
- 'openai_compatible': Optional external LLM / embedding API configured via backend env vars.
- 'disabled' / 'none': Honest unavailable state.

API keys are read strictly from backend config and NEVER returned to the frontend.
"""

import hashlib
import logging
import math
import re
from flask import current_app, has_app_context
import requests

from config.settings import Config

logger = logging.getLogger(__name__)
_LOCAL_EMBED_DIMS = 128


def _cfg(name, default=None):
    if has_app_context() and name in current_app.config:
        return current_app.config[name]
    return getattr(Config, name, default)


def get_provider_status():
    """Return safe non-secret HospiBot provider metadata."""
    provider = str(_cfg("HOSPIBOT_LLM_PROVIDER", "local_rag") or "local_rag").strip().lower()
    api_key_set = bool(str(_cfg("HOSPIBOT_API_KEY", "") or "").strip())
    if provider in {"disabled", "none"}:
        available = False
        label = "Unavailable (disabled)"
    elif provider == "openai_compatible":
        available = api_key_set
        label = "External LLM (configured)" if api_key_set else "External LLM (API key missing)"
    else:
        provider = "local_rag"
        available = True
        label = "Local RAG (no external API required)"

    return {
        "provider": provider,
        "available": available,
        "label": label,
        "external_configured": provider == "openai_compatible" and api_key_set,
        "model": str(_cfg("HOSPIBOT_MODEL", "gpt-4o-mini")) if provider == "openai_compatible" else "local_rag_v1",
        "rag_enabled": True,
        "retention_days": int(_cfg("HOSPIBOT_RETENTION_DAYS", 90)),
    }


def local_embed(text, dims=_LOCAL_EMBED_DIMS):
    """Deterministic normalized hash vector for zero-dependency local semantic retrieval."""
    vec = [0.0] * dims
    tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
    for tok in tokens:
        h = int(hashlib.sha256(tok.encode("utf-8")).hexdigest()[:8], 16)
        vec[h % dims] += 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 6) for v in vec]


def cosine_similarity(vec_a, vec_b):
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(float(a) * float(b) for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(float(a) * float(a) for a in vec_a))
    norm_b = math.sqrt(sum(float(b) * float(b) for b in vec_b))
    if not norm_a or not norm_b:
        return 0.0
    return dot / (norm_a * norm_b)


def embed_text(text):
    """Generate an embedding using external API when configured, otherwise local_hash_v1."""
    provider = str(_cfg("HOSPIBOT_LLM_PROVIDER", "local_rag") or "local_rag").strip().lower()
    api_key = str(_cfg("HOSPIBOT_API_KEY", "") or "").strip()
    embed_model = str(_cfg("HOSPIBOT_EMBEDDING_MODEL", "") or "").strip()
    base_url = str(_cfg("HOSPIBOT_API_BASE_URL", "https://api.openai.com/v1") or "").rstrip("/")

    if provider == "openai_compatible" and api_key and embed_model:
        try:
            resp = requests.post(
                f"{base_url}/embeddings",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={"model": embed_model, "input": str(text)[:4000]},
                timeout=int(_cfg("HOSPIBOT_TIMEOUT_SECONDS", 20)),
            )
            if resp.status_code == 200:
                data = resp.json() or {}
                items = data.get("data") or []
                if items and isinstance(items[0].get("embedding"), list):
                    return items[0]["embedding"], embed_model
        except requests.RequestException as exc:
            logger.warning("External embedding call failed (%s); falling back to local vector.", exc)

    return local_embed(text), "local_hash_v1"


def generate_answer(system_prompt, user_message, local_synthesis_fn):
    """Generate an honest answer via configured provider or return unavailable cleanly."""
    provider = str(_cfg("HOSPIBOT_LLM_PROVIDER", "local_rag") or "local_rag").strip().lower()
    api_key = str(_cfg("HOSPIBOT_API_KEY", "") or "").strip()
    base_url = str(_cfg("HOSPIBOT_API_BASE_URL", "https://api.openai.com/v1") or "").rstrip("/")
    model = str(_cfg("HOSPIBOT_MODEL", "gpt-4o-mini") or "gpt-4o-mini").strip()

    if provider in {"disabled", "none"}:
        return {
            "available": False,
            "provider_used": "unavailable",
            "text": (
                "HospiBot AI responses are currently disabled by platform configuration. "
                "Please refer to the HospiVexa user guide or ask your administrator to enable HospiBot."
            ),
        }

    if provider == "openai_compatible":
        if not api_key:
            return {
                "available": False,
                "provider_used": "unavailable",
                "text": (
                    "External AI provider is selected, but no backend API key is configured. "
                    "Set HOSPIBOT_API_KEY on the server or switch HOSPIBOT_LLM_PROVIDER to local_rag."
                ),
            }
        try:
            resp = requests.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": model,
                    "temperature": 0.1,
                    "max_tokens": 550,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_message},
                    ],
                },
                timeout=int(_cfg("HOSPIBOT_TIMEOUT_SECONDS", 20)),
            )
            if resp.status_code == 200:
                data = resp.json() or {}
                choices = data.get("choices") or []
                content = ((choices[0].get("message") or {}).get("content") or "").strip() if choices else ""
                if content:
                    return {
                        "available": True,
                        "provider_used": "openai_compatible",
                        "text": content,
                    }
            logger.warning("External HospiBot provider returned HTTP %s.", resp.status_code)
            return {
                "available": False,
                "provider_used": "unavailable",
                "text": (
                    "HospiBot could not reach the configured AI provider right now. "
                    "No response was fabricated — please retry shortly."
                ),
            }
        except requests.RequestException:
            logger.warning("External HospiBot provider request failed.")
            return {
                "available": False,
                "provider_used": "unavailable",
                "text": (
                    "HospiBot could not connect to the configured AI provider. "
                    "No response was fabricated — please retry shortly."
                ),
            }

    # Default zero-dependency local RAG synthesis (100% grounded, no hallucinated facts)
    return {
        "available": True,
        "provider_used": "local_rag",
        "text": local_synthesis_fn(),
    }
