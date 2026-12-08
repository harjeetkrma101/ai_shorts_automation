"""Render dark-tech dot-grid motion-graphics scenes, persistent terminal anchor, and ASS captions via Pillow + ffmpeg."""

from __future__ import annotations

import logging
import subprocess
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from src.audio_gen import AudioResult
from src.script_gen import Scene, VideoScript

logger = logging.getLogger(__name__)

WIDTH = 1080
HEIGHT = 1920

ACCENT_COLORS = {
    "cyan": (6, 182, 212),
    "violet": (139, 92, 246),
    "emerald": (16, 185, 129),
    "coral": (229, 107, 80),
}

XFADE_TRANSITIONS = ["fade", "slideup", "smoothleft", "dissolve"]


def _load_font(size: int, bold: bool = False, mono: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load a crisp cross-platform TTF font with safe fallback."""
    if mono:
        candidates = [
            "C:/Windows/Fonts/consolab.ttf" if bold else "C:/Windows/Fonts/consola.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
            if bold
            else "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
        ]
    else:
        candidates = [
            "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
            if bold
            else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ]

    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default(size=size)


def _render_background(accent_rgb: tuple[int, int, int], out_path: Path) -> None:
    """Render 1080x1920 dark obsidian canvas with dot grid, radial glow, and horizon line."""
    base = Image.new("RGBA", (WIDTH, HEIGHT), (5, 7, 13, 255))

    # Soft radial ambient glow behind center stage
    glow = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    glow_draw = ImageDraw.Draw(glow)
    r, g, b = accent_rgb
    glow_draw.ellipse((140, 420, 940, 1220), fill=(r, g, b, 52))
    glow_draw.ellipse((260, 1180, 820, 1440), fill=(r, g, b, 34))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=110))
    base = Image.alpha_composite(base, glow)

    # Subtle dot-grid texture
    grid = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    grid_draw = ImageDraw.Draw(grid)
    for y in range(24, HEIGHT, 38):
        for x in range(24, WIDTH, 38):
            grid_draw.ellipse((x - 1, y - 1, x + 1, y + 1), fill=(148, 163, 184, 38))

    # Neon horizon divider separating center stage from bottom terminal
    grid_draw.line((80, 1300, WIDTH - 80, 1300), fill=(r, g, b, 110), width=2)
    base = Image.alpha_composite(base, grid)
    base.convert("RGB").save(out_path, "PNG")


def _draw_wrapped_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    pos: tuple[int, int],
    font: ImageFont.ImageFont,
    fill: tuple[int, int, int, int],
    max_chars: int = 26,
    line_spacing: int = 12,
) -> int:
    """Draw wrapped text and return the bottom Y coordinate."""
    lines = textwrap.wrap(text, width=max_chars) or [text]
    x, y = pos
    for line in lines:
        draw.text((x, y), line, font=font, fill=fill)
        bbox = draw.textbbox((x, y), line, font=font)
        y = bbox[3] + line_spacing
    return y


def _render_scene_card(scene: Scene, accent_rgb: tuple[int, int, int], out_path: Path) -> None:
    """Render transparent 1080x1920 overlay containing the center-stage UI card."""
    canvas = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    r, g, b = accent_rgb
    card_x0, card_y0, card_x1, card_y1 = 90, 470, WIDTH - 90, 1190

    # Card drop glow
    shadow = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    s_draw = ImageDraw.Draw(shadow)
    s_draw.rounded_rectangle(
        (card_x0 - 6, card_y0 - 6, card_x1 + 6, card_y1 + 6),
        radius=34,
        fill=(r, g, b, 45),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=28))
    canvas = Image.alpha_composite(canvas, shadow)
    draw = ImageDraw.Draw(canvas)

    # Main glassmorphic card body
    draw.rounded_rectangle(
        (card_x0, card_y0, card_x1, card_y1),
        radius=30,
        fill=(11, 17, 32, 238),
        outline=(r, g, b, 170),
        width=2,
    )

    # Header bar
    font_tag = _load_font(24, bold=True, mono=True)
    font_title = _load_font(48, bold=True)
    font_item = _load_font(34, bold=True)
    font_mono = _load_font(28, bold=False, mono=True)

    card_type = (scene.card_type or "feature_pills").lower()
    badge_label = {
        "hook_badge": "BREAKOUT AI",
        "workflow_nodes": "WORKFLOW",
        "code_card": "agent.py",
        "stat_card": "IMPACT",
    }.get(card_type, "KEY STACK")

    # Top-left coral/accent highlight pill inside card (inspired by Reel 2's highlight bar)
    pill_fill = (229, 107, 80, 235) if card_type == "hook_badge" else (r, g, b, 38)
    pill_text_color = (255, 255, 255, 255) if card_type == "hook_badge" else (r, g, b, 255)
    draw.rounded_rectangle(
        (card_x0 + 40, card_y0 + 36, card_x0 + 260, card_y0 + 82),
        radius=14,
        fill=pill_fill,
        outline=(229, 107, 80, 255) if card_type == "hook_badge" else (r, g, b, 180),
        width=2,
    )
    draw.text((card_x0 + 62, card_y0 + 46), badge_label, font=font_tag, fill=pill_text_color)

    # Card title
    next_y = _draw_wrapped_text(
        draw,
        scene.card_title,
        (card_x0 + 40, card_y0 + 114),
        font_title,
        (255, 255, 255, 255),
        max_chars=24,
        line_spacing=10,
    )
    next_y += 24

    items = [it.strip() for it in (scene.card_items or []) if it.strip()][:4]
    if not items:
        items = ["Automated discovery", "Fast execution", "Zero boilerplate"]

    if card_type == "workflow_nodes":
        # Vertical connected node graph
        for idx, item in enumerate(items):
            box_y0 = next_y + idx * 126
            box_y1 = box_y0 + 86
            if box_y1 > card_y1 - 36:
                break
            draw.rounded_rectangle(
                (card_x0 + 48, box_y0, card_x1 - 48, box_y1),
                radius=18,
                fill=(17, 24, 39, 255),
                outline=(r, g, b, 140),
                width=2,
            )
            draw.ellipse((card_x0 + 74, box_y0 + 31, card_x0 + 98, box_y0 + 55), fill=(r, g, b, 255))
            draw.text((card_x0 + 118, box_y0 + 24), item[:30], font=font_item, fill=(241, 245, 249, 255))
            if idx + 1 < len(items) and box_y1 + 40 < card_y1 - 36:
                mid_x = WIDTH // 2
                draw.line((mid_x, box_y1, mid_x, box_y1 + 40), fill=(r, g, b, 200), width=3)

    elif card_type == "code_card":
        # Dark code editor block
        code_y0 = next_y
        code_y1 = min(card_y1 - 40, code_y0 + 360)
        draw.rounded_rectangle(
            (card_x0 + 40, code_y0, card_x1 - 40, code_y1),
            radius=18,
            fill=(5, 8, 16, 255),
            outline=(51, 65, 85, 200),
            width=2,
        )
        for idx, line in enumerate(items, start=1):
            ly = code_y0 + 34 + (idx - 1) * 68
            if ly > code_y1 - 44:
                break
            draw.text((card_x0 + 64, ly), f"0{idx}", font=font_mono, fill=(100, 116, 139, 255))
            draw.text((card_x0 + 124, ly), line[:34], font=font_mono, fill=(226, 232, 240, 255))

    else:
        # Clean glowing pill rows with numbered coral/accent badges
        for idx, item in enumerate(items):
            pill_y0 = next_y + idx * 108
            pill_y1 = pill_y0 + 82
            if pill_y1 > card_y1 - 34:
                break
            draw.rounded_rectangle(
                (card_x0 + 40, pill_y0, card_x1 - 40, pill_y1),
                radius=20,
                fill=(18, 26, 46, 255),
                outline=(71, 85, 105, 180),
                width=2,
            )
            # Numbered accent badge
            draw.rounded_rectangle(
                (card_x0 + 58, pill_y0 + 17, card_x0 + 106, pill_y1 - 17),
                radius=12,
                fill=(r, g, b, 48),
                outline=(r, g, b, 200),
                width=2,
            )
            draw.text((card_x0 + 73, pill_y0 + 25), str(idx + 1), font=font_tag, fill=(r, g, b, 255))
            draw.text((card_x0 + 126, pill_y0 + 22), item[:28], font=font_item, fill=(248, 250, 252, 255))

    canvas.save(out_path, "PNG")


def _render_terminal_anchor(
    completed_cmds: list[str],
    active_cmd: str,
    progress_ratio: float,
    accent_rgb: tuple[int, int, int],
    out_path: Path,
) -> None:
    """Render the persistent macOS terminal card pinned to the bottom 25% of the frame."""
    canvas = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    tx0, ty0, tx1, ty1 = 80, 1345, WIDTH - 80, 1775
    r, g, b = accent_rgb

    draw.rounded_rectangle(
        (tx0, ty0, tx1, ty1),
        radius=26,
        fill=(9, 13, 24, 245),
        outline=(51, 65, 85, 210),
        width=2,
    )

    # macOS traffic lights + title
    draw.ellipse((tx0 + 28, ty0 + 24, tx0 + 44, ty0 + 40), fill=(239, 68, 68, 255))
    draw.ellipse((tx0 + 56, ty0 + 24, tx0 + 72, ty0 + 40), fill=(245, 158, 11, 255))
    draw.ellipse((tx0 + 84, ty0 + 24, tx0 + 100, ty0 + 40), fill=(34, 197, 94, 255))

    font_title = _load_font(22, bold=True, mono=True)
    font_cmd = _load_font(26, bold=False, mono=True)
    font_status = _load_font(20, bold=True, mono=True)

    draw.text((tx0 + 128, ty0 + 20), "ai-pulse — ~/shorts", font=font_title, fill=(148, 163, 184, 255))
    draw.line((tx0, ty0 + 62, tx1, ty0 + 62), fill=(30, 41, 59, 255), width=2)

    # Recent completed commands + active command
    y_cursor = ty0 + 88
    for cmd in completed_cmds[-3:]:
        draw.text((tx0 + 30, y_cursor), f"✓ {cmd[:42]}", font=font_cmd, fill=(52, 211, 153, 255))
        y_cursor += 48

    draw.text((tx0 + 30, y_cursor), f"$ {active_cmd[:42]} ▌", font=font_cmd, fill=(248, 250, 252, 255))

    # Bottom status bar inside terminal
    bar_y0 = ty1 - 58
    draw.line((tx0, bar_y0, tx1, bar_y0), fill=(30, 41, 59, 255), width=2)
    draw.text((tx0 + 30, bar_y0 + 18), "pipeline", font=font_status, fill=(148, 163, 184, 255))

    # Progress track
    track_x0, track_x1 = tx0 + 160, tx0 + 470
    draw.rounded_rectangle((track_x0, bar_y0 + 22, track_x1, bar_y0 + 36), radius=7, fill=(30, 41, 59, 255))
    fill_x1 = int(track_x0 + (track_x1 - track_x0) * max(0.1, min(1.0, progress_ratio)))
    draw.rounded_rectangle((track_x0, bar_y0 + 22, fill_x1, bar_y0 + 36), radius=7, fill=(r, g, b, 255))

    draw.text((tx1 - 240, bar_y0 + 18), ">> auto-render", font=font_status, fill=(r, g, b, 255))
    canvas.save(out_path, "PNG")


def _compose_scene_clip(
    bg_path: Path,
    card_path: Path,
    term_path: Path,
    out_clip: Path,
    duration: float,
) -> None:
    """Composite background + cubic ease-out UI card + persistent terminal into a 1080x1920 30fps clip."""
    filter_complex = (
        "[1:v]format=rgba,fade=t=in:st=0:d=0.25:alpha=1[card];"
        "[0:v][card]overlay=x=0:y='40*pow(max(0,1-t/0.35),3)'[stage];"
        "[stage][2:v]overlay=x=0:y=0,fps=30,format=yuv420p[out]"
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-loop",
        "1",
        "-t",
        f"{duration:.3f}",
        "-i",
        str(bg_path),
        "-loop",
        "1",
        "-t",
        f"{duration:.3f}",
        "-i",
        str(card_path),
        "-loop",
        "1",
        "-t",
        f"{duration:.3f}",
        "-i",
        str(term_path),
        "-filter_complex",
        filter_complex,
        "-map",
        "[out]",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "22",
        "-pix_fmt",
        "yuv420p",
        "-video_track_timescale",
        "30000",
        str(out_clip),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)


def assemble_video_from_clips(
    clip_paths: list[Path],
    audio_result: AudioResult,
    output_path: Path,
    work_dir: Path,
    transition_dur: float = 0.35,
) -> Path:
    """Smoothly join scene clips with xfade transitions, mux audio, and burn in .ass captions."""
    output_path = output_path.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if len(clip_paths) == 1:
        vf_chain = f"[0:v]ass={audio_result.ass_path.name}[vout]"
        inputs = ["-i", clip_paths[0].name]
        audio_idx = 1
    else:
        inputs = []
        filter_parts: list[str] = []
        for idx, clip in enumerate(clip_paths):
            inputs.extend(["-i", clip.name])
            filter_parts.append(f"[{idx}:v]settb=AVTB,fps=30[v{idx}];")

        # Chain xfade transitions so each cut glides smoothly
        prev_label = "v0"
        cumulative_offset = 0.0
        for idx in range(1, len(clip_paths)):
            scene_dur = audio_result.scene_durations[idx - 1]
            # Clamp transition if a scene is unusually short
            tdur = min(transition_dur, max(0.15, scene_dur * 0.4))
            cumulative_offset += scene_dur
            trans_name = XFADE_TRANSITIONS[(idx - 1) % len(XFADE_TRANSITIONS)]
            out_label = f"xf{idx}" if idx < len(clip_paths) - 1 else "xfall"
            filter_parts.append(
                f"[{prev_label}][v{idx}]xfade=transition={trans_name}:duration={tdur:.3f}:offset={cumulative_offset:.3f}[{out_label}];"
            )
            prev_label = out_label

        filter_parts.append(f"[{prev_label}]ass={audio_result.ass_path.name}[vout]")
        vf_chain = "".join(filter_parts)
        audio_idx = len(clip_paths)

    inputs.extend(["-i", audio_result.narration_path.name])

    cmd = [
        "ffmpeg",
        "-y",
        *inputs,
        "-filter_complex",
        vf_chain,
        "-map",
        "[vout]",
        "-map",
        f"{audio_idx}:a",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "21",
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
    ]
    subprocess.run(cmd, cwd=work_dir, check=True, capture_output=True, text=True)
    logger.info("Rendered final motion-graphics video with xfade transitions to %s", output_path)
    return output_path


def build_video(
    script: VideoScript,
    audio_result: AudioResult,
    output_path: Path,
    work_dir: Path,
) -> Path:
    """Render dark-tech motion-graphics scenes with UI cards, terminal anchor, and smooth transitions."""
    work_dir.mkdir(parents=True, exist_ok=True)
    normalized_clips: list[Path] = []
    completed_cmds: list[str] = []
    total_scenes = len(script.scenes)
    transition_dur = 0.35

    for idx, (scene, duration) in enumerate(
        zip(script.scenes, audio_result.scene_durations), start=1
    ):
        accent_key = (scene.accent or "cyan").lower()
        accent_rgb = ACCENT_COLORS.get(accent_key, ACCENT_COLORS["cyan"])

        bg_path = work_dir / f"bg_{idx:02d}.png"
        card_path = work_dir / f"card_{idx:02d}.png"
        term_path = work_dir / f"term_{idx:02d}.png"
        norm_clip = work_dir / f"norm_scene_{idx:02d}.mp4"

        _render_background(accent_rgb, bg_path)
        _render_scene_card(scene, accent_rgb, card_path)
        _render_terminal_anchor(
            completed_cmds=completed_cmds,
            active_cmd=scene.terminal_cmd or f"step-{idx} --run",
            progress_ratio=idx / max(total_scenes, 1),
            accent_rgb=accent_rgb,
            out_path=term_path,
        )

        # Pad non-final clips by transition_dur so xfade overlap keeps exact audio sync
        render_dur = duration + (transition_dur if idx < total_scenes else 0.0)
        logger.info("Scene %d/%d (%.2fs): compositing '%s'", idx, total_scenes, duration, scene.card_title)
        _compose_scene_clip(bg_path, card_path, term_path, norm_clip, render_dur)
        normalized_clips.append(norm_clip)
        completed_cmds.append(scene.terminal_cmd or f"step-{idx} --done")

    return assemble_video_from_clips(
        normalized_clips,
        audio_result,
        output_path,
        work_dir,
        transition_dur=transition_dur,
    )
