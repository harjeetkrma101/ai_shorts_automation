"""Render kinetic editorial-tech UI animations (graph-paper canvas, staggered cards, terminal, xfade) via Pillow + ffmpeg."""

from __future__ import annotations

import logging
import math
import subprocess
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from src.audio_gen import AudioResult
from src.script_gen import Scene, VideoScript

logger = logging.getLogger(__name__)

WIDTH = 1080
HEIGHT = 1920

# Warm editorial-tech palette inspired by naveen.explains + quditmind.ai
BG_CREAM = (245, 242, 234)
DARK_INK = (26, 26, 26)
TERRACOTTA = (217, 85, 37)
EMERALD = (29, 138, 78)

ACCENT_COLORS = {
    "cyan": (14, 116, 144),
    "violet": (109, 40, 217),
    "emerald": EMERALD,
    "coral": TERRACOTTA,
}

XFADE_TRANSITIONS = ["slideleft", "slideup", "smoothleft", "smoothup"]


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


def _draw_starburst(
    draw: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    outer_r: int,
    inner_r: int,
    petals: int,
    fill: tuple[int, int, int, int],
) -> None:
    """Draw a Claude-style multi-petal starburst shape."""
    pts: list[tuple[float, float]] = []
    for i in range(petals * 2):
        angle = (math.pi * i) / petals
        r = outer_r if i % 2 == 0 else inner_r
        pts.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    draw.polygon(pts, fill=fill)


def _render_background(accent_rgb: tuple[int, int, int], out_path: Path) -> None:
    """Render 1080x1920 warm cream graph-paper canvas with corner starbursts and dashed connectors."""
    base = Image.new("RGBA", (WIDTH, HEIGHT), (*BG_CREAM, 255))

    # Crisp square graph-paper grid
    grid = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    g_draw = ImageDraw.Draw(grid)
    step = 48
    for x in range(0, WIDTH, step):
        g_draw.line((x, 0, x, HEIGHT), fill=(214, 208, 196, 115), width=1)
    for y in range(0, HEIGHT, step):
        g_draw.line((0, y, WIDTH, y), fill=(214, 208, 196, 115), width=1)
    base = Image.alpha_composite(base, grid)

    # Soft-blurred terracotta starbursts in top-right and bottom-left corners
    decor = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    d_draw = ImageDraw.Draw(decor)
    _draw_starburst(d_draw, WIDTH - 70, 120, 145, 58, 10, (217, 85, 37, 55))
    _draw_starburst(d_draw, 65, HEIGHT - 150, 165, 65, 10, (217, 85, 37, 48))
    decor = decor.filter(ImageFilter.GaussianBlur(radius=18))
    base = Image.alpha_composite(base, decor)

    # Subtle dashed accent arc lines
    arcs = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    a_draw = ImageDraw.Draw(arcs)
    r, g, b = accent_rgb
    for i in range(0, 18, 2):
        a_draw.arc(
            (-160, 420, 200, 960),
            start=290 + i * 4,
            end=292 + i * 4,
            fill=(r, g, b, 110),
            width=3,
        )
    base = Image.alpha_composite(base, arcs)

    base.convert("RGB").save(out_path, "PNG")


def _draw_wrapped_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    pos: tuple[int, int],
    font: ImageFont.ImageFont,
    fill: tuple[int, int, int, int],
    max_chars: int = 24,
    line_spacing: int = 10,
) -> int:
    """Draw wrapped text and return the bottom Y coordinate."""
    lines = textwrap.wrap(text, width=max_chars) or [text]
    x, y = pos
    for line in lines:
        draw.text((x, y), line, font=font, fill=fill)
        bbox = draw.textbbox((x, y), line, font=font)
        y = bbox[3] + line_spacing
    return y


