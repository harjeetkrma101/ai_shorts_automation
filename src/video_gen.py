"""Fetch Pexels vertical clips and assemble 1080x1920 Short with burned-in ASS captions via ffmpeg."""

from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path
from typing import Any

import requests

from src.audio_gen import AudioResult
from src.script_gen import VideoScript

logger = logging.getLogger(__name__)

FALLBACK_QUERIES = [
    "technology abstract",
    "computer screen code",
    "futuristic neon",
]

SCENE_PALETTES = [
    ("0x0b0f19", "0x1e1b4b", "0x0f172a", "0x164e63"),
    ("0x090d16", "0x311042", "0x0f172a", "0x1d4ed8"),
    ("0x0a0f1c", "0x064e3b", "0x111827", "0x0e7490"),
    ("0x0f0a1e", "0x4c1d95", "0x0b1120", "0x2563eb"),
]


def _pick_best_pexels_file(video_files: list[dict[str, Any]]) -> str | None:
    """Select the best MP4 stream URL for 1080x1920 vertical rendering."""
    mp4s = [f for f in video_files if f.get("file_type") == "video/mp4" and f.get("link")]
    if not mp4s:
        return None

    def _score(f: dict[str, Any]) -> tuple[int, int]:
        w = int(f.get("width") or 0)
        h = int(f.get("height") or 0)
        is_portrait = 1 if h >= w else 0
        # Prefer >= 720px wide without huge 4K downloads
        in_sweet_spot = 1 if 720 <= max(w, h) <= 1920 else 0
        return (is_portrait, in_sweet_spot * min(h, 1920))

    mp4s.sort(key=_score, reverse=True)
    return mp4s[0]["link"]


def _search_coverr_video(query: str, api_key: str, used_urls: set[str]) -> str | None:
    """Search Coverr for a free stock video matching query."""
    headers = {"Authorization": f"Bearer {api_key}"}
    params = {
        "query": query,
        "urls": "true",
        "page_size": 10,
    }
    try:
        resp = requests.get(
            "https://api.coverr.co/videos",
            headers=headers,
            params=params,
            timeout=20,
        )
        resp.raise_for_status()
    except Exception as exc:
        logger.warning("Coverr search failed for '%s': %s", query, exc)
        return None

    hits = resp.json().get("hits", [])
    # Prefer vertical (9:16) non-premium clips first, then any non-premium clip
    free_hits = [h for h in hits if not h.get("is_premium", False)]
    free_hits.sort(key=lambda h: 1 if h.get("aspect_ratio") == "9:16" else 0, reverse=True)

    for hit in free_hits:
        urls = hit.get("urls") or {}
        url = urls.get("mp4") or urls.get("mp4_download") or urls.get("mp4_preview")
        if url and url not in used_urls:
            used_urls.add(url)
            return url
    return None


def _search_pexels_video(query: str, api_key: str, used_urls: set[str]) -> str | None:
    """Search Pexels for a portrait stock video matching query."""
    headers = {"Authorization": api_key}
    params = {
        "query": query,
        "orientation": "portrait",
        "size": "medium",
        "per_page": 8,
    }
    resp = requests.get(
        "https://api.pexels.com/videos/search",
        headers=headers,
        params=params,
        timeout=20,
    )
    resp.raise_for_status()
    videos = resp.json().get("videos", [])
    for vid in videos:
        url = _pick_best_pexels_file(vid.get("video_files", []))
        if url and url not in used_urls:
            used_urls.add(url)
            return url
    return None


def _download_file(url: str, dest: Path) -> None:
    """Stream-download a video file to disk to keep RAM usage low."""
    with requests.get(url, stream=True, timeout=60) as resp:
        resp.raise_for_status()
        with dest.open("wb") as fh:
            for chunk in resp.iter_content(chunk_size=1024 * 256):
                if chunk:
                    fh.write(chunk)


def _normalize_clip(raw_clip: Path, out_clip: Path, duration: float) -> None:
    """Loop/trim and scale/crop a clip to 1080x1920 30fps without audio."""
    cmd = [
        "ffmpeg",
        "-y",
        "-stream_loop",
        "-1",
        "-i",
        str(raw_clip),
        "-t",
        f"{duration:.3f}",
        "-an",
        "-vf",
        "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,setsar=1",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        str(out_clip),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)


