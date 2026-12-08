"""Discover 3-month breakout AI topics from YouTube Data API v3 and YouTube Trends."""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types
from googleapiclient.discovery import build
from pydantic import BaseModel, Field

from src.history import is_topic_covered, load_history

logger = logging.getLogger(__name__)

AI_SEED_QUERIES = [
    "new AI tool",
    "AI agent",
    "AI breakthrough",
    "open source AI model",
    "AI automation workflow",
]


class SelectedTopic(BaseModel):
    """Structured output for the winning breakout AI topic."""

    topic: str = Field(..., description="Short, specific AI topic name.")
    angle: str = Field(..., description="Clear, engaging 1-sentence Shorts explainer angle.")
    why_trending: str = Field(..., description="Why this topic is breaking out right now.")
    source_video_ids: list[str] = Field(
        default_factory=list,
        description="YouTube video IDs that inspired this selection.",
    )
    queries_used: list[str] = Field(
        default_factory=list,
        description="Search queries or trend terms associated with this topic.",
    )


def _build_youtube_client():
    """Build YouTube Data API v3 client using API key or OAuth2 credentials."""
    api_key = os.getenv("YOUTUBE_API_KEY", "").strip()
    if api_key:
        return build("youtube", "v3", developerKey=api_key, cache_discovery=False)

    client_id = os.getenv("YOUTUBE_CLIENT_ID", "").strip()
    client_secret = os.getenv("YOUTUBE_CLIENT_SECRET", "").strip()
    refresh_token = os.getenv("YOUTUBE_REFRESH_TOKEN", "").strip()
    if client_id and client_secret and refresh_token:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        creds = Credentials(
            token=None,
            refresh_token=refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=client_id,
            client_secret=client_secret,
        )
        creds.refresh(Request())
        return build("youtube", "v3", credentials=creds, cache_discovery=False)

    raise RuntimeError(
        "Missing YouTube credentials: set YOUTUBE_API_KEY (recommended) or "
        "YOUTUBE_CLIENT_ID/YOUTUBE_CLIENT_SECRET/YOUTUBE_REFRESH_TOKEN."
    )


