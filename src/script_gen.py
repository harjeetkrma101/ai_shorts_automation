"""Generate structured YouTube Shorts explainer scripts via Gemini."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from src.gemini_client import generate_structured
from src.history import load_history

logger = logging.getLogger(__name__)


class Scene(BaseModel):
    """A single visual + narration beat in the Short."""

    scene_number: int
    narration: str = Field(..., description="Spoken voiceover line for this scene.")
    pexels_query: str = Field(
        ...,
        description="2-4 word concrete visual search query for Pexels vertical stock video.",
    )
    duration_hint_sec: float = Field(
        default=6.0, description="Target duration in seconds (between 4 and 10)."
    )


class VideoScript(BaseModel):
    """Complete structured script and YouTube metadata."""

    title: str = Field(..., description="Catchy YouTube Shorts title under 70 chars with #Shorts.")
    description: str = Field(..., description="Concise YouTube description with relevant hashtags.")
    tags: list[str] = Field(..., description="5-10 relevant YouTube tags.")
    hook: str = Field(..., description="Opening 1-sentence hook (also spoken as Scene 1 or merged).")
    scenes: list[Scene] = Field(..., min_length=4, max_length=8)


def generate_script(selected_topic: dict[str, Any], history_path: Path) -> VideoScript:
    """Generate a scene-by-scene explainer script and Pexels queries via Gemini."""
    history = load_history(history_path)
    recent_titles = [h.get("title", "") for h in history[-20:] if h.get("title")]

    prompt = (
        "You are an expert YouTube Shorts scriptwriter for AI explainers.\n"
        "Write a tight, high-retention 40-55 second vertical video script.\n\n"
        f"Selected Topic: {selected_topic.get('topic')}\n"
        f"Explainer Angle: {selected_topic.get('angle')}\n"
        f"Why Trending: {selected_topic.get('why_trending')}\n"
        f"Recent Covered Titles (avoid repeating): {recent_titles}\n\n"
        "Requirements:\n"
        "1. Create 5 to 7 scenes. Scene 1 MUST be the punchy hook.\n"
        "2. Keep narration natural, conversational, and spoken aloud cleanly (no emojis, no markdown, no '[pause]').\n"
        "3. Total spoken words should be roughly 105-140 words.\n"
        "4. Each scene's pexels_query must be a simple 2-4 word visual phrase that returns real stock footage "
        "(e.g., 'person coding laptop', 'glowing server room', 'robotic arm lab', 'smartphone screen dark').\n"
        "5. Title must be <= 70 characters and include #Shorts."
    )

    script = generate_structured(prompt, VideoScript, temperature=0.6)
    logger.info(
        "Generated script '%s' with %d scenes.",
        script.title,
        len(script.scenes),
    )
    return script
