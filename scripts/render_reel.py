#!/usr/bin/env python3
"""
YKWHAT Reel Renderer v0.2

Creates a clean 9:16 political Reel from:
- Gemini TTS WAV (voiceover)
- Script pack (hook + scenes + on-screen text)

Pipeline:
1. Generate dark text-card frames (Pillow)
2. Create ASS subtitles from scene timings / full voiceover
3. Assemble with FFmpeg (9:16, 30fps, burned subtitles)

Usage (local test):
  python scripts/render_reel.py --wav voice.wav --pack pack.json --out output/reel.mp4

Usage (GitHub Action):
  The workflow will pass the paths after downloading from Drive.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    print("Pillow is required. Run: pip install Pillow")
    sys.exit(1)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
WIDTH = 1080
HEIGHT = 1920
FPS = 30
BG_COLOR = (12, 12, 18)          # near-black
ACCENT = (0, 200, 255)           # cyan accent line
TEXT_COLOR = (245, 245, 245)
MUTED = (160, 160, 170)
HOOK_BG = (18, 22, 32)

OUTPUT_DIR = Path("output")
OUTPUT_DIR.mkdir(exist_ok=True)


def load_pack(path: Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data


def get_font(size: int, bold: bool = False):
    """Try common fonts, fall back to default."""
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold else "/System/Library/Fonts/Supplemental/Arial.ttf",
    ]
    for c in candidates:
        if os.path.exists(c):
            try:
                return ImageFont.truetype(c, size)
            except Exception:
                pass
    return ImageFont.load_default()


def wrap_text(text: str, font, max_width: int, draw: ImageDraw.ImageDraw) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for w in words:
        test = (current + " " + w).strip()
        bbox = draw.textbbox((0, 0), test, font=font)
        if bbox[2] - bbox[0] <= max_width:
            current = test
        else:
            if current:
                lines.append(current)
            current = w
    if current:
        lines.append(current)
    return lines or [""]


def make_text_card(
    title: str,
    body: str = "",
    footer: str = "YKWHAT",
    duration_sec: float = 4.0,
) -> Image.Image:
    """Create one 9:16 text card."""
    img = Image.new("RGB", (WIDTH, HEIGHT), BG_COLOR)
    draw = ImageDraw.Draw(img)

    # Top accent bar
    draw.rectangle([0, 0, WIDTH, 12], fill=ACCENT)

    title_font = get_font(64, bold=True)
    body_font = get_font(42)
    footer_font = get_font(28)

    # Title
    title_lines = wrap_text(title.upper(), title_font, WIDTH - 120, draw)
    y = 280
    for line in title_lines[:4]:
        bbox = draw.textbbox((0, 0), line, font=title_font)
        tw = bbox[2] - bbox[0]
        draw.text(((WIDTH - tw) // 2, y), line, font=title_font, fill=TEXT_COLOR)
        y += 78

    # Divider
    y += 30
    draw.rectangle([WIDTH // 2 - 80, y, WIDTH // 2 + 80, y + 4], fill=ACCENT)
    y += 50

    # Body
    if body:
        body_lines = wrap_text(body, body_font, WIDTH - 140, draw)
        for line in body_lines[:8]:
            bbox = draw.textbbox((0, 0), line, font=body_font)
            tw = bbox[2] - bbox[0]
            draw.text(((WIDTH - tw) // 2, y), line, font=body_font, fill=MUTED)
            y += 54

    # Footer
    draw.text((60, HEIGHT - 90), footer, font=footer_font, fill=ACCENT)
    draw.text((WIDTH - 200, HEIGHT - 90), "@ykwhat.yc", font=footer_font, fill=MUTED)

    return img


def make_hook_card(hook: str) -> Image.Image:
    """Bigger, more impactful first card."""
    img = Image.new("RGB", (WIDTH, HEIGHT), HOOK_BG)
    draw = ImageDraw.Draw(img)

    draw.rectangle([0, 0, WIDTH, 16], fill=ACCENT)
    draw.rectangle([0, HEIGHT - 16, WIDTH, HEIGHT], fill=ACCENT)

    font = get_font(72, bold=True)
    lines = wrap_text(hook, font, WIDTH - 100, draw)

    total_h = len(lines) * 90
    y = (HEIGHT - total_h) // 2 - 40

    for line in lines[:5]:
        bbox = draw.textbbox((0, 0), line, font=font)
        tw = bbox[2] - bbox[0]
        draw.text(((WIDTH - tw) // 2, y), line, font=font, fill=TEXT_COLOR)
        y += 90

    brand = get_font(32)
    draw.text((60, HEIGHT - 120), "YKWHAT", font=brand, fill=ACCENT)

    return img


def create_ass_subtitles(scenes: list[dict], total_duration: float, out_path: Path) -> None:
    """Write a simple ASS subtitle file from scenes."""
    header = """[Script Info]
