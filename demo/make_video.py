"""Turn demo/out/raw.mp4 + events.json into demo/out/codemode-demo.mp4 (1920x1080).

Left: Resolve, cropped from the screen recording. Right: a panel that lights up each step
(dry run, apply, look, roll back) at the moment Claude called that tool.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent / "out"
W, H = 1920, 1080
CROP = (1100, 100, 1840, 1812)   # x, y, w, h in screen pixels: Resolve's viewer, timeline, Console
VIDEO_W = round(CROP[2] * H / CROP[3]) // 2 * 2
PANEL_W = W - VIDEO_W
START_LAG = 0.4                  # ffmpeg starts this long after the event clock
HOLD = 4.0                       # seconds the last frame is held for the end card

REG = "/System/Library/Fonts/Supplemental/Arial.ttf"
BOLD = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
BG, INK, QUIET, DIM, ACCENT = (17, 18, 20), (245, 245, 245), (160, 164, 170), (88, 92, 98), (82, 145, 255)

STEPS = [
    ("Dry run", "Reads the real timeline, changes nothing: 64 clip colours and 3 markers planned"),
    ("Apply", "One Lua program, one call. The timeline is copied first as a safety net"),
    ("Look", "Claude exports frames of its own edit to check it"),
    ("Roll back", "The original timeline is back in one call"),
]


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def wrap(draw: ImageDraw.ImageDraw, text: str, f: ImageFont.FreeTypeFont, width: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=f) <= width:
            line = trial
        else:
            lines.append(line)
            line = word
    return lines + [line]


def panel(active: int, done: bool) -> Image.Image:
    img = Image.new("RGB", (PANEL_W, H), BG)
    d = ImageDraw.Draw(img)
    x, w = 56, PANEL_W - 112
    y = 70
    d.text((x, y), "Code Mode for DaVinci Resolve", font=font(BOLD, 40), fill=INK)
    y += 62
    for ln in wrap(d, "Claude writes one Lua program instead of calling 52 tools", font(REG, 25), w):
        d.text((x, y), ln, font=font(REG, 25), fill=QUIET)
        y += 34
    y += 26
    d.rounded_rectangle((x, y, x + w, y + 128), radius=14, outline=DIM, width=2)
    py = y + 18
    for ln in wrap(d, "“Colour every clip on track 1 by length and mark the 3 longest shots. "
                      "Dry run first, then apply, look, roll back.”", font(REG, 23), w - 40):
        d.text((x + 20, py), ln, font=font(REG, 23), fill=INK)
        py += 31
    y += 170
    for i, (name, desc) in enumerate(STEPS):
        is_active, is_done = i == active, i < active or done
        colour = INK if is_active else (QUIET if is_done else DIM)
        if is_active:
            d.rounded_rectangle((x - 20, y - 14, x + w + 10, y + 112), radius=14, fill=(30, 40, 60))
            d.rectangle((x - 20, y - 14, x - 14, y + 112), fill=ACCENT)
        d.ellipse((x, y, x + 40, y + 40), outline=ACCENT if is_active else colour, width=3)
        if is_done and not is_active:  # Arial has no check glyph: draw the tick
            d.line([(x + 11, y + 21), (x + 18, y + 28), (x + 30, y + 13)], fill=colour, width=4, joint="curve")
        else:
            badge, bf = str(i + 1), font(BOLD, 22)
            d.text((x + 20 - d.textlength(badge, font=bf) / 2, y + 8), badge, font=bf, fill=colour)
        d.text((x + 60, y + 4), name, font=font(BOLD, 30), fill=colour)
        ly = y + 48
        for ln in wrap(d, desc, font(REG, 22), w - 60):
            d.text((x + 60, ly), ln, font=font(REG, 22), fill=colour)
            ly += 29
        y += 140
    if done:
        y += 6
        d.text((x, y), "4 tools instead of 52", font=font(BOLD, 34), fill=INK)
        d.text((x, y + 48), "4.7× fewer input tokens, same accuracy", font=font(REG, 26), fill=INK)
        d.text((x, y + 92), "github.com/tsanirudh/resolve-codemode", font=font(BOLD, 26), fill=ACCENT)
    else:
        for ln in wrap(d, "The dark window inside Resolve is its Console: each program Claude "
                          "writes is typed in there.", font(REG, 21), w):
            d.text((x, y + 10), ln, font=font(REG, 21), fill=DIM)
            y += 28
    return img


def main() -> None:
    events = json.loads((OUT / "events.json").read_text())
    tools = [e for e in events if e["kind"] == "tool"]
    # Each step starts when its tool is called: execute (dry run), execute (apply), look, rollback.
    starts = [e["t"] - START_LAG for e in tools[:4]]
    finish = next(e["t"] for e in events if e["kind"] == "done") - START_LAG
    states = [(-1, False, 0.0, starts[0])]
    for i in range(4):
        states.append((i, False, starts[i], starts[i + 1] if i < 3 else finish))
    duration = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                     "-of", "csv=p=0", str(OUT / "raw.mp4")],
                                    capture_output=True, text=True).stdout)
    states.append((4, True, finish, duration + HOLD + 1))
    inputs, overlays = [], []
    for n, (active, done, a, b) in enumerate(states):
        path = OUT / f"panel_{n}.png"
        panel(active, done).save(path)
        inputs += ["-i", str(path)]
        overlays.append((n + 1, a, b))
    x, y, cw, ch = CROP
    chain = [f"[0:v]crop={cw}:{ch}:{x}:{y},scale={VIDEO_W}:{H},tpad=stop_mode=clone:stop_duration={HOLD},"
             f"pad={W}:{H}:0:0:color=0x111214[base]"]
    last = "base"
    for idx, a, b in overlays:
        chain.append(f"[{last}][{idx}:v]overlay={VIDEO_W}:0:enable='between(t,{a:.2f},{b:.2f})'[v{idx}]")
        last = f"v{idx}"
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(OUT / "raw.mp4"), *inputs,
           "-filter_complex", ";".join(chain), "-map", f"[{last}]", "-r", "30",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-movflags", "+faststart",
           str(OUT / "codemode-demo.mp4")]
    subprocess.run(cmd, check=True)
    print(OUT / "codemode-demo.mp4")


if __name__ == "__main__":
    main()
