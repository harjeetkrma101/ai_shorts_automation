"""Smoke tests for history deduplication and local audio/caption/ffmpeg rendering."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.audio_gen import AudioResult, _build_ass_from_words
from src.history import is_topic_covered, load_history, save_history
from src.video_gen import _generate_procedural_clip, _search_coverr_video, assemble_video_from_clips


def test_history_deduplication(tmp_path: Path) -> None:
    history_file = tmp_path / "history.json"
    assert load_history(history_file) == []

    entries = [
        {
            "topic": "OpenClaw AI Agent Framework",
            "title": "How OpenClaw Automates Your Browser #Shorts",
            "source_video_ids": ["abc123"],
            "queries": ["AI agent"],
        }
    ]
    save_history(history_file, entries)
    loaded = load_history(history_file)
    assert len(loaded) == 1

    assert is_topic_covered("Unrelated Title", ["abc123"], loaded) is True
    assert is_topic_covered("OpenClaw AI Agent Framework", [], loaded) is True
    assert is_topic_covered("New Quantum Chip Breakthrough", ["xyz999"], loaded) is False


def test_ass_captions_and_ffmpeg_render_smoke(tmp_path: Path) -> None:
    """Verify 1080x1920 clip normalization, concat, audio mux, and ASS subtitle burn-in."""
    work_dir = tmp_path / "work"
    work_dir.mkdir(parents=True, exist_ok=True)

    narration_path = work_dir / "narration.mp3"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=4",
            "-c:a",
            "libmp3lame",
            str(narration_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    words = [
        ("AI", 0.0, 0.5),
        ("agents", 0.5, 1.0),
        ("are", 1.0, 1.4),
        ("changing", 1.4, 2.0),
        ("software", 2.0, 2.7),
        ("forever.", 2.7, 3.8),
    ]
    ass_path = work_dir / "captions.ass"
    _build_ass_from_words(words, ass_path)
    assert ass_path.exists()

    scene_durations = [2.0, 2.0]
    audio_result = AudioResult(
        narration_path=narration_path,
        ass_path=ass_path,
        scene_durations=scene_durations,
        total_duration=4.0,
    )

    norm_clips: list[Path] = []
    for idx, dur in enumerate(scene_durations, start=1):
        norm = work_dir / f"norm_{idx}.mp4"
        _generate_procedural_clip(norm, dur, idx)
        norm_clips.append(norm)

    output_mp4 = tmp_path / "output.mp4"
    rendered = assemble_video_from_clips(norm_clips, audio_result, output_mp4, work_dir)
    assert rendered.exists()
    assert rendered.stat().st_size > 10_000


def test_coverr_search_prefers_free_vertical() -> None:
    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "hits": [
            {
                "id": "prem",
                "is_premium": True,
                "aspect_ratio": "9:16",
                "urls": {"mp4": "https://example.com/premium.mp4"},
            },
            {
                "id": "landscape",
                "is_premium": False,
                "aspect_ratio": "16:9",
                "urls": {"mp4": "https://example.com/landscape.mp4"},
            },
            {
                "id": "vertical",
                "is_premium": False,
                "aspect_ratio": "9:16",
                "urls": {"mp4": "https://example.com/vertical.mp4"},
            },
        ]
    }
    mock_resp.raise_for_status.return_value = None

    with patch("src.video_gen.requests.get", return_value=mock_resp):
        url = _search_coverr_video("ai technology", "test-key", set())
        assert url == "https://example.com/vertical.mp4"