def _render_card_layers(
    scene: Scene,
    accent_rgb: tuple[int, int, int],
    work_dir: Path,
    scene_idx: int,
) -> tuple[Path, list[Path]]:
    """Render card base + staggered individual item overlays for kinetic micro-animations."""
    r, g, b = accent_rgb
    card_x0, card_y0, card_x1, card_y1 = 80, 460, WIDTH - 80, 1230

    # 1. Card Base (soft shadow + warm white card + dark floating pill header + title)
    base_canvas = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    s_draw = ImageDraw.Draw(shadow)
    s_draw.rounded_rectangle(
        (card_x0, card_y0 + 14, card_x1, card_y1 + 14),
        radius=32,
        fill=(26, 26, 26, 36),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=22))
    base_canvas = Image.alpha_composite(base_canvas, shadow)
    draw = ImageDraw.Draw(base_canvas)

    draw.rounded_rectangle(
        (card_x0, card_y0, card_x1, card_y1),
        radius=30,
        fill=(255, 255, 255, 252),
        outline=(218, 212, 200, 255),
        width=2,
    )

    font_tag = _load_font(22, bold=True, mono=True)
    font_title = _load_font(48, bold=True)
    font_item = _load_font(32, bold=True)
    font_mono = _load_font(26, bold=False, mono=True)

    card_type = (scene.card_type or "feature_pills").lower()
    badge_label = {
        "hook_badge": "BREAKOUT AI • LIVE",
        "workflow_nodes": "/WORKFLOW • AGENT PLAN",
        "code_card": "/CODE • AGENT.PY",
        "stat_card": "/METRICS • IMPACT",
    }.get(card_type, "/STACK • KEY TOOLS")

    # Dark floating pill header (Signature naveen.explains look)
    pill_w = min(460, len(badge_label) * 16 + 56)
    draw.rounded_rectangle(
        (card_x0 + 40, card_y0 - 22, card_x0 + 40 + pill_w, card_y0 + 26),
        radius=24,
        fill=(*DARK_INK, 255),
    )
    draw.text((card_x0 + 64, card_y0 - 10), badge_label, font=font_tag, fill=(255, 255, 255, 255))

    # Top-right status pill
    status_text = "ALL RUNNING" if card_type != "hook_badge" else "TRENDING"
    draw.rounded_rectangle(
        (card_x1 - 240, card_y0 + 30, card_x1 - 36, card_y0 + 72),
        radius=16,
        fill=(29, 138, 78, 28),
        outline=(29, 138, 78, 170),
        width=2,
    )
    draw.text((card_x1 - 214, card_y0 + 40), f"● {status_text}", font=font_tag, fill=(*EMERALD, 255))

    next_y = _draw_wrapped_text(
        draw,
        scene.card_title,
        (card_x0 + 44, card_y0 + 92),
        font_title,
        (*DARK_INK, 255),
        max_chars=23,
        line_spacing=10,
    )
    next_y += 28

    # If code_card, draw the dark editor frame on the base card
    if card_type == "code_card":
        code_y1 = min(card_y1 - 36, next_y + 390)
        draw.rounded_rectangle(
            (card_x0 + 40, next_y, card_x1 - 40, code_y1),
            radius=20,
            fill=(*DARK_INK, 255),
        )
    elif card_type == "hook_badge":
        # Tilted terracotta selection-box stamp with 4 corner handles (editorial signature)
        stamp_w, stamp_h = 330, 74
        stamp_img = Image.new("RGBA", (stamp_w + 20, stamp_h + 20), (0, 0, 0, 0))
        st_draw = ImageDraw.Draw(stamp_img)
        bx0, by0, bx1, by1 = 10, 10, stamp_w + 10, stamp_h + 10
        st_draw.rectangle((bx0, by0, bx1, by1), fill=(255, 245, 240, 245), outline=(*TERRACOTTA, 255), width=3)
        for hx, hy in [(bx0, by0), (bx1, by0), (bx0, by1), (bx1, by1)]:
            st_draw.rectangle((hx - 5, hy - 5, hx + 5, hy + 5), fill=(*TERRACOTTA, 255))
        st_draw.text((bx0 + 24, by0 + 20), "WHY IT MATTERS", font=_load_font(28, bold=True, mono=True), fill=(*TERRACOTTA, 255))
        rotated = stamp_img.rotate(2.8, resample=Image.Resampling.BICUBIC, expand=True)
        base_canvas.alpha_composite(rotated, (card_x1 - rotated.width - 36, card_y0 + 185))
        next_y = max(next_y, card_y0 + 275)

    base_path = work_dir / f"card_base_{scene_idx:02d}.png"
    base_canvas.save(base_path, "PNG")

    # 2. Staggered Item Layers (each item pops in sequentially!)
    items = [it.strip() for it in (scene.card_items or []) if it.strip()][:4]
    if not items:
        items = ["Automated discovery", "Fast execution", "Zero boilerplate"]

    item_paths: list[Path] = []
    if card_type == "stat_card":
        # Layer 1: Curve container + upward trajectory line
        chart_y0 = next_y
        chart_y1 = min(card_y1 - 150, chart_y0 + 270)
        layer0 = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        c_draw = ImageDraw.Draw(layer0)
        c_draw.rounded_rectangle(
            (card_x0 + 44, chart_y0, card_x1 - 44, chart_y1),
            radius=22,
            fill=(250, 248, 243, 255),
            outline=(218, 212, 200, 255),
            width=2,
        )
        pts = [
            (card_x0 + 90, chart_y1 - 45),
            (card_x0 + 240, chart_y1 - 75),
            (card_x0 + 410, chart_y1 - 120),
            (card_x0 + 590, chart_y1 - 190),
            (card_x1 - 110, chart_y0 + 48),
        ]
        c_draw.line(pts, fill=(*TERRACOTTA, 255), width=6)
        px, py = pts[-1]
        c_draw.ellipse((px - 12, py - 12, px + 12, py + 12), fill=(*TERRACOTTA, 255))
        c_draw.rounded_rectangle((px - 135, py - 52, px - 18, py - 12), radius=12, fill=(*EMERALD, 255))
        c_draw.text((px - 118, py - 42), "BREAKOUT ↑", font=font_tag, fill=(255, 255, 255, 255))
        p0 = work_dir / f"card_item_{scene_idx:02d}_00.png"
        layer0.save(p0, "PNG")
        item_paths.append(p0)

        # Layer 2: Summary stat pills below the chart
        for idx, item in enumerate(items[:2]):
            layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
            l_draw = ImageDraw.Draw(layer)
            py0 = chart_y1 + 22 + idx * 62
            if py0 + 50 <= card_y1 - 16:
                l_draw.text((card_x0 + 54, py0), f"●  {item[:34]}", font=font_item, fill=(*DARK_INK, 255))
            p_item = work_dir / f"card_item_{scene_idx:02d}_{idx + 1:02d}.png"
            layer.save(p_item, "PNG")
            item_paths.append(p_item)
        return base_path, item_paths

    for idx, item in enumerate(items):
        layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        l_draw = ImageDraw.Draw(layer)

        if card_type == "workflow_nodes":
            box_y0 = next_y + idx * 126
            box_y1 = box_y0 + 88
            if box_y1 <= card_y1 - 32:
                l_draw.rounded_rectangle(
                    (card_x0 + 48, box_y0, card_x1 - 48, box_y1),
                    radius=20,
                    fill=(250, 248, 243, 255),
                    outline=(r, g, b, 180),
                    width=2,
                )
                l_draw.rounded_rectangle(
                    (card_x0 + 68, box_y0 + 20, card_x0 + 116, box_y1 - 20),
                    radius=12,
                    fill=(*TERRACOTTA, 255),
                )
                l_draw.text((card_x0 + 85, box_y0 + 29), str(idx + 1), font=font_tag, fill=(255, 255, 255, 255))
                l_draw.text((card_x0 + 136, box_y0 + 25), item[:29], font=font_item, fill=(*DARK_INK, 255))
                if idx + 1 < len(items) and box_y1 + 38 < card_y1 - 32:
                    mid_x = WIDTH // 2
                    l_draw.line((mid_x, box_y1, mid_x, box_y1 + 38), fill=(*TERRACOTTA, 210), width=3)

        elif card_type == "code_card":
            ly = next_y + 38 + idx * 78
            if ly <= card_y1 - 76:
                l_draw.text((card_x0 + 68, ly), f"0{idx + 1}", font=font_mono, fill=(148, 163, 184, 255))
                l_draw.text((card_x0 + 128, ly), item[:34], font=font_mono, fill=(248, 250, 252, 255))
                # Green verified badge on last code line
                if idx == len(items) - 1:
                    l_draw.rounded_rectangle(
                        (card_x1 - 190, ly - 6, card_x1 - 60, ly + 34),
                        radius=12,
                        fill=(*EMERALD, 255),
                    )
                    l_draw.text((card_x1 - 172, ly + 2), "READY ✓", font=font_tag, fill=(255, 255, 255, 255))

        else:
            pill_y0 = next_y + idx * 112
            pill_y1 = pill_y0 + 84
            if pill_y1 <= card_y1 - 32:
                l_draw.rounded_rectangle(
                    (card_x0 + 44, pill_y0, card_x1 - 44, pill_y1),
                    radius=20,
                    fill=(250, 248, 243, 255),
                    outline=(218, 212, 200, 255),
                    width=2,
                )
                # Emerald checkmark circle
                l_draw.ellipse(
                    (card_x0 + 66, pill_y0 + 21, card_x0 + 108, pill_y0 + 63),
                    fill=(29, 138, 78, 30),
                    outline=(*EMERALD, 220),
                    width=2,
                )
                l_draw.text((card_x0 + 79, pill_y0 + 28), "✓", font=font_tag, fill=(*EMERALD, 255))
                l_draw.text((card_x0 + 128, pill_y0 + 24), item[:29], font=font_item, fill=(*DARK_INK, 255))

        item_path = work_dir / f"card_item_{scene_idx:02d}_{idx:02d}.png"
        layer.save(item_path, "PNG")
        item_paths.append(item_path)

    return base_path, item_paths


