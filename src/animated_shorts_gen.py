"""Generate 2D-character / 3D-world animated shorts using the bundled animated-shorts-kit."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from faster_whisper import WhisperModel
from pydantic import BaseModel, Field

from src.audio_gen import _synthesize_scene
from src.gemini_client import generate_structured
from src.script_gen import Scene, VideoScript

logger = logging.getLogger(__name__)

KIT_ROOT = Path(__file__).resolve().parent.parent / "animated-shorts-kit"
CODE_DIR = KIT_ROOT / "code"


class NewCharacterSpec(BaseModel):
    id: str = Field(..., description="Lowercase identifier (e.g. 'astronaut', 'knight').")
    hat: str = Field("none", description="One of: none, fedora, cloche, cap, boater")
    hairStyle: str = Field("part", description="One of: part, bob, bun, slick, kid, wave")
    outfit: str = Field("suit", description="One of: suit, vest, overalls, dress, kid")
    main: str = Field(..., description="Hex colour for primary outfit, e.g. '#2f6f73'.")
    second: str = Field(..., description="Hex colour for secondary/shirt, e.g. '#f2e3c0'.")
    accent: str = Field(..., description="Hex colour for tie/trim, e.g. '#d0532f'.")
    glasses: bool = False
    mustache: bool = False
    scale: float = 1.0


class BeatCharacter(BaseModel):
    who: str = Field(..., description="Character ID from built-in cast or new_characters.")
    x: float = Field(..., description="World X position, typically between -2.2 and 2.2.")
    z: float = Field(..., description="World Z position, typically between 1.3 and 2.2.")
    act: str = Field("idle", description="One of: idle, walk, talk, push, point, cross, flex, shrug, slump, bounce, cheer, tired")
    expr: str = Field("neutral", description="One of: neutral, happy, fake, sad, smirk, worried, surprised, closed, wink, angry, smug, tired, proud, rage, grin, shock")


class StoryBeat(BaseModel):
    shot_id: str = Field(..., description="Short alphanumeric shot ID (e.g. 'hook', 'stakes', 'mock', 'fail', 'turn', 'explain', 'sting').")
    narration: str = Field(..., description="Spoken narration for this beat.")
    camera_subject: str = Field(..., description="Character ID to frame (from cast or new_characters).")
    shot_size: str = Field("MS", description="One of: FS, MS, MCU, CU")
    angle: int = Field(0, description="Camera yaw angle in degrees (-30 to 30).")
    elev: int = Field(6, description="Camera elevation angle in degrees (-15 to 25).")
    characters: list[BeatCharacter]


class AnimatedShortPlan(BaseModel):
    title: str
    description: str
    tags: list[str]
    slug: str = Field(..., description="Short lowercase-with-underscores slug, e.g. 'elevator_mirrors'.")
    use_downtown_street: bool = True
    wall_hex: str = "#3a6e6c"
    floor_hex: str = "#d8cdb4"
    accent_hex: str = "#d0532f"
    custom_props_jsx: str = Field(
        "",
        description="Optional React Three Fiber <mesh> / <group> JSX elements for custom 3D toon props/background matching the story, using materials d.wall, d.accent, d.wood, d.ink.",
    )
    new_characters: list[NewCharacterSpec] = Field(default_factory=list)
    beats: list[StoryBeat]


def _load_ref(rel_path: str) -> str:
    p = KIT_ROOT / rel_path
    return p.read_text(encoding="utf-8") if p.exists() else ""


def plan_animated_short(topic_info: dict) -> AnimatedShortPlan:
    """Use Gemini to plan a hidden-mechanism animated short compatible with animated-shorts-kit."""
    formula = _load_ref("references/02_STORY_FORMULA.md")
    chars = _load_ref("library/characters/CHARACTERS.md")
    envs = _load_ref("library/environments/ENVIRONMENTS.md")

    prompt = f"""You are a viral animated-shorts director using the animated-shorts-kit (Three.js + Remotion).

Topic: {topic_info.get('topic', 'Clever historical or science mechanism')}
Context: {topic_info.get('context', '')}

Follow this story formula strictly:
{formula[:2500]}

Available 2D characters (reuse these first; only add to new_characters if the story genuinely needs a new character role):
{chars[:1800]}

Available environments:
{envs[:1200]}