def assemble_video_from_clips(
    clip_paths: list[Path],
    audio_result: AudioResult,
    output_path: Path,
    work_dir: Path,
) -> Path:
    """Concatenate normalized clips, mux audio, and burn in .ass captions via ffmpeg."""
    concat_file = work_dir / "video_concat.txt"
    concat_file.write_text(
        "\n".join(f"file '{p.name}'" for p in clip_paths) + "\n",
        encoding="utf-8",
    )

    silent_concat = work_dir / "silent_concat.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            concat_file.name,
            "-c",
            "copy",
            silent_concat.name,
        ],
        cwd=work_dir,
        check=True,
        capture_output=True,
        text=True,
    )

    output_path = output_path.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Run with cwd=work_dir so ass=<filename> avoids Windows drive-letter colon escaping
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            silent_concat.name,
            "-i",
            audio_result.narration_path.name,
            "-vf",
            f"ass={audio_result.ass_path.name}",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "22",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(output_path),
        ],
        cwd=work_dir,
        check=True,
        capture_output=True,
        text=True,
    )
    logger.info("Rendered final video to %s", output_path)
    return output_path


def _generate_procedural_clip(out_clip: Path, duration: float, scene_idx: int) -> None:
    """Generate an animated dark-tech 1080x1920 background clip via ffmpeg (no API key needed)."""
    c0, c1, c2, c3 = SCENE_PALETTES[(scene_idx - 1) % len(SCENE_PALETTES)]
    grad_src = (
        f"gradients=s=540x960:r=30:d={duration:.3f}:speed=0.05:"
        f"c0={c0}:c1={c1}:c2={c2}:c3={c3}"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        grad_src,
        "-t",
        f"{duration:.3f}",
        "-an",
        "-vf",
        "scale=1080:1920:flags=bilinear,drawgrid=w=120:h=120:t=1:c=white@0.05,setsar=1",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        str(out_clip),
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True)
    except subprocess.CalledProcessError:
        # Fallback for older FFmpeg builds without the gradients filter
        fallback_cmd = [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=c={c0}:s=1080x1920:r=30:d={duration:.3f}",
            "-t",
            f"{duration:.3f}",
            "-an",
            "-vf",
            "drawgrid=w=120:h=120:t=1:c=white@0.06,setsar=1",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            str(out_clip),
        ]
        subprocess.run(fallback_cmd, check=True, capture_output=True, text=True)


def build_video(
    script: VideoScript,
    audio_result: AudioResult,
    output_path: Path,
    work_dir: Path,
) -> Path:
    """Fetch Coverr/Pexels clips (or generate procedural backgrounds) and render final MP4."""
    coverr_key = os.getenv("COVERR_API_KEY", "").strip()
    pexels_key = os.getenv("PEXELS_API_KEY", "").strip()
    if not (coverr_key or pexels_key):
        logger.info("No COVERR_API_KEY or PEXELS_API_KEY set; using procedural animated FFmpeg backgrounds.")

    work_dir.mkdir(parents=True, exist_ok=True)
    used_urls: set[str] = set()
    normalized_clips: list[Path] = []

    for idx, (scene, duration) in enumerate(
        zip(script.scenes, audio_result.scene_durations), start=1
    ):
        norm_clip = work_dir / f"norm_scene_{idx:02d}.mp4"
        url = None

        for q in [scene.pexels_query, *FALLBACK_QUERIES]:
            if coverr_key and not url:
                url = _search_coverr_video(q, coverr_key, used_urls)
            if pexels_key and not url:
                url = _search_pexels_video(q, pexels_key, used_urls)
            if url:
                break

        if url:
            raw_clip = work_dir / f"raw_scene_{idx:02d}.mp4"
            logger.info("Scene %d (%.2fs): downloading '%s'", idx, duration, scene.pexels_query)
            _download_file(url, raw_clip)
            _normalize_clip(raw_clip, norm_clip, duration)
        else:
            logger.info("Scene %d (%.2fs): generating procedural background", idx, duration)
            _generate_procedural_clip(norm_clip, duration, idx)

        normalized_clips.append(norm_clip)

    return assemble_video_from_clips(normalized_clips, audio_result, output_path, work_dir)