def fetch_youtube_breakout_videos(
    days: int = 90,
    max_per_query: int = 8,
) -> list[dict[str, Any]]:
    """Fetch recent AI videos and rank them by breakout velocity."""
    youtube = _build_youtube_client()
    now = datetime.now(timezone.utc)
    published_after = (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")

    video_query_map: dict[str, str] = {}
    for query in AI_SEED_QUERIES:
        try:
            resp = (
                youtube.search()
                .list(
                    part="snippet",
                    q=query,
                    type="video",
                    order="viewCount",
                    publishedAfter=published_after,
                    maxResults=max_per_query,
                    relevanceLanguage="en",
                )
                .execute()
            )
            for item in resp.get("items", []):
                vid = item.get("id", {}).get("videoId")
                if vid and vid not in video_query_map:
                    video_query_map[vid] = query
        except Exception as exc:
            logger.warning("YouTube search failed for query '%s': %s", query, exc)

    if not video_query_map:
        return []

    video_ids = list(video_query_map.keys())
    videos_data: list[dict[str, Any]] = []
    channel_ids: set[str] = set()

    for idx in range(0, len(video_ids), 50):
        batch = video_ids[idx : idx + 50]
        resp = (
            youtube.videos()
            .list(part="snippet,statistics", id=",".join(batch))
            .execute()
        )
        for item in resp.get("items", []):
            videos_data.append(item)
            cid = item.get("snippet", {}).get("channelId")
            if cid:
                channel_ids.add(cid)

    channel_subs: dict[str, int] = {}
    channel_id_list = list(channel_ids)
    for idx in range(0, len(channel_id_list), 50):
        batch = channel_id_list[idx : idx + 50]
        resp = (
            youtube.channels()
            .list(part="statistics", id=",".join(batch))
            .execute()
        )
        for item in resp.get("items", []):
            subs = int(item.get("statistics", {}).get("subscriberCount", 0) or 0)
            channel_subs[item["id"]] = subs

    candidates: list[dict[str, Any]] = []
    for item in videos_data:
        vid = item["id"]
        snippet = item.get("snippet", {})
        stats = item.get("statistics", {})
        views = int(stats.get("viewCount", 0) or 0)
        if views < 1000:
            continue

        published_raw = snippet.get("publishedAt", "")
        try:
            published_dt = datetime.fromisoformat(published_raw.replace("Z", "+00:00"))
        except ValueError:
            published_dt = now - timedelta(days=30)

        age_days = max((now - published_dt).total_seconds() / 86400.0, 1.0)
        views_per_day = views / age_days
        subs = channel_subs.get(snippet.get("channelId", ""), 0)
        effective_subs = max(subs, 1000)
        view_to_sub_ratio = views / effective_subs
        breakout_score = views_per_day * (1.0 + min(view_to_sub_ratio, 20.0))

        candidates.append(
            {
                "video_id": vid,
                "title": snippet.get("title", ""),
                "description": (snippet.get("description", "") or "")[:240],
                "channel_title": snippet.get("channelTitle", ""),
                "query": video_query_map.get(vid, ""),
                "views": views,
                "subscribers": subs,
                "views_per_day": round(views_per_day, 1),
                "view_to_sub_ratio": round(view_to_sub_ratio, 2),
                "breakout_score": round(breakout_score, 1),
                "published_at": published_raw,
            }
        )

    candidates.sort(key=lambda x: x["breakout_score"], reverse=True)
    logger.info("Found %d YouTube breakout video candidates.", len(candidates))
    return candidates


def fetch_pytrends_rising_ai(timeframe: str = "today 3-m") -> list[dict[str, Any]]:
    """Fetch rising YouTube search queries for AI via pytrends (best-effort)."""
    try:
        from pytrends.request import TrendReq

        pytrends = TrendReq(hl="en-US", tz=0, timeout=(10, 25))
        pytrends.build_payload(
            kw_list=["AI", "AI agent", "AI tool"],
            cat=0,
            timeframe=timeframe,
            geo="",
            gprop="youtube",
        )
        related = pytrends.related_queries()
        rising_terms: list[dict[str, Any]] = []
        seen: set[str] = set()
        for kw, tables in related.items():
            rising_df = tables.get("rising") if isinstance(tables, dict) else None
            if rising_df is None or rising_df.empty:
                continue
            for _, row in rising_df.head(8).iterrows():
                term = str(row.get("query", "")).strip()
                if term and term.lower() not in seen:
                    seen.add(term.lower())
                    rising_terms.append(
                        {"query": term, "seed": kw, "value": str(row.get("value", ""))}
                    )
        logger.info("Fetched %d rising YouTube Trends AI terms.", len(rising_terms))
        return rising_terms
    except Exception as exc:
        logger.warning("pytrends YouTube Trends lookup skipped: %s", exc)
        return []


def select_breakout_topic(history_path: Path) -> dict[str, Any]:
    """Select the highest-potential uncovered breakout AI topic using Gemini."""
    history = load_history(history_path)
    yt_candidates = fetch_youtube_breakout_videos(days=90)
    trend_terms = fetch_pytrends_rising_ai(timeframe="today 3-m")

    filtered_videos = [
        c
        for c in yt_candidates
        if not is_topic_covered(c["title"], [c["video_id"]], history)
    ][:20]

    filtered_trends = [
        t
        for t in trend_terms
        if not is_topic_covered(t["query"], [], history)
    ][:15]

    if not filtered_videos and not filtered_trends:
        raise RuntimeError(
            "No uncovered breakout AI candidates found from YouTube or Google Trends."
        )

    covered_topics = [
        entry.get("topic") or entry.get("title", "")
        for entry in history[-30:]
        if entry.get("topic") or entry.get("title")
    ]

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is required.")
    model_name = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()

    prompt = (
        "You are an AI YouTube Shorts strategist.\n"
        "Select the SINGLE highest-potential breakout AI topic from the last 3 months "
        "to turn into a crisp 45-second vertical explainer Short.\n\n"
        f"Already covered topics (DO NOT repeat or closely overlap):\n{covered_topics}\n\n"
        f"Top YouTube breakout video candidates (ranked by velocity):\n{filtered_videos}\n\n"
        f"Rising YouTube search terms (3-month window):\n{filtered_trends}\n\n"
        "Pick one specific, genuinely interesting AI topic (a tool, model, agent pattern, "
        "or breakthrough) that a general tech audience will immediately understand and want to watch. "
        "Include the matching source_video_ids and queries_used from the candidates."
    )

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model_name,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=SelectedTopic,
            temperature=0.4,
        ),
    )

    selected = SelectedTopic.model_validate_json(response.text)
    logger.info("Selected breakout topic: %s", selected.topic)
    return selected.model_dump()
