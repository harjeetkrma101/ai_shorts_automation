"""Utilities for reading, writing, and deduplicating history.json."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def load_history(history_path: Path) -> list[dict[str, Any]]:
    """Load covered topic records from history.json."""
    if not history_path.exists():
        return []
    raw = history_path.read_text(encoding="utf-8").strip()
    if not raw:
        return []
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ValueError(f"{history_path} must contain a JSON array.")
    return data


def save_history(history_path: Path, entries: list[dict[str, Any]]) -> None:
    """Persist covered topic records to history.json."""
    history_path.parent.mkdir(parents=True, exist_ok=True)
    history_path.write_text(
        json.dumps(entries, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    logger.info("Updated %s (%d total entries).", history_path, len(entries))


def _normalize_tokens(text: str) -> set[str]:
    """Extract lowercase alphanumeric tokens (len >= 3) for fuzzy matching."""
    return {t for t in re.findall(r"[a-z0-9]+", text.lower()) if len(t) >= 3}


def is_topic_covered(
    candidate_title: str,
    candidate_video_ids: list[str] | None,
    history: list[dict[str, Any]],
) -> bool:
    """Return True if candidate overlaps significantly with any covered topic."""
    candidate_ids = set(candidate_video_ids or [])
    candidate_tokens = _normalize_tokens(candidate_title)

    for entry in history:
        past_ids = set(entry.get("source_video_ids", []))
        if candidate_ids and (candidate_ids & past_ids):
            return True

        past_text = f"{entry.get('topic', '')} {entry.get('title', '')}"
        past_tokens = _normalize_tokens(past_text)
        if not candidate_tokens or not past_tokens:
            continue

        overlap = len(candidate_tokens & past_tokens)
        similarity = overlap / min(len(candidate_tokens), len(past_tokens))
        if similarity >= 0.7:
            return True

    return False
