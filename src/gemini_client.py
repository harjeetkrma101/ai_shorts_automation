"""Shared LLM client with automatic failover across free cloud providers (Groq, Cerebras, OpenRouter, Gemini, FreeLLMAPI)."""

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


def _build_provider_list() -> list[dict[str, str]]:
    """Build ordered list of configured OpenAI-compatible LLM providers."""
    providers: list[dict[str, str]] = []

    freellm_key = os.getenv("FREELLMAPI_API_KEY", "").strip()
    freellm_url = os.getenv("FREELLMAPI_BASE_URL", "").strip().rstrip("/")
    if freellm_key and freellm_url:
        providers.append(
            {
                "name": "freellmapi",
                "url": f"{freellm_url}/chat/completions",
                "key": freellm_key,
                "model": os.getenv("FREELLMAPI_MODEL", "auto").strip() or "auto",
            }
        )

    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if groq_key:
        providers.append(
            {
                "name": "groq",
                "url": "https://api.groq.com/openai/v1/chat/completions",
                "key": groq_key,
                "model": os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip(),
            }
        )

    cerebras_key = os.getenv("CEREBRAS_API_KEY", "").strip()
    if cerebras_key:
        providers.append(
            {
                "name": "cerebras",
                "url": "https://api.cerebras.ai/v1/chat/completions",
                "key": cerebras_key,
                "model": os.getenv("CEREBRAS_MODEL", "llama-3.3-70b").strip(),
            }
        )

    openrouter_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if openrouter_key:
        providers.append(
            {
                "name": "openrouter",
                "url": "https://openrouter.ai/api/v1/chat/completions",
                "key": openrouter_key,
                "model": os.getenv("OPENROUTER_MODEL", "openrouter/free").strip(),
            }
        )

    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if gemini_key:
        providers.append(
            {
                "name": "gemini",
                "url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
                "key": gemini_key,
                "model": os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
            }
        )

    github_token = os.getenv("GITHUB_TOKEN", "").strip()
    if github_token:
        providers.append(
            {
                "name": "github-models",
                "url": "https://models.github.ai/inference/chat/completions",
                "key": github_token,
                "model": os.getenv("GITHUB_MODEL", "openai/gpt-4o-mini").strip(),
            }
        )

    return providers


def generate_structured(
    prompt: str,
    schema: type[T],
    temperature: float = 0.5,
) -> T:
    """Call configured LLM providers with structured JSON output and automatic failover."""
    providers = _build_provider_list()
    if not providers:
        raise RuntimeError(
            "No LLM provider configured. Set at least one of: "
            "GITHUB_TOKEN (automatic in GitHub Actions), GROQ_API_KEY, "
            "CEREBRAS_API_KEY, OPENROUTER_API_KEY, GEMINI_API_KEY, "
            "or FREELLMAPI_API_KEY + FREELLMAPI_BASE_URL."
        )

    schema_json = json.dumps(schema.model_json_schema(), indent=2)
    system_msg = (
        "You must respond with ONLY valid JSON (no markdown, no explanation) "
        f"matching this JSON schema:\n{schema_json}"
    )

    last_exc: Exception | None = None
    for provider in providers:
        payload: dict[str, object] = {
            "model": provider["model"],
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system_msg},
                {"role": "user", "content": prompt},
            ],
        }
        if provider["name"] != "github-models":
            payload["response_format"] = {"type": "json_object"}

        headers = {
            "Authorization": f"Bearer {provider['key']}",
            "Content-Type": "application/json",
        }
        if provider["name"] == "github-models":
            headers["Accept"] = "application/vnd.github+json"
            headers["X-GitHub-Api-Version"] = "2022-11-28"

        for attempt in range(2):
            try:
                resp = requests.post(
                    provider["url"],
                    headers=headers,
                    json=payload,
                    timeout=60,
                )
                resp.raise_for_status()
                if not resp.text.strip():
                    raise ValueError(f"Empty response body (HTTP {resp.status_code})")
                try:
                    data = resp.json()
                except ValueError as json_err:
                    raise ValueError(
                        f"Non-JSON response (HTTP {resp.status_code}): {resp.text[:200]}"
                    ) from json_err
                content = data["choices"][0]["message"]["content"]
                result = schema.model_validate_json(_extract_json_text(content))
                logger.info("LLM response succeeded via %s (%s).", provider["name"], provider["model"])
                return result
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "Provider %s (%s) failed on attempt %d: %s",
                    provider["name"],
                    provider["model"],
                    attempt + 1,
                    exc,
                )
                time.sleep(2)

    raise RuntimeError(f"All configured LLM providers failed: {last_exc}") from last_exc
