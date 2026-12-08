"""Shared LLM client helper supporting FreeLLMAPI (OpenAI-compatible) and Gemini with retries."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import TypeVar

import requests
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


def _extract_json_text(raw: str) -> str:
    """Strip markdown code fences if an OpenAI-compatible model wraps JSON."""
    text = raw.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if fence_match:
        return fence_match.group(1).strip()
    return text


def _call_freellmapi(
    prompt: str,
    schema: type[T],
    temperature: float,
    api_key: str,
) -> T:
    """Call FreeLLMAPI's OpenAI-compatible /v1/chat/completions endpoint."""
    base_url = os.getenv("FREELLMAPI_BASE_URL", "http://localhost:3001/v1").strip().rstrip("/")
    model = os.getenv("FREELLMAPI_MODEL", "auto").strip() or "auto"
    schema_json = json.dumps(schema.model_json_schema(), indent=2)

    system_msg = (
        "You must respond with ONLY valid JSON (no markdown, no explanation) "
        f"matching this JSON schema:\n{schema_json}"
    )

    payload = {
        "model": model,
        "temperature": temperature,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_msg},
            {"role": "user", "content": prompt},
        ],
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            resp = requests.post(
                f"{base_url}/chat/completions",
                headers=headers,
                json=payload,
                timeout=60,
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            return schema.model_validate_json(_extract_json_text(content))
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "FreeLLMAPI call failed (base_url=%s, model=%s, attempt=%d): %s",
                base_url,
                model,
                attempt + 1,
                exc,
            )
            time.sleep(2 ** (attempt + 1))

    raise RuntimeError(f"FreeLLMAPI failed after 3 attempts: {last_exc}") from last_exc


def generate_structured(
    prompt: str,
    schema: type[T],
    temperature: float = 0.5,
) -> T:
    """Call FreeLLMAPI (if FREELLMAPI_API_KEY is set) or Gemini with structured JSON output."""
    freellm_key = os.getenv("FREELLMAPI_API_KEY", "").strip()
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()

    if freellm_key:
        try:
            return _call_freellmapi(prompt, schema, temperature, freellm_key)
        except Exception as exc:
            if not gemini_key:
                raise
            logger.warning("FreeLLMAPI failed (%s); falling back to Gemini.", exc)

    if not gemini_key:
        raise RuntimeError("Set FREELLMAPI_API_KEY or GEMINI_API_KEY.")

    primary_model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
    models_to_try = [primary_model] + [m for m in FALLBACK_MODELS if m != primary_model]

    client = genai.Client(api_key=gemini_key)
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
                if status == 404:
                    break
                time.sleep(2 ** (attempt + 1))

    raise RuntimeError(f"All Gemini models failed: {last_exc}") from last_exc
