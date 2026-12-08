"""Main orchestrator for the automated daily AI YouTube Shorts pipeline."""

from __future__ import annotations

import argparse
import logging
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

from src.animated_shorts_gen import build_animated_short
from src.audio_gen import generate_audio_and_captions
from src.history import load_history, save_history
from src.script_gen import generate_script
from src.trend_finder import select_breakout_topic
from src.uploader import upload_video
from src.video_gen import build_video

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("ai_shorts_pipeline")


def run_pipeline(
    dry_run: bool = False,
    output_path: Path = Path("output.mp4"),
    engine: str = "animated-shorts",
) -> None:
    """Execute the end-to-end Shorts generation and upload pipeline."""
    load_dotenv()
    history_path = Path("history.json")

    logger.info("Starting AI Shorts pipeline (engine=%s, dry_run=%s)...", engine, dry_run)
    selected_topic = select_breakout_topic(history_path)

    if engine == "animated-shorts":
        script = build_animated_short(selected_topic, output_path)
        final_video = output_path
    else:
        script = generate_script(selected_topic, history_path)
        with tempfile.TemporaryDirectory(prefix="ai_shorts_") as tmp_dir:
            work_dir = Path(tmp_dir)
            audio_result = generate_audio_and_captions(script, work_dir)
            final_video = build_video(script, audio_result, output_path, work_dir)

    if dry_run:
        logger.info(
            "Dry run complete. Rendered %s without uploading or modifying history.json.",
            final_video,
        )
        return

    uploaded_id = upload_video(final_video, script)

    history = load_history(history_path)
    history.append(
        {
            "topic": selected_topic.get("topic"),
            "title": script.title,
            "source_video_ids": selected_topic.get("source_video_ids", []),
            "queries": selected_topic.get("queries_used", [])
            + [s.pexels_query for s in script.scenes],
            "uploaded_video_id": uploaded_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    )
    save_history(history_path, history)
    logger.info("Pipeline finished successfully (YouTube video ID: %s).", uploaded_id)


def main() -> None:
    parser = argparse.ArgumentParser(description="Automated daily AI YouTube Shorts pipeline.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Generate output.mp4 locally without uploading or updating history.json.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("output.mp4"),
        help="Destination path for the rendered MP4 (default: output.mp4).",
    )
    parser.add_argument(
        "--engine",
        choices=["animated-shorts", "classic"],
        default="animated-shorts",
        help="Video generation engine (default: animated-shorts).",
    )
    args = parser.parse_args()
    run_pipeline(dry_run=args.dry_run, output_path=args.output, engine=args.engine)


if __name__ == "__main__":
    main()
