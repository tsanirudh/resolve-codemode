"""Turn demo/out/raw.mp4 + events.json into demo/out/codemode-demo.mp4 (1920x1080).

Left: the whole DaVinci Resolve window, so it is recognisable, with two highlights: its viewer
(tagged when the film turns black and white and when the colour comes back) and its Console
(while Claude's Lua is running there). Right: the Claude transcript as it happened: the messages
typed, each tool call with the Lua program Claude wrote, what came back, and Claude's replies.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent / "out"
W, H = 1920, 1080
# Screen-pixel rectangles (x, y, w, h) in the recording. RESOLVE is the Resolve window only:
# anything left of it is another app (and may be private), so it is never shown.
RESOLVE = (256, 104, 2684, 1806)
VIEWER = (1134, 314, 940, 586)
CONSOLE = (2074, 606, 866, 1004)
RW = 1330
RH = round(RESOLVE[3] * RW / RESOLVE[2]) // 2 * 2
RX, RY = 16, 96
SCALE = RW / RESOLVE[2]
PX = RX + RW + 20                 # transcript panel
PW = W - PX - 20
HEAD = 104
START_LAG = 0.4                   # ffmpeg starts this long after the event clock
HOLD = 4.0                        # seconds the last frame is held

REG = "/System/Library/Fonts/Supplemental/Arial.ttf"
BOLD = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
MONO = "/System/Library/Fonts/Menlo.ttc"
BG, INK, QUIET, DIM = (17, 18, 20), (240, 240, 240), (160, 165, 172), (95, 100, 108)
ACCENT, BUBBLE, CODE_BG, OK = (82, 145, 255), (38, 64, 120), (28, 30, 34), (110, 200, 140)
YELLOW = (255, 204, 0)


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def wrap(d: ImageDraw.ImageDraw, text: str, f: ImageFont.FreeTypeFont, width: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if d.textlength(trial, font=f) <= width:
            line = trial
        else:
            if line:
                lines.append(line)
            line = word
    return lines + [line]


def first_sentence(text: str, limit: int = 110) -> str:
    text = re.sub(r"\s+", " ", text.replace("**", "")).strip()
    m = re.match(r"(.+?[.!?])(\s|$)", text)
    s = m.group(1) if m else text
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def on_screen(rect: tuple) -> tuple[int, int, int, int]:
    """A recording rectangle in output-video coordinates."""
    x, y, w, h = rect
    return (round(RX + (x - RESOLVE[0]) * SCALE), round(RY + (y - RESOLVE[1]) * SCALE),
            round(w * SCALE), round(h * SCALE))


def summarise(tool: dict, result: dict) -> str:
    """One line for what a tool call returned."""
    text = result.get("text", "")
    name = tool["name"]
    if name == "search_api":
        hits = re.findall(r'"class":\s*"(\w+)",\s*"method":\s*"(\w+)"', text)[:2]
        return "found " + ", ".join(f"{c}.{m}" for c, m in hits) if hits else "no match"
    if name == "execute":
        # Results are saved cut to 3,000 characters, so read the fields rather than parse JSON.
        m = re.search(r'"change_count":\s*(\d+)', text)
        n = int(m.group(1)) if m else 0
        if re.search(r'"ok":\s*false', text):
            err = re.search(r'"error":\s*"([^"]*)', text)
            return "error: " + first_sentence(err.group(1) if err else "program failed", 70)
        if tool.get("mode") == "apply":
            return f"{n} changes made · snapshot saved"
        return f"{n} changes recorded · nothing touched"
    if name == "look":
        n = result.get("images", 0)
        return f"{n} frame{'s' if n != 1 else ''} returned"
    if name == "rollback":
        return "original timeline restored" if '"ok": true' in text else "rollback failed"
    return first_sentence(text, 70)


def call_line(tool: dict) -> str:
    args = tool.get("input", {})
    if tool["name"] == "search_api":
        return f'search_api("{args.get("query", "")}")'
    if tool["name"] == "execute":
        return f'execute(mode="{args.get("mode", "dry_run")}")'
    if tool["name"] == "look":
        return f"look(seconds={args.get('seconds')})"
    return f"{tool['name']}()"


def build_items(events: list) -> tuple[list, list]:
    """Transcript entries (time, kind, payload) and the (start, end) of each call into Resolve."""
    items, pending, busy = [], [], []
    for e in events:
        if e["kind"] == "message":
            items.append((e["t"], "message", e["text"]))
        elif e["kind"] == "tool":
            items.append((e["t"], "tool", e))
            pending.append(e)
        elif e["kind"] == "result" and pending:
            tool = pending.pop(0)
            items.append((e["t"], "result", summarise(tool, e)))
            if tool["name"] != "search_api":   # search never touches Resolve
                busy.append((tool["t"], e["t"] + 0.4))
        elif e["kind"] == "text":
            items.append((e["t"], "text", first_sentence(e["text"])))
    return items, busy


def render_transcript(items: list) -> tuple[Image.Image, list[int]]:
    """Every entry drawn on one tall canvas; returns it and the bottom y of each entry."""
    canvas = Image.new("RGB", (PW, 6000), BG)
    d = ImageDraw.Draw(canvas)
    y, bottoms = 0, []
    reg, bold, mono = font(REG, 19), font(BOLD, 22), font(MONO, 14)
    for _, kind, payload in items:
        if kind == "message":
            y += 8
            d.text((0, y), "You", font=font(REG, 16), fill=QUIET)
            y += 22
            lines = wrap(d, payload, bold, PW - 40)
            h = 20 + 29 * len(lines)
            d.rounded_rectangle((0, y, PW, y + h), radius=14, fill=BUBBLE)
            for i, ln in enumerate(lines):
                d.text((20, y + 10 + 29 * i), ln, font=bold, fill=INK)
            y += h + 16
        elif kind == "tool":
            d.ellipse((2, y + 7, 12, y + 17), fill=ACCENT)
            d.text((22, y), call_line(payload), font=font(MONO, 17), fill=INK)
            y += 28
            code = payload.get("input", {}).get("code")
            if code:
                lines = []
                for raw in code.splitlines():
                    raw = raw.replace("\t", "  ")
                    while d.textlength(raw, font=mono) > PW - 50:
                        cut = len(raw)
                        while cut and d.textlength(raw[:cut], font=mono) > PW - 50:
                            cut -= 1
                        lines.append(raw[:cut])
                        raw = "    " + raw[cut:]
                    lines.append(raw)
                if len(lines) > 12:
                    lines = lines[:11] + ["  …"]
                h = 16 + 19 * len(lines)
                d.rounded_rectangle((22, y, PW, y + h), radius=8, fill=CODE_BG)
                d.text((PW - 40, y + 6), "Lua", font=font(REG, 13), fill=DIM)
                for i, ln in enumerate(lines):
                    d.text((34, y + 8 + 19 * i), ln, font=mono, fill=(200, 210, 225))
                y += h + 6
        elif kind == "result":
            d.text((22, y), "→ " + payload, font=font(REG, 19), fill=OK)
            y += 30
        elif kind == "text":
            lines = wrap(d, payload, reg, PW - 22)
            for i, ln in enumerate(lines):
                d.text((22, y + 26 * i), ln, font=reg, fill=QUIET)
            y += 26 * len(lines) + 12
        bottoms.append(y)
    return canvas, bottoms


def panel_frame(canvas: Image.Image, bottom: int, end: bool) -> Image.Image:
    img = Image.new("RGB", (PW, H), BG)
    d = ImageDraw.Draw(img)
    d.text((0, 36), "Claude Code", font=font(BOLD, 28), fill=INK)
    d.text((0, 72), "4 tools · Claude writes the Lua", font=font(REG, 18), fill=QUIET)
    d.line((0, HEAD - 2, PW, HEAD - 2), fill=(45, 48, 54), width=2)
    foot = 150 if end else 0
    avail = H - HEAD - 30 - foot
    off = max(0, bottom - avail)
    # Only what has happened so far: never show entries below `bottom`.
    img.paste(canvas.crop((0, off, PW, min(off + avail, bottom))), (0, HEAD + 12))
    if off:  # fade the top edge where entries scroll away
        fade = Image.new("RGBA", (PW, 50))
        fd = ImageDraw.Draw(fade)
        for i in range(50):
            fd.line((0, i, PW, i), fill=(*BG, 255 - i * 5))
        img.paste(fade, (0, HEAD + 12), fade)
    if end:
        y = H - foot
        d.line((0, y, PW, y), fill=(45, 48, 54), width=2)
        d.text((0, y + 18), "You describe it.", font=font(BOLD, 30), fill=INK)
        d.text((0, y + 56), "Claude writes the code.", font=font(BOLD, 30), fill=INK)
        d.text((0, y + 102), "github.com/tsanirudh/resolve-codemode", font=font(BOLD, 18), fill=ACCENT)
    return img


def highlight(rect: tuple, label: str, colour: tuple, path: Path) -> tuple[int, int]:
    """A box round `rect` (output coordinates) with a label chip above it; returns its position."""
    x, y, w, h = rect
    f = font(BOLD, 22)
    chip_w = int(ImageDraw.Draw(Image.new("RGB", (1, 1))).textlength(label, font=f)) + 28
    pad, chip_h = 4, 38
    img = Image.new("RGBA", (max(w, chip_w) + 2 * pad, h + chip_h + 2 * pad), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((pad, chip_h + pad, pad + w, chip_h + pad + h), radius=6, outline=colour, width=4)
    d.rounded_rectangle((pad, 0, pad + chip_w, chip_h - 4), radius=8, fill=colour)
    d.text((pad + 14, 6), label, font=f, fill=(15, 15, 15))
    img.save(path)
    return x - pad, y - chip_h - pad


def main() -> None:
    events = json.loads((OUT / "events.json").read_text())
    for e in events:
        e["t"] = max(0.0, e["t"] - START_LAG)
    items, busy = build_items(events)
    canvas, bottoms = render_transcript(items)
    duration = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                     "-of", "csv=p=0", str(OUT / "raw.mp4")],
                                    capture_output=True, text=True).stdout)
    total = duration + HOLD
    texts = " ".join(e.get("text", "") for e in events if e["kind"] in ("text", "result"))
    m = re.search(r'"change_count":\s*(\d+)', texts) or re.search(r"(\d+)\s+clips", texts)
    clips = m.group(1) if m else "all"
    end_at = max(e["t"] for e in events if e["kind"] == "done") + 0.8

    layers = []   # (png path, x, y, start, end)
    starts = [t for t, _, _ in items]
    for i in range(len(items) + 1):
        a = 0.0 if i == 0 else starts[i - 1]
        b = starts[i] if i < len(items) else end_at
        p = OUT / f"panel_{i}.png"
        panel_frame(canvas, bottoms[i - 1] if i else 0, False).save(p)
        layers.append((p, PX, 0, a, b))
    p = OUT / "panel_end.png"
    panel_frame(canvas, bottoms[-1], True).save(p)
    layers.append((p, PX, 0, end_at, total + 1))

    def finished(match) -> float:
        """When the first call matching `match` returned: that is when the viewer has changed."""
        i = next(i for i, e in enumerate(events) if e["kind"] == "tool" and match(e))
        return next(e["t"] for e in events[i:] if e["kind"] == "result") + 0.3
    apply_t = finished(lambda e: e.get("mode") == "apply")
    undo_t = next((finished(lambda e: e["name"] == "rollback")
                   for e in events if e["kind"] == "tool" and e["name"] == "rollback"), total)
    vbox = on_screen(VIEWER)
    for n, (text, colour, a, b) in enumerate([
            (f"Black and white: all {clips} clips", YELLOW, apply_t, undo_t),
            ("Colour is back", OK, undo_t, total + 1)]):
        p = OUT / f"viewer_{n}.png"
        layers.append((p, *highlight(vbox, text, colour, p), a, b))
    p = OUT / "console.png"
    cx, cy = highlight(on_screen(CONSOLE), "Resolve's Console: Claude's Lua runs here", ACCENT, p)
    for a, b in busy:
        layers.append((p, cx, cy, a, b))
    p = OUT / "label.png"
    lab = Image.new("RGBA", (RW, 60), (0, 0, 0, 0))
    ld = ImageDraw.Draw(lab)
    ld.text((0, 6), "DaVinci Resolve", font=font(BOLD, 30), fill=INK)
    ld.text((ld.textlength("DaVinci Resolve", font=font(BOLD, 30)) + 14, 15),
            "free version, live on my road-trip edit", font=font(REG, 20), fill=QUIET)
    lab.save(p)
    layers.append((p, RX, RY - 64, 0.0, total + 1))

    x, y, cw, ch = RESOLVE
    chain = [f"[0:v]crop={cw}:{ch}:{x}:{y},scale={RW}:{RH},tpad=stop_mode=clone:stop_duration={HOLD},"
             f"pad={W}:{H}:{RX}:{RY}:color=0x111214[base]"]
    inputs, last = [], "base"
    for i, (path, lx, ly, a, b) in enumerate(layers, start=1):
        inputs += ["-i", str(path)]
        chain.append(f"[{last}][{i}:v]overlay={lx}:{ly}:enable='between(t,{a:.2f},{b:.2f})'[l{i}]")
        last = f"l{i}"
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(OUT / "raw.mp4"), *inputs,
           "-filter_complex", ";".join(chain), "-map", f"[{last}]", "-r", "30",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "19", "-movflags", "+faststart",
           str(OUT / "codemode-demo.mp4")]
    subprocess.run(cmd, check=True)
    print(OUT / "codemode-demo.mp4", f"{total:.1f}s", len(items), "transcript entries")


if __name__ == "__main__":
    main()