def _render_terminal_anchor(
    completed_cmds: list[str],
    active_cmd: str,
    progress_ratio: float,
    out_path: Path,
) -> None:
    """Render the dark Claude-style terminal anchor at the bottom with terracotta progress bar."""
    canvas = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    tx0, ty0, tx1, ty1 = 80, 1345, WIDTH - 80, 1775

    draw.rounded_rectangle(
        (tx0, ty0, tx1, ty1),
        radius=26,
        fill=(*DARK_INK, 250),
        outline=(64, 64, 64, 255),
        width=2,
    )

    draw.ellipse((tx0 + 28, ty0 + 24, tx0 + 44, ty0 + 40), fill=(239, 68, 68, 255))
    draw.ellipse((tx0 + 56, ty0 + 24, tx0 + 72, ty0 + 40), fill=(245, 158, 11, 255))
    draw.ellipse((tx0 + 84, ty0 + 24, tx0 + 100, ty0 + 40), fill=(34, 197, 94, 255))

    font_title = _load_font(22, bold=True, mono=True)
    font_cmd = _load_font(26, bold=False, mono=True)
    font_status = _load_font(20, bold=True, mono=True)

    draw.text((tx0 + 128, ty0 + 20), "claude-agent — ~/shorts", font=font_title, fill=(163, 163, 163, 255))
    draw.line((tx0, ty0 + 62, tx1, ty0 + 62), fill=(52, 52, 52, 255), width=2)

    y_cursor = ty0 + 88
    for cmd in completed_cmds[-3:]:
        draw.text((tx0 + 30, y_cursor), f"✓ {cmd[:42]}", font=font_cmd, fill=(52, 211, 153, 255))
        y_cursor += 48

    draw.text((tx0 + 30, y_cursor), f"$ {active_cmd[:42]} ▌", font=font_cmd, fill=(255, 255, 255, 255))

    # Bottom status bar inside terminal
    bar_y0 = ty1 - 58
    draw.line((tx0, bar_y0, tx1, bar_y0), fill=(52, 52, 52, 255), width=2)
    draw.text((tx0 + 30, bar_y0 + 18), "running", font=font_status, fill=(163, 163, 163, 255))

    track_x0, track_x1 = tx0 + 150, tx0 + 480
    draw.rounded_rectangle((track_x0, bar_y0 + 22, track_x1, bar_y0 + 36), radius=7, fill=(52, 52, 52, 255))
    fill_x1 = int(track_x0 + (track_x1 - track_x0) * max(0.12, min(1.0, progress_ratio)))
    draw.rounded_rectangle((track_x0, bar_y0 + 22, fill_x1, bar_y0 + 36), radius=7, fill=(*TERRACOTTA, 255))

    pct = int(round(max(0.12, min(1.0, progress_ratio)) * 100))
    draw.text((tx1 - 210, bar_y0 + 18), f"sync {pct}%", font=font_status, fill=(*TERRACOTTA, 255))
    canvas.save(out_path, "PNG")