Requirements:
- Total narration across all beats must be 130-165 words (~45-55 seconds, strictly under 58 seconds).
- Start with a ONE-sentence hook in past tense (no year, no "once upon a time").
- Keep all characters in x=[-2.2, 2.2], z=[1.3, 2.2] so they are well-framed inside the stage.
- Include at least one low angle (elev <= -10) and one high angle (elev >= 18).
- If the story needs a custom background/prop (e.g. lab table, podium, rocket, vault, blackboard), provide valid R3F JSX in custom_props_jsx using only <group>, <mesh>, <boxGeometry>, <cylinderGeometry>, <sphereGeometry> and materials d.accent, d.wood, d.metal, d.ink. Otherwise leave custom_props_jsx empty.
- Title should be punchy and end with #Shorts; description should end with #shorts.
"""
    return generate_structured(prompt, AnimatedShortPlan, temperature=0.6)


VALID_HATS = {"none", "fedora", "cloche", "cap", "boater"}
VALID_HAIRS = {"part", "bob", "bun", "slick", "kid", "wave"}
VALID_OUTFITS = {"suit", "vest", "overalls", "dress", "kid"}
VALID_ACTS = {"idle", "walk", "talk", "push", "point", "cross", "flex", "shrug", "slump", "bounce", "cheer", "tired"}
VALID_EXPRS = {"neutral", "happy", "fake", "sad", "smirk", "worried", "surprised", "closed", "wink", "angry", "smug", "tired", "proud", "rage", "grin", "shock"}
VALID_SHOTS = {"FS", "MS", "MCU", "CU"}


def _register_new_characters(new_chars: list[NewCharacterSpec]) -> None:
    """Append any new character definitions to charparts.ts and chars_full/charparts.ts."""
    if not new_chars:
        return
    for rel in ("src/engine/chars/charparts.ts", "src/engine/chars_full/charparts.ts"):
        path = CODE_DIR / rel
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        for c in new_chars:
            cid = re.sub(r"[^a-z0-9_]", "", c.id.lower())
            if not cid or f"'{cid}'" in text:
                continue
            text = text.replace("export type Who =", f"export type Who = '{cid}' |")
            hat = c.hat if c.hat in VALID_HATS else "none"
            hair = c.hairStyle if c.hairStyle in VALID_HAIRS else "part"
            outfit = c.outfit if c.outfit in VALID_OUTFITS else "suit"
            look_entry = (
                f"  {cid}: {{main: '{c.main}', second: '{c.second}', accent: '{c.accent}', "
                f"hat: '{hat}', hairStyle: '{hair}', outfit: '{outfit}', "
                f"glasses: {str(c.glasses).lower()}, mustache: {str(c.mustache).lower()}, scale: {c.scale}}},\n"
            )
            text = text.replace("export const LOOKS: Record<Who, Look> = {\n", f"export const LOOKS: Record<Who, Look> = {{\n{look_entry}")
            shape_entry = f"  {cid}: {{headW: 1, headH: 1, bodyW: 1, bodyH: 1}},\n"
            if "export const SHAPES" in text:
                text = text.replace("export const SHAPES: Record<Who, Shape> = {\n", f"export const SHAPES: Record<Who, Shape> = {{\n{shape_entry}")
        path.write_text(text, encoding="utf-8")


def _generate_audio_and_words(plan: AnimatedShortPlan, work_dir: Path, public_dir: Path) -> tuple[Path, Path]:
    """Synthesize narration with edge-tts, loudnorm to 48kHz voice.wav, and extract Whisper word timings."""
    raw_mp3 = work_dir / "raw_narration.mp3"
    full_text = " ".join(b.narration.strip() for b in plan.beats)
    import edge_tts

    async def _tts() -> None:
        comm = edge_tts.Communicate(text=full_text, voice="en-US-ChristopherNeural", rate="+14%")
        await comm.save(str(raw_mp3))

    try:
        asyncio.run(_tts())
    except Exception:
        asyncio.run(_synthesize_scene(full_text, "en-US-ChristopherNeural", raw_mp3))

    voice_wav = public_dir / "voice.wav"
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(raw_mp3),
            "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
            "-ar", "48000", "-ac", "1", str(voice_wav),
        ],
        check=True, capture_output=True, text=True,
    )

    model = WhisperModel("small.en", device="cpu", compute_type="int8")
    segments, _ = model.transcribe(str(voice_wav), word_timestamps=True)
    words = []
    for seg in segments:
        for w in (seg.words or []):
            words.append({"w": w.word.strip(), "s": round(w.start, 3), "e": round(w.end, 3)})

    words_json = work_dir / "words.json"
    words_json.write_text(json.dumps(words, indent=1), encoding="utf-8")
    return voice_wav, words_json


def _write_story_files(plan: AnimatedShortPlan, video_id: str, story_dir: Path, voice_wav: Path, words_json: Path) -> None:
    """Write script.txt, timeline.ts, look.ts, solids.ts, set.tsx, stage.ts, takes.ts, and tsconfig.json."""
    script_txt = story_dir / "script.txt"
    script_txt.write_text(
        "\n".join(f"[{re.sub(r'[^a-zA-Z0-9_]', '', b.shot_id)}] {b.narration.strip()}" for b in plan.beats),
        encoding="utf-8",
    )

    subprocess.run(
        [
            "python", str(CODE_DIR / "src/engine/tools/timeline.py"),
            str(script_txt), str(words_json), str(voice_wav), str(story_dir / "timeline.ts"),
        ],
        check=True, capture_output=True, text=True,
    )

    (story_dir / "tsconfig.json").write_text(
        '{"extends": "../../../tsconfig.json", "compilerOptions": {"paths": {"@story/*": ["./*"]}, "noEmit": true}, "include": ["../../engine/**/*", "./**/*", "../../Root.tsx", "../../index.ts"]}\n',
        encoding="utf-8",
    )

    (story_dir / "look.ts").write_text(
        "import type {Tod} from '../../engine/look/look';\n"
        "export const TOD: [number, Tod][] = [[0, 'day']];\n"
        "export const INTERIOR = {shots: [] as string[], centre: [0, 2] as [number, number], pool: [0, 0, 0] as [number, number, number], lamp: [0, 2.9, 1.8] as [number, number, number], lampPt: [0, 2.8, 1.8] as [number, number, number], cool: [0, 2.5, 2.2] as [number, number, number], warm: [0, 2.9, 1.8] as [number, number, number]};\n"
        "export const MOOD = (_f: number) => 0;\n",
        encoding="utf-8",
    )

    (story_dir / "solids.ts").write_text(
        "import {townSolids} from '../../engine/kits/downtown/townData';\n"
        "type Box = [number, number, number, number, number, number, string];\n"
        "export const SOLIDS: Box[] = [...townSolids()];\n"
        "export const LOGIC_SOLIDS: Box[] = townSolids().filter((b) => b[2] < 1.0 && !b[6].startsWith('far car'));\n"
        "export const GATE_WAIVERS: {key: string; kind: string; why: string}[] = [];\n",
        encoding="utf-8",
    )

    town_jsx = "<Town tod={tod} /><StreetClock hours={10} />{st.cars.map((c, i) => <Car key={i} c={c} />)}" if plan.use_downtown_street else ""
    (story_dir / "set.tsx").write_text(
        f"""import React, {{useMemo}} from 'react';
