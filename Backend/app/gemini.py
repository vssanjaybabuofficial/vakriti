"""Shared google-genai client (Vertex AI by default; AI Studio key from Secret Manager for local dev)."""
from __future__ import annotations

import logging
import time
from functools import lru_cache
from typing import TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel

from app.config import get_settings
from app.security.secrets import secrets

T = TypeVar("T", bound=BaseModel)
log = logging.getLogger(__name__)
_EMBED_RETRY_AFTER = 60.0
_embed_paused_until = 0.0


@lru_cache
def client() -> genai.Client:
    s = get_settings()
    if s.use_vertex:
        return genai.Client(vertexai=True, project=s.gcp_project or None, location=s.gcp_location)
    return genai.Client(api_key=secrets().require("gemini_api_key"))  # Secret Manager: gemini-api-key


@lru_cache
def live_client() -> genai.Client:
    """Gemini Live is regional on Vertex, while text models use the global endpoint."""
    s = get_settings()
    if s.use_vertex:
        return genai.Client(vertexai=True, project=s.gcp_project or None, location=s.gcp_live_location)
    return genai.Client(api_key=secrets().require("gemini_api_key"))  # Secret Manager: gemini-api-key


def structured_config(schema: type[T], system: str | None, temperature: float) -> types.GenerateContentConfig:
    """Vertex AI accepts the pydantic schema directly. The Gemini Developer API (API-key route) rejects schemas
    with additionalProperties (e.g. dict[str, str] fields), so it gets the plain JSON Schema instead."""
    if get_settings().use_vertex:
        return types.GenerateContentConfig(system_instruction=system, temperature=temperature,
                                           response_mime_type="application/json", response_schema=schema)
    return types.GenerateContentConfig(system_instruction=system, temperature=temperature,
                                       response_mime_type="application/json",
                                       response_json_schema=schema.model_json_schema())


async def structured(model: str, contents: list[types.Part | str] | str, schema: type[T],
                     system: str | None = None, temperature: float = 0.1) -> T:
    resp = await client().aio.models.generate_content(
        model=model,
        contents=contents,
        config=structured_config(schema, system, temperature),
    )
    if isinstance(resp.parsed, schema):
        return resp.parsed
    if isinstance(resp.parsed, dict):  # response_json_schema (API-key route) parses to a plain dict
        return schema.model_validate(resp.parsed)
    return schema.model_validate_json(resp.text or "{}")


async def text(model: str, contents: list[types.Part | str] | str, system: str | None = None,
               temperature: float = 0.3) -> str:
    resp = await client().aio.models.generate_content(
        model=model, contents=contents,
        config=types.GenerateContentConfig(system_instruction=system, temperature=temperature),
    )
    return resp.text or ""


async def embed(texts: list[str], task: str = "RETRIEVAL_DOCUMENT") -> list[list[float]] | None:
    """Embed texts with the configured model (multilingual: Tamil/Hinglish code-mixing). Returns None when
    embeddings are off or the call fails; callers fall back to keyword recall. After a failure, calls pause
    for a minute so an offline dev box does not pay a timeout on every memory write."""
    global _embed_paused_until
    s = get_settings()
    if not s.memory_embeddings or not texts or time.monotonic() < _embed_paused_until:
        return None
    try:
        resp = await client().aio.models.embed_content(
            model=s.embedding_model, contents=texts,
            config=types.EmbedContentConfig(task_type=task, output_dimensionality=s.embedding_dim),
        )
        vectors = [list(e.values or []) for e in resp.embeddings or []]
        return vectors if len(vectors) == len(texts) and all(vectors) else None
    except Exception as exc:  # noqa: BLE001 - recall must degrade, never crash an agent step
        _embed_paused_until = time.monotonic() + _EMBED_RETRY_AFTER
        log.warning("embedding unavailable (%s); keyword recall for the next %.0fs", exc, _EMBED_RETRY_AFTER)
        return None
