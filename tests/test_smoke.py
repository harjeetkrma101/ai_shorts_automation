"""Smoke tests for history deduplication and Reel-style motion-graphics rendering."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.audio_gen import AudioResult, _build_ass_from_words
from src.gemini_client import generate_structured
from src.history import is_topic_covered, load_history, save_history
from src.script_gen import Scene, VideoScript
from src.video_gen import build_video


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


def test_motion_graphics_and_ass_render_smoke(tmp_path: Path) -> None:
    """Verify dot-grid canvas, UI card types, persistent terminal, and upper-third ASS captions."""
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
            "sine=frequency=440:duration=6",
            "-c:a",
            "libmp3lame",
            str(narration_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    words = [
        ("Stop", 0.0, 0.4),
        ("coding", 0.4, 0.9),
        ("without", 0.9, 1.4),
        ("these", 1.4, 1.9),
        ("three", 1.9, 2.5),
        ("AI", 2.5, 3.0),
        ("agent", 3.0, 3.8),
        ("tools.", 3.8, 5.5),
    ]
    ass_path = work_dir / "captions.ass"
    _build_ass_from_words(words, ass_path)
    assert ass_path.exists()

    script = VideoScript(
        title="3 AI Agent Tools #Shorts",
        description="Smoke test description",
        tags=["ai", "shorts"],
        hook="Stop coding without these three AI agent tools.",
        scenes=[
            Scene(
                scene_number=1,
                narration="Stop coding without these three AI agent tools.",
                card_type="hook_badge",
                card_title="3 Must-Have AI Tools",
                card_items=["Context7 MCP", "Workflow Nodes", "Auto-Verify"],
                terminal_cmd="npx context7@latest init",
                accent="cyan",
            ),
            Scene(
                scene_number=2,
                narration="First, wire up live docs.",
                card_type="workflow_nodes",
                card_title="Live Docs Pipeline",
                card_items=["Fetch latest API", "Inject context", "Zero hallucinations"],
                terminal_cmd="mcp connect upstash/context7",
                accent="emerald",
            ),
            Scene(
                scene_number=3,
                narration="Then run automated checks.",
                card_type="code_card",
                card_title="Agent Verification",
                card_items=["agent = Runner(tools)", "res = agent.verify()", "assert res.passed"],
                terminal_cmd="pytest -q --verify",
                accent="violet",
            ),
            Scene(
                scene_number=4,
                narration="Subscribe for daily AI workflows.",
                card_type="stat_card",
                card_title="3x Faster Shipping",
                card_items=["Zero manual boilerplate", "Daily automated drops"],
                terminal_cmd="git push origin main",
                accent="coral",
            ),
        ],
    )

    audio_result = AudioResult(
        narration_path=narration_path,
        ass_path=ass_path,
        scene_durations=[1.5, 1.5, 1.5, 1.5],
        total_duration=6.0,
    )

    output_mp4 = tmp_path / "output.mp4"
    rendered = build_video(script, audio_result, output_mp4, work_dir)
    assert rendered.exists()
    assert rendered.stat().st_size > 20_000


def test_multi_provider_failover_structured_json(monkeypatch) -> None:
    monkeypatch.delenv("FREELLMAPI_API_KEY", raising=False)
    monkeypatch.delenv("FREELLMAPI_BASE_URL", raising=False)
    monkeypatch.setenv("GROQ_API_KEY", "groq-test-key")
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test-key")

    fail_resp = MagicMock()
    fail_resp.raise_for_status.side_effect = RuntimeError("429 Too Many Requests")

    ok_resp = MagicMock()
    ok_resp.raise_for_status.return_value = None
    ok_resp.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": '```json\n{"scene_number": 1, "narration": "Hello AI", "card_title": "Test", "card_items": ["One"], "terminal_cmd": "run", "accent": "coral"}\n```'
                }
            }
        ]
    }

    with patch("src.gemini_client.requests.post", side_effect=[fail_resp, fail_resp, ok_resp]) as post_mock:
        scene = generate_structured("test prompt", Scene)
        assert scene.narration == "Hello AI"
        assert post_mock.call_count == 3
        assert "openrouter.ai" in post_mock.call_args.args[0]