import * as THREE from 'three';
import type {{Tod}} from '../../engine/look/look';
import {{LOOK_RAMP as ramp, lookToon}} from '../../engine/look/look';
import {{drawTiles, drawWood}} from '../../engine/look/draw';
import {{Town, StreetClock}} from '../../engine/kits/downtown/town';
import {{Car}} from '../../engine/kits/downtown/street';
import type {{Stage}} from './stage';

export const AUDIO: {{voice: string | null; bed: string | null}} = {{
  voice: '{video_id}/voice.wav',
  bed: '{video_id}/bed.wav',
}};

export function useSetData() {{
  return useMemo(() => ({{
    floor: lookToon({{color: '{plan.floor_hex}', gradientMap: ramp, map: drawTiles(4, 3)}}),
    wall: lookToon({{color: '{plan.wall_hex}', gradientMap: ramp}}),
    wood: lookToon({{color: '#6b331c', gradientMap: ramp, map: drawWood()}}),
    accent: lookToon({{color: '{plan.accent_hex}', gradientMap: ramp}}),
    metal: lookToon({{color: '#d49024', gradientMap: ramp}}),
    ink: new THREE.MeshBasicMaterial({{color: '#241726'}}),
  }}), []);
}}

type Mats = ReturnType<typeof useSetData>;
type P = {{d: Mats; f: number; st: Stage; cam: THREE.Vector3; vel: (THREE.Vector3 | null)[]; tod: Tod}};

