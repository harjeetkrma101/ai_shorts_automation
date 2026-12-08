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
    """A single motion-graphics + narration beat in the Short."""

    scene_number: int
    narration: str = Field(..., description="Spoken voiceover line for this scene.")
    pexels_query: str = Field(
        default="",
        description="Optional short keyword tag for logging/search.",
    )
    card_type: str = Field(
        default="feature_pills",
        description="One of: hook_badge, feature_pills, workflow_nodes, code_card, stat_card.",
    )
    card_title: str = Field(
        default="AI Workflow",
        description="Short 2-5 word title displayed on the center UI card.",
    )
    card_items: list[str] = Field(
        default_factory=list,
        description="2-4 short labels, pills, code lines, or workflow nodes for the UI card.",
    )
    terminal_cmd: str = Field(
        default="ai-agent --run",
        description="Short CLI command shown in the persistent bottom terminal.",
    )
    accent: str = Field(
        default="cyan",
        description="Accent glow color: cyan, violet, emerald, or coral.",
    )
    duration_hint_sec: float = Field(
        default=6.0, description="Target duration in seconds (between 4 and 10)."
    )


class VideoScript(BaseModel):
    """Complete structured script and YouTube metadata."""

    title: str = Field(..., description="Catchy YouTube title under 70 chars with NO hashtags.")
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
        "1. Create 6 to 8 fast-paced scenes (12-20 spoken words per scene so visuals change every 3-5s). "
        "Scene 1 MUST be a scroll-stopping hook with card_type='hook_badge'.\n"
        "2. Keep narration punchy, conversational, and spoken aloud cleanly (no emojis, no markdown, no '[pause]').\n"
        "3. Total spoken words should be roughly 100-130 words.\n"
        "4. Vary card_type across consecutive scenes so no two adjacent scenes look the same:\n"
        "   - 'hook_badge' (scene 1), 'stat_card' (growth/impact metric), 'workflow_nodes' (connected steps), "
        "'code_card' (short code/CLI snippet), 'feature_pills' (key takeaways).\n"
        "   - card_title: 2-5 punchy words shown on the card header.\n"
        "   - card_items: 2-4 concise items (short pills, node steps, or 1-line code snippets).\n"
        "   - terminal_cmd: realistic 2-5 word CLI command for the bottom terminal (e.g. 'npx mcp-server@latest').\n"
        "   - accent: alternate between 'coral', 'cyan', 'emerald', and 'violet'.\n"
        "5. Title must be <= 70 characters, punchy, and human-readable with NO hashtags (do NOT include #Shorts in the title)."
    )

    script = generate_structured(prompt, VideoScript, temperature=0.6)
    logger.info(
        "Generated script '%s' with %d scenes.",
        script.title,
        len(script.scenes),
    )
    return script
