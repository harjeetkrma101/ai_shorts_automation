"""Shared Gemini client helper with retry and fallback models for transient 503/429 spikes."""

from __future__ import annotations

import logging
import os
import time
from typing import TypeVar

from google import genai
from google.genai import errors, types
from pydantic import BaseModel

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3-flash-preview",
]


def generate_structured(
    prompt: str,
    schema: type[T],
    temperature: float = 0.5,
) -> T:
    """Call Gemini with structured JSON output, retrying on 503/429 and falling back across models."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is required.")

    primary_model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
    models_to_try = [primary_model] + [m for m in FALLBACK_MODELS if m != primary_model]

    client = genai.Client(api_key=api_key)
    last_exc: Exception | None = None

    for model_name in models_to_try:
        for attempt in range(3):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=schema,
                        temperature=temperature,
                    ),
                )
                return schema.model_validate_json(response.text)
            except (errors.ServerError, errors.ClientError) as exc:
                last_exc = exc
                status = getattr(exc, "code", None)
                logger.warning(
                    "Gemini call failed (model=%s, attempt=%d, status=%s): %s",
                    model_name,
                    attempt + 1,
                    status,
                    exc,
                )
                # Don't waste retries on 404 model-not-found; jump to next fallback model
                if status == 404:
                    break
                time.sleep(2 ** (attempt + 1))

    raise RuntimeError(f"All Gemini models failed: {last_exc}") from last_exc