export const SetBefore: React.FC<P> = ({{d, st, tod}}) => (
  <>
    {town_jsx}
    <mesh position={{[0, 0.004, 1.65]}} rotation={{[-Math.PI / 2, 0, 0]}} receiveShadow material={{d.floor}}>
      <planeGeometry args={{[8.1, 4.9]}} />
    </mesh>
    <mesh position={{[0, 1.8, 0.2]}} receiveShadow material={{d.wall}}>
      <boxGeometry args={{[8.1, 3.6, 0.16]}} />
    </mesh>
    <mesh position={{[0, 0.5, 0.29]}} receiveShadow material={{d.wood}}>
      <boxGeometry args={{[8.1, 1.0, 0.05]}} />
    </mesh>
    {plan.custom_props_jsx}
  </>
);
export const SetAfter: React.FC<P> = () => null;
""",
        encoding="utf-8",
    )

    cases = []
    takes = []
    for b in plan.beats:
        sid = re.sub(r"[^a-zA-Z0-9_]", "", b.shot_id)
        pushes = []
        for ch in b.characters:
            who = re.sub(r"[^a-z0-9_]", "", ch.who.lower()) or "youngman"
            act = ch.act if ch.act in VALID_ACTS else "idle"
            expr = ch.expr if ch.expr in VALID_EXPRS else "neutral"
            pushes.append(f"P.push({{who: '{who}', p: [{ch.x}, 0, {ch.z}], act: '{act}', expr: '{expr}', gaze: 'cam'}});")
        cases.append(f"    case '{sid}': {' '.join(pushes)} break;")
        subj = re.sub(r"[^a-z0-9_]", "", b.camera_subject.lower()) or "youngman"
        shot_sz = b.shot_size if b.shot_size in {"FS", "MS", "MCU"} else "MS"
        angle = max(-20, min(20, b.angle))
        elev = max(2, min(20, b.elev))
        takes.append(f"  {{name: '{sid}', why: '{sid}', keys: [K(R.{sid}, '{subj}', '{shot_sz}', {angle}, {elev}, 42, {{push: 1.03}})]}},")

    (story_dir / "stage.ts").write_text(
        "import {TOTAL, shotAt} from '../../engine/core/clock';\n"
        "import {autoGaze} from '../../engine/core/staging';\n"
        "import {PersonP} from '../../engine/chars/rig';\n"
        "import type {CarP, MeterP, Things} from '../../engine/kits/downtown/street';\n"
        "import type {CartP} from '../../engine/kits/grocery/store';\n"
        "export {TOTAL, shotAt};\n"
        "export type Stage = {people: PersonP[]; carts: CartP[]; extra: string[]; cars: CarP[]; meters: MeterP[]; things: Things; clock: number; nStoryCars: number};\n"
        "export function stage(f: number): Stage {\n"
        "  const s = shotAt(f), P: PersonP[] = [], K: CarP[] = [{p: [6.75, 0, 9.45], ry: Math.PI, col: '#2f4f6a'}], Mt: MeterP[] = [];\n"
        "  switch (s.name) {\n"
        + "\n".join(cases)
        + "\n  }\n  autoGaze(P, Mt);\n"
        "  return {people: P, carts: [], extra: [], cars: K, meters: Mt, things: {}, clock: 10 + f / 3600, nStoryCars: K.length};\n}\n",
        encoding="utf-8",
    )

    (story_dir / "takes.ts").write_text(
        "import {K, type Take, type Kick, type Whip, type Flash, type Props} from '../../engine/camera/takes_api';\n"
        "import {SHOT_REAL as R} from './timeline';\n"
        "export const PROPS: Props = {};\n"
        "export const TAKES: Take[] = [\n"
        + "\n".join(takes)
        + "\n];\nexport const KICKS: Kick[] = [];\nexport const WHIPS: Whip[] = [];\nexport const FLASHES: Flash[] = [];\n",
        encoding="utf-8",
    )


def _generate_music_bed(video_id: str, timeline_path: Path, voice_wav: Path, bed_wav: Path) -> None:
    """Generate a simple ducked procedural music bed using numpy/scipy."""
    import numpy as np
    from scipy import signal
    from scipy.io import wavfile

    sr = 48000
    tl = timeline_path.read_text(encoding="utf-8")
    words = json.loads(re.search(r"WORDS_REAL[^=]*= (\[.*?\]);", tl, re.S).group(1))
    end = words[-1][2] + 0.35
    dur = end + 0.5
    n = int(dur * sr)
    t = np.arange(n) / sr
    # Soft warm lo-fi pad + pulse
    m = 0.25 * np.sin(2 * np.pi * 220 * t) + 0.18 * np.sin(2 * np.pi * 261.63 * t) + 0.12 * np.sin(2 * np.pi * 329.63 * t)
    m *= 0.65 + 0.35 * np.sin(2 * np.pi * (92 / 60) * t)
    v = np.frombuffer(
        subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(voice_wav), "-f", "f32le", "-ac", "1", "-ar", str(sr), "-"],
            capture_output=True, check=True,
        ).stdout,
        dtype=np.float32,
    ).astype(np.float64)
    lev = np.zeros(n)
    lev[: min(n, len(v))] = np.abs(v[:n])
    lev = signal.lfilter([1 - 0.9993], [1, -0.9993], lev)
    lev /= np.percentile(lev, 95) + 1e-9
    m *= 1 - (1 - 10 ** (-7 / 20)) * np.clip(lev * 1.5, 0, 1)
    st = np.stack([m * 0.97, m], 1)
    st *= 10 ** (-13.0 / 20) / (np.abs(st).max() + 1e-12)
    wavfile.write(bed_wav, sr, (st * 32767).astype(np.int16))


def build_animated_short(topic_info: dict, output_path: Path) -> VideoScript:
    """End-to-end animated-shorts-kit build & render returning a VideoScript for YouTube upload."""
    plan = plan_animated_short(topic_info)
    slug = re.sub(r"[^a-z0-9_]", "_", plan.slug.lower()).strip("_") or "short"
    video_id = f"99_{slug}"

    story_dir = CODE_DIR / "src" / "videos" / video_id
    public_dir = CODE_DIR / "public" / video_id
    story_dir.mkdir(parents=True, exist_ok=True)
    public_dir.mkdir(parents=True, exist_ok=True)

    try:
        _register_new_characters(plan.new_characters)
        with tempfile.TemporaryDirectory(prefix="anim_short_") as tmp:
            work_dir = Path(tmp)
            voice_wav, words_json = _generate_audio_and_words(plan, work_dir, public_dir)
            _write_story_files(plan, video_id, story_dir, voice_wav, words_json)
            _generate_music_bed(video_id, story_dir / "timeline.ts", voice_wav, public_dir / "bed.wav")

        env = os.environ.copy()
        env["VIDEO"] = video_id
        env["REMOTION_LOOK"] = "full"

        gates_cmd = ["npx", "tsx", "--tsconfig", f"src/videos/{video_id}/tsconfig.json", "src/engine/check/gates.ts"]
        gates_res = subprocess.run(gates_cmd, cwd=CODE_DIR, env=env)
        if gates_res.returncode != 0:
            logger.warning("gates.ts failed; loosening camera takes to MS/FS (elev=6) and retrying...")
            takes_path = story_dir / "takes.ts"
            safe_takes = []
            for b in plan.beats:
                sid = re.sub(r"[^a-zA-Z0-9_]", "", b.shot_id)
                subj = re.sub(r"[^a-z0-9_]", "", b.camera_subject.lower()) or "youngman"
                safe_takes.append(f"  {{name: '{sid}', why: '{sid}', keys: [K(R.{sid}, '{subj}', 'MS', 0, 6, 44, {{push: 1.02}})]}},")
            takes_path.write_text(
                "import {K, type Take, type Kick, type Whip, type Flash, type Props} from '../../engine/camera/takes_api';\n"
                "import {SHOT_REAL as R} from './timeline';\n"
                "export const PROPS: Props = {};\n"
                "export const TAKES: Take[] = [\n"
                + "\n".join(safe_takes)
                + "\n];\nexport const KICKS: Kick[] = [];\nexport const WHIPS: Whip[] = [];\nexport const FLASHES: Flash[] = [];\n",
                encoding="utf-8",
            )
            subprocess.run(gates_cmd, cwd=CODE_DIR, env=env, check=True)

        out_abs = output_path.resolve()
        out_abs.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["npx", "remotion", "render", "src/index.ts", "Video", str(out_abs), "--codec", "h264", "--concurrency=2"],
            cwd=CODE_DIR, env=env, check=True,
        )
    finally:
        shutil.rmtree(story_dir, ignore_errors=True)
        shutil.rmtree(public_dir, ignore_errors=True)

    return VideoScript(
        title=plan.title,
        description=plan.description,
        tags=plan.tags,
        hook=plan.beats[0].narration,
        scenes=[
            Scene(scene_number=i + 1, narration=b.narration, pexels_query=b.shot_id)
            for i, b in enumerate(plan.beats)
        ],
    )
