"""Shared LLM client helper using FreeLLMAPI's OpenAI-compatible unified gateway."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import TypeVar

import requests
from pydantic import BaseModel

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


def _extract_json_text(raw: str) -> str:
    """Strip markdown code fences if a model wraps JSON output."""
    text = raw.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if fence_match:
        return fence_match.group(1).strip()
    return text


def generate_structured(
    prompt: str,
    schema: type[T],
    temperature: float = 0.5,
) -> T:
    """Call FreeLLMAPI's /v1/chat/completions endpoint and validate structured JSON output."""
    api_key = os.getenv("FREELLMAPI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("FREELLMAPI_API_KEY is required.")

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
