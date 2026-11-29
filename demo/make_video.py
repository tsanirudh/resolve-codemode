"""Turn demo/out/raw.mp4 + events.json into demo/out/codemode-demo.mp4 (1920x1080).

Left: Resolve's viewer, cropped large from the screen recording, with a plain status line under
it. Right: the messages a person typed and, under each, what Claude did, in plain words, lit up
at the moment it happened. Made for people who have never opened an editing app.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent / "out"
W, H = 1920, 1080
VIEWER = (1135, 315, 930, 542)   # x, y, w, h of Resolve's viewer in screen pixels
VW = 1260
VH = round(VIEWER[3] * VW / VIEWER[2]) // 2 * 2
VX, VY = 40, 150
PX = VX + VW + 40                 # panel left edge
PW = W - PX
START_LAG = 0.4                   # ffmpeg starts this long after the event clock
HOLD = 4.0                        # seconds the last frame is held for the end card
EFFECT_DELAY = 1.2                # the viewer redraws about this long after a call starts

REG = "/System/Library/Fonts/Supplemental/Arial.ttf"
BOLD = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
BG, INK, QUIET, DIM = (17, 18, 20), (245, 245, 245), (165, 170, 176), (90, 94, 100)
ACCENT, BUBBLE, ACTIVE = (82, 145, 255), (38, 64, 120), (30, 40, 60)


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def wrap(d: ImageDraw.ImageDraw, text: str, f: ImageFont.FreeTypeFont, width: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if d.textlength(trial, font=f) <= width:
            line = trial
        else:
            lines.append(line)
            line = word
    return lines + [line]


def describe(e: dict, clips: str) -> str | None:
    """What a tool call means, for someone who has never opened Resolve."""
    if e["name"] == "search_api":
        return "Looks up how DaVinci Resolve does it"
    if e["name"] == "execute":
        return (f"Changes all {clips} clips in one go" if e.get("mode") == "apply"
                else f"Plans it first: {clips} clips, nothing touched yet")
    if e["name"] == "look":
        return "Checks a frame of the result"
    if e["name"] == "rollback":
        return "Puts the original colours back"
    return None


def timeline_items(events: list) -> tuple[list, str]:
    texts = " ".join(e.get("text", "") for e in events if e["kind"] == "text")
    m = re.search(r"(\d+)\s+(?:of \d+ )?clips", texts)
    clips = m.group(1) if m else "the"
    items = []   # (time, kind, text): kind = message | step
    for e in events:
        if e["kind"] == "message":
            items.append((e["t"], "message", e["text"]))
        elif e["kind"] == "tool":
            words = describe(e, clips)
            if words and not (items and items[-1][2] == words):
                items.append((e["t"], "step", words))
    return items, clips


def panel(items: list, n: int, end: bool) -> Image.Image:
    img = Image.new("RGBA", (PW, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    w = PW - 40
    y = 60
    for ln in wrap(d, "Edit video by describing it", font(BOLD, 40), w):
        d.text((0, y), ln, font=font(BOLD, 40), fill=INK)
        y += 50
    for ln in wrap(d, "Claude + DaVinci Resolve. No editing skills needed.", font(REG, 24), w):
        d.text((0, y + 4), ln, font=font(REG, 24), fill=QUIET)
        y += 32
    y += 36
    for i, (_, kind, text) in enumerate(items[:n]):
        latest = i == n - 1 and not end
        if kind == "message":
            f = font(BOLD, 26)
            lines = wrap(d, text, f, w - 60)
            bh = 26 + 34 * len(lines)
            d.text((0, y), "You", font=font(REG, 18), fill=QUIET)
            y += 26
            d.rounded_rectangle((0, y, w, y + bh), radius=18, fill=BUBBLE)
            ly = y + 13
            for ln in lines:
                d.text((22, ly), ln, font=f, fill=INK)
                ly += 34
            y += bh + 22
        else:
            f = font(REG, 23)
            lines = wrap(d, text, f, w - 56)
            bh = 16 + 30 * len(lines)
            if latest:
                d.rounded_rectangle((0, y - 6, w, y + bh), radius=12, fill=ACTIVE)
                d.rectangle((0, y - 6, 5, y + bh), fill=ACCENT)
            colour = INK if latest else QUIET
            cx, cy = 26, y + 7 + 15
            if latest:
                d.ellipse((cx - 7, cy - 7, cx + 7, cy + 7), fill=ACCENT)
            else:  # done: a small tick
                d.line([(cx - 8, cy), (cx - 2, cy + 6), (cx + 9, cy - 7)], fill=QUIET, width=3, joint="curve")
            ly = y + 7
            for ln in lines:
                d.text((48, ly), ln, font=f, fill=colour)
                ly += 30
            y += bh + 14
    if end:
        y += 24
        d.text((0, y), "You describe it.", font=font(BOLD, 36), fill=INK)
        d.text((0, y + 46), "Claude does the editing.", font=font(BOLD, 36), fill=INK)
        d.text((0, y + 104), "github.com/tsanirudh/resolve-codemode", font=font(BOLD, 24), fill=ACCENT)
    return img


def status_bar(text: str) -> Image.Image:
    img = Image.new("RGBA", (VW, 90), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    f = font(BOLD, 40)
    d.text(((VW - d.textlength(text, font=f)) / 2, 22), text, font=f, fill=INK)
    return img


def main() -> None:
    events = json.loads((OUT / "events.json").read_text())
    for e in events:
        e["t"] = max(0.0, e["t"] - START_LAG)
    items, clips = timeline_items(events)
    duration = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                     "-of", "csv=p=0", str(OUT / "raw.mp4")],
                                    capture_output=True, text=True).stdout)
    total = duration + HOLD
    last_done = max(e["t"] for e in events if e["kind"] == "done")
    end_at = last_done + 1.0
    # Panel states: one per item, then the end card.
    states = [(items[i][0], items[i + 1][0] if i + 1 < len(items) else end_at, i + 1, False)
              for i in range(len(items))]
    states.insert(0, (0.0, items[0][0], 0, False))
    states.append((end_at, total + 1, len(items), True))
    # Status line under the viewer, driven by when the change and the undo took effect.
    apply_t = next(e["t"] for e in events if e["kind"] == "tool" and e.get("mode") == "apply")
    undo_t = next((e["t"] for e in events if e["kind"] == "tool" and e["name"] == "rollback"), total)
    status = [("Original colours", 0.0, apply_t + EFFECT_DELAY),
              (f"Black and white: all {clips} clips", apply_t + EFFECT_DELAY, undo_t + EFFECT_DELAY),
              ("Colour is back", undo_t + EFFECT_DELAY, total + 1)]

    inputs, layers = [], []
    for n, (a, b, count, end) in enumerate(states):
        p = OUT / f"panel_{n}.png"
        panel(items, count, end).save(p)
        inputs += ["-i", str(p)]
        layers.append((PX, 0, a, b))
    for n, (text, a, b) in enumerate(status):
        p = OUT / f"status_{n}.png"
        status_bar(text).save(p)
        inputs += ["-i", str(p)]
        layers.append((VX, VY + VH + 18, a, b))
    label = OUT / "label.png"
    lab = Image.new("RGBA", (VW, 50), (0, 0, 0, 0))
    ImageDraw.Draw(lab).text((0, 8), "DaVinci Resolve, live on my road-trip edit", font=font(REG, 24), fill=QUIET)
    lab.save(label)
    inputs += ["-i", str(label)]
    layers.append((VX, VY - 50, 0.0, total + 1))

    x, y, cw, ch = VIEWER
    chain = [f"[0:v]crop={cw}:{ch}:{x}:{y},scale={VW}:{VH},tpad=stop_mode=clone:stop_duration={HOLD},"
             f"pad={W}:{H}:{VX}:{VY}:color=0x111214[base]"]
    last = "base"
    for i, (lx, ly, a, b) in enumerate(layers, start=1):
        chain.append(f"[{last}][{i}:v]overlay={lx}:{ly}:enable='between(t,{a:.2f},{b:.2f})'[l{i}]")
        last = f"l{i}"
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(OUT / "raw.mp4"), *inputs,
           "-filter_complex", ";".join(chain), "-map", f"[{last}]", "-r", "30",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "19", "-movflags", "+faststart",
           str(OUT / "codemode-demo.mp4")]
    subprocess.run(cmd, check=True)
    print(OUT / "codemode-demo.mp4", f"{total:.1f}s")


if __name__ == "__main__":
    main()