def _compose_scene_clip(
    bg_path: Path,
    card_base_path: Path,
    item_paths: list[Path],
    term_path: Path,
    out_clip: Path,
    duration: float,
) -> None:
    """Composite background + sliding card + staggered micro-animated items + terminal."""
    inputs = [
        "-loop", "1", "-t", f"{duration:.3f}", "-i", str(bg_path),
        "-loop", "1", "-t", f"{duration:.3f}", "-i", str(card_base_path),
        "-loop", "1", "-t", f"{duration:.3f}", "-i", str(term_path),
    ]
    for item_p in item_paths:
        inputs.extend(["-loop", "1", "-t", f"{duration:.3f}", "-i", str(item_p)])

    filter_parts = [
        "[1:v]format=rgba,fade=t=in:st=0:d=0.24:alpha=1[card];",
        "[0:v][card]overlay=x=0:y='42*pow(max(0,1-t/0.32),3)'[s0];",
    ]

    prev = "s0"
    n_items = len(item_paths)
    # Spread staggered item reveals smoothly across the first ~65% of the scene
    window = max(0.6, duration * 0.62)
    for idx in range(n_items):
        in_idx = 3 + idx
        delay = 0.22 + (idx * (window / max(n_items, 1)))
        nxt = f"s{idx + 1}"
        filter_parts.append(
            f"[{in_idx}:v]format=rgba,fade=t=in:st={delay:.2f}:d=0.22:alpha=1[it{idx}];"
            f"[{prev}][it{idx}]overlay=x=0:y='18*pow(max(0,1-max(0,t-{delay:.2f})/0.25),3)'"
            f":enable='gte(t,{delay:.2f})'[{nxt}];"
        )
        prev = nxt

    # Gentle continuous breathing zoom (1.0 -> 1.025) keeps every frame kinetic, never frozen
    filter_parts.append(
        f"[{prev}][2:v]overlay=x=0:y=0,fps=30,"
        f"scale=w='trunc(iw*(1+0.024*sin(PI*t/{duration:.3f}))/2)*2':h=-2:eval=frame,"
        f"crop={WIDTH}:{HEIGHT},format=yuv420p[out]"
    )

    cmd = [
        "ffmpeg",
        "-y",
        *inputs,
        "-filter_complex",
        "".join(filter_parts),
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
    """Smoothly join scene clips with spatial xfade transitions, mux audio, and burn in .ass captions."""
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

        prev_label = "v0"
        cumulative_offset = 0.0
        for idx in range(1, len(clip_paths)):
            scene_dur = audio_result.scene_durations[idx - 1]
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

    # Synthesize subtle warm ambient synth bed (-26dB) behind voiceover for a produced feel
    total_dur = max(1.0, audio_result.total_duration)
    audio_filter = (
        f"aevalsrc='0.06*sin(2*PI*110*t)+0.04*sin(2*PI*165*t)+0.025*sin(2*PI*220*t)':s=44100:d={total_dur:.3f},"
        "lowpass=f=420,afade=t=in:st=0:d=0.6,afade=t=out:st="
        f"{max(0.1, total_dur - 0.8):.3f}:d=0.8,volume=0.35[amb];"
        f"[{audio_idx}:a]aformat=sample_rates=44100:channel_layouts=stereo[vo];"
        "[vo][amb]amix=inputs=2:duration=first:dropout_transition=2[aout]"
    )

    cmd = [
        "ffmpeg",
        "-y",
        *inputs,
        "-filter_complex",
        f"{vf_chain};{audio_filter}",
        "-map",
        "[vout]",
        "-map",
        "[aout]",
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
    logger.info("Rendered kinetic editorial video to %s", output_path)
    return output_path


def build_video(
    script: VideoScript,
    audio_result: AudioResult,
    output_path: Path,
    work_dir: Path,
) -> Path:
    """Render kinetic graph-paper motion-graphics scenes with staggered micro-animations."""
    work_dir.mkdir(parents=True, exist_ok=True)
    normalized_clips: list[Path] = []
    completed_cmds: list[str] = []
    total_scenes = len(script.scenes)
    transition_dur = 0.35

    for idx, (scene, duration) in enumerate(
        zip(script.scenes, audio_result.scene_durations), start=1
    ):
        accent_key = (scene.accent or "coral").lower()
        accent_rgb = ACCENT_COLORS.get(accent_key, TERRACOTTA)

        bg_path = work_dir / f"bg_{idx:02d}.png"
        term_path = work_dir / f"term_{idx:02d}.png"
        norm_clip = work_dir / f"norm_scene_{idx:02d}.mp4"

        _render_background(accent_rgb, bg_path)
        card_base_path, item_paths = _render_card_layers(scene, accent_rgb, work_dir, idx)
        _render_terminal_anchor(
            completed_cmds=completed_cmds,
            active_cmd=scene.terminal_cmd or f"step-{idx} --run",
            progress_ratio=idx / max(total_scenes, 1),
            out_path=term_path,
        )

        render_dur = duration + (transition_dur if idx < total_scenes else 0.0)
        logger.info("Scene %d/%d (%.2fs): compositing '%s'", idx, total_scenes, duration, scene.card_title)
        _compose_scene_clip(bg_path, card_base_path, item_paths, term_path, norm_clip, render_dur)
        normalized_clips.append(norm_clip)
        completed_cmds.append(scene.terminal_cmd or f"step-{idx} --done")

    return assemble_video_from_clips(
        normalized_clips,
        audio_result,
        output_path,
        work_dir,
        transition_dur=transition_dur,
    )