Title: YKWHAT Reel
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,DejaVu Sans,48,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,3,1,2,40,40,120,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    def sec_to_ass(t: float) -> str:
        h = int(t // 3600)
        m = int((t % 3600) // 60)
        s = t % 60
        return f"{h:01d}:{m:02d}:{s:05.2f}"

    events = []
    t = 0.0
    for sc in scenes:
        text = str(sc.get("voiceover") or sc.get("on_screen_text") or "").strip()
        dur = float(sc.get("seconds") or 4.0)
        if not text:
            t += dur
            continue
        # Escape ASS special chars
        text = text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
        start = sec_to_ass(t)
        end = sec_to_ass(t + dur)
        events.append(f"Dialogue: 0,{start},{end},Default,,0,0,0,,{text}")
        t += dur

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(header)
        f.write("\n".join(events))
        f.write("\n")


def render(
    wav_path: Path,
    pack: dict[str, Any],
    out_mp4: Path,
    work_dir: Path,
) -> None:
    """Full render pipeline."""
    work_dir.mkdir(parents=True, exist_ok=True)

    hook = str(pack.get("hook") or "YKWHAT").strip()
    scenes = pack.get("scenes") or []
    if not scenes and pack.get("voiceover"):
        # Fallback: single long scene from full voiceover
        scenes = [{"n": 1, "seconds": 40, "voiceover": pack["voiceover"], "on_screen_text": hook}]

    # 1. Generate cards
    cards_dir = work_dir / "cards"
    cards_dir.mkdir(exist_ok=True)

    card_files: list[tuple[Path, float]] = []

    # Hook card (first 3–4s)
    hook_img = make_hook_card(hook)
    hook_path = cards_dir / "000_hook.png"
    hook_img.save(hook_path)
    card_files.append((hook_path, 3.5))

    # Scene cards
    for i, sc in enumerate(scenes):
        title = str(sc.get("on_screen_text") or sc.get("voiceover") or "").strip()
        if not title:
            continue
        # Keep title short for card
        short = title if len(title) < 90 else title[:87] + "..."
        body = str(sc.get("visual_description") or "").strip()[:120]
        img = make_text_card(short, body=body)
        p = cards_dir / f"{i+1:03d}_scene.png"
        img.save(p)
        dur = float(sc.get("seconds") or 4.0)
        card_files.append((p, max(2.5, min(dur, 6.0))))

    if len(card_files) < 2:
        # Safety: at least one more card
        img = make_text_card("YKWHAT", body="Political clarity, one reel at a time.")
        p = cards_dir / "001_fallback.png"
        img.save(p)
        card_files.append((p, 4.0))

    # 2. Create video from cards (no audio yet)
    list_file = work_dir / "cards.txt"
    with open(list_file, "w", encoding="utf-8") as f:
        for p, dur in card_files:
            f.write(f"file '{p.resolve()}'\n")
            f.write(f"duration {dur:.3f}\n")
        # Last frame needs to be repeated for concat demuxer
        f.write(f"file '{card_files[-1][0].resolve()}'\n")

    silent_video = work_dir / "silent.mp4"
    cmd1 = [
        "ffmpeg", "-y",
        "-f", "concat", "-safe", "0", "-i", str(list_file),
        "-vf", f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,fps={FPS}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(FPS),
        str(silent_video),
    ]
    print("[render] Building silent video from text cards...")
    subprocess.run(cmd1, check=True, capture_output=True)

    # 3. Subtitles
    ass_path = work_dir / "subs.ass"
    total_est = sum(d for _, d in card_files)
    create_ass_subtitles(scenes, total_est, ass_path)

    # 4. Mux audio + burn subtitles
    print("[render] Adding voiceover + burning subtitles...")
    cmd2 = [
        "ffmpeg", "-y",
        "-i", str(silent_video),
        "-i", str(wav_path),
        "-vf", f"ass={ass_path}",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k",
        "-shortest",
        "-movflags", "+faststart",
        str(out_mp4),
    ]
    result = subprocess.run(cmd2, capture_output=True, text=True)
    if result.returncode != 0:
        # Fallback without ASS if fontconfig issues
        print("[render] ASS burn failed, trying without subtitles...")
        cmd3 = [
            "ffmpeg", "-y",
            "-i", str(silent_video),
            "-i", str(wav_path),
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k",
            "-shortest",
            "-movflags", "+faststart",
            str(out_mp4),
        ]
        subprocess.run(cmd3, check=True)

    print(f"[render] Done → {out_mp4}")


def main() -> int:
    parser = argparse.ArgumentParser(description="YKWHAT 9:16 Reel Renderer")
    parser.add_argument("--wav", required=True, help="Path to Gemini TTS WAV")
    parser.add_argument("--pack", required=True, help="Path to script pack JSON")
    parser.add_argument("--out", default="output/reel.mp4", help="Output MP4 path")
    parser.add_argument("--work", default="output/work", help="Temp work directory")
    args = parser.parse_args()

    wav = Path(args.wav)
    pack_path = Path(args.pack)
    out = Path(args.out)
    work = Path(args.work)

    if not wav.exists():
        print(f"WAV not found: {wav}")
        return 1
    if not pack_path.exists():
        print(f"Pack JSON not found: {pack_path}")
        return 1

    pack = load_pack(pack_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    render(wav, pack, out, work)
    print("SUCCESS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
