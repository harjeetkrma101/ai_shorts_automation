"""Generate scene audio via edge-tts and word-level .ass captions via faster-whisper."""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import edge_tts
from faster_whisper import WhisperModel

from src.script_gen import VideoScript

logger = logging.getLogger(__name__)


@dataclass
class AudioResult:
    """Outputs produced by the audio and caption stage."""

    narration_path: Path
    ass_path: Path
    scene_durations: list[float]
    total_duration: float


def _probe_duration(media_path: Path) -> float:
    """Return media duration in seconds using ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(media_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(result.stdout.strip())


FALLBACK_VOICES = [
    "en-US-ChristopherNeural",
    "en-US-AriaNeural",
    "en-US-GuyNeural",
]


async def _synthesize_scene(text: str, voice: str, out_path: Path) -> None:
    """Synthesize a single narration line with edge-tts, retrying with fallback voices."""
    candidates = [voice] + [v for v in FALLBACK_VOICES if v != voice]
    last_exc: Exception | None = None
    for candidate_voice in candidates:
        for attempt in range(2):
            try:
                communicate = edge_tts.Communicate(text=text, voice=candidate_voice)
                await communicate.save(str(out_path))
                return
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "edge-tts failed (voice=%s, attempt=%d): %s",
                    candidate_voice,
                    attempt + 1,
                    exc,
                )
                await asyncio.sleep(1.0 * (attempt + 1))
    raise RuntimeError(f"edge-tts failed for all voices: {last_exc}") from last_exc


def _format_ass_time(seconds: float) -> str:
    """Format seconds as H:MM:SS.cs for ASS subtitles."""
    seconds = max(0.0, seconds)
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    centis = int(round((seconds - int(seconds)) * 100))
    if centis >= 100:
        centis = 99
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def _escape_ass_text(text: str) -> str:
    """Escape ASS control braces."""
    return text.replace("{", r"\{").replace("}", r"\}")


def _build_ass_from_words(
    words: list[tuple[str, float, float]],
    ass_path: Path,
    chunk_size: int = 2,
) -> None:
    """Write a 1080x1920 ASS subtitle file in upper-third editorial style (terracotta active, charcoal inactive)."""
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,78,&H003B291E,&H002555D9,&H00F5F2EA,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,8,80,80,210,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []

    for i in range(0, len(words), chunk_size):
        chunk = words[i : i + chunk_size]
        for active_idx, (_, w_start, w_end) in enumerate(chunk):
            if w_end <= w_start:
                w_end = w_start + 0.12
            if active_idx + 1 < len(chunk):
                next_start = chunk[active_idx + 1][1]
                event_end = max(w_end, next_start)
            else:
                event_end = w_end

            parts: list[str] = []
            for j, (w_text, _, _) in enumerate(chunk):
                safe = _escape_ass_text(w_text)
                if j == active_idx:
                    parts.append(r"{\c&H002555D9&}" + safe + r"{\c&H003B291E&}")
                else:
                    parts.append(r"{\c&H003B291E&}" + safe)

            line_text = r"{\fad(70,40)}" + " ".join(parts)
            events.append(
                f"Dialogue: 0,{_format_ass_time(w_start)},{_format_ass_time(event_end)},Default,,0,0,0,,{line_text}"
            )

    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")


def generate_audio_and_captions(
    script: VideoScript,
    work_dir: Path,
    voice: str | None = None,
    whisper_model_size: str | None = None,
) -> AudioResult:
    """Synthesize scene audio via edge-tts and word-level .ass captions via faster-whisper."""
    work_dir.mkdir(parents=True, exist_ok=True)
    voice = voice or os.getenv("EDGE_TTS_VOICE", "en-US-ChristopherNeural").strip()
    whisper_model_size = whisper_model_size or os.getenv("WHISPER_MODEL_SIZE", "base").strip()

    scene_audio_paths: list[Path] = []
    scene_durations: list[float] = []

    async def _run_all() -> None:
        for idx, scene in enumerate(script.scenes, start=1):
            out_path = work_dir / f"scene_{idx:02d}.mp3"
            await _synthesize_scene(scene.narration.strip(), voice, out_path)
            scene_audio_paths.append(out_path)

    asyncio.run(_run_all())

    for path in scene_audio_paths:
        dur = _probe_duration(path)
        scene_durations.append(dur)

    concat_list = work_dir / "audio_concat.txt"
    concat_list.write_text(
        "\n".join(f"file '{p.name}'" for p in scene_audio_paths) + "\n",
        encoding="utf-8",
    )

    narration_path = work_dir / "narration.mp3"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            concat_list.name,
            "-c:a",
            "libmp3lame",
            "-q:a",
            "2",
            narration_path.name,
        ],
        cwd=work_dir,
        check=True,
        capture_output=True,
        text=True,
    )

    total_duration = _probe_duration(narration_path)
    logger.info("Generated narration audio (%.2fs across %d scenes).", total_duration, len(scene_durations))

    model = WhisperModel(whisper_model_size, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(
        str(narration_path),
        word_timestamps=True,
        vad_filter=True,
    )

    words: list[tuple[str, float, float]] = []
    for seg in segments:
        if not seg.words:
            continue
        for w in seg.words:
            token = w.word.strip()
            if token:
                words.append((token, float(w.start), float(w.end)))

    if not words:
        logger.warning("faster-whisper returned no word timestamps; falling back to scene timings.")
        cursor = 0.0
        for scene, dur in zip(script.scenes, scene_durations):
            words.append((scene.narration.strip(), cursor, cursor + dur))
            cursor += dur

    ass_path = work_dir / "captions.ass"
    _build_ass_from_words(words, ass_path)
    logger.info("Generated word-level ASS captions at %s (%d words).", ass_path, len(words))

    return AudioResult(
        narration_path=narration_path,
        ass_path=ass_path,
        scene_durations=scene_durations,
        total_duration=total_duration,
    )
