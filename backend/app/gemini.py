"""Shared google-genai client (Vertex AI by default, AI Studio key for local dev)."""
from __future__ import annotations

from functools import lru_cache
from typing import TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel

from app.config import get_settings

T = TypeVar("T", bound=BaseModel)


@lru_cache
def client() -> genai.Client:
    s = get_settings()
    if s.use_vertex:
        return genai.Client(vertexai=True, project=s.gcp_project or None, location=s.gcp_location)
    return genai.Client()  # reads GOOGLE_API_KEY


async def structured(model: str, contents: list[types.Part | str] | str, schema: type[T],
                     system: str | None = None, temperature: float = 0.1) -> T:
    resp = await client().aio.models.generate_content(
        model=model,
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=system,
            temperature=temperature,
            response_mime_type="application/json",
            response_schema=schema,
        ),
    )
    if resp.parsed is not None:
        return resp.parsed  # type: ignore[return-value]
    return schema.model_validate_json(resp.text or "{}")


async def text(model: str, contents: list[types.Part | str] | str, system: str | None = None,
               temperature: float = 0.3) -> str:
    resp = await client().aio.models.generate_content(
        model=model, contents=contents,
        config=types.GenerateContentConfig(system_instruction=system, temperature=temperature),
    )
    return resp.text or ""
