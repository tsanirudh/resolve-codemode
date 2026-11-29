"""Turn demo/out/raw.mp4 + events.json into demo/out/codemode-demo.mp4 (1920x1080).

Left: Resolve's viewer, cropped large, with a plain status line and, at the end, the takeaway.
Right: the Claude transcript as it happened: the messages typed, each tool call with the Lua
program Claude wrote, what came back, and Claude's replies. It scrolls to keep the latest in view.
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
VW = 1080
VH = round(VIEWER[3] * VW / VIEWER[2]) // 2 * 2
VX, VY = 32, 150
PX = VX + VW + 32                 # transcript panel
PW = W - PX - 32
HEAD = 118                        # panel header height
START_LAG = 0.4                   # ffmpeg starts this long after the event clock
HOLD = 4.0                        # seconds the last frame is held
EFFECT_DELAY = 1.2                # the viewer redraws about this long after a call starts

REG = "/System/Library/Fonts/Supplemental/Arial.ttf"
BOLD = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
MONO = "/System/Library/Fonts/Menlo.ttc"
BG, INK, QUIET, DIM = (17, 18, 20), (240, 240, 240), (160, 165, 172), (95, 100, 108)
ACCENT, BUBBLE, CODE_BG, OK = (82, 145, 255), (38, 64, 120), (28, 30, 34), (110, 200, 140)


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


def summarise(tool: dict, result: dict) -> str:
    """One line for what a tool call returned."""
    text = result.get("text", "")
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    name = tool["name"]
    if name == "search_api" and isinstance(data, dict):
        hits = [f"{r['class']}.{r['method']}" for r in data.get("results", [])[:2]]
        return "found " + ", ".join(hits) if hits else "no match"
    if name == "execute":
        # Results are saved cut to 3,000 characters, so read the fields rather than parse JSON.
        m = re.search(r'"change_count":\s*(\d+)', text)
        n = int(m.group(1)) if m else 0
        if re.search(r'"ok":\s*false', text):
            err = re.search(r'"error":\s*"([^"]*)', text)
            return "error: " + first_sentence(err.group(1) if err else "program failed", 70)
        if tool.get("mode") == "apply":
            return f"{n} changes made · timeline snapshot saved"
        return f"{n} changes recorded · nothing touched"
    if name == "look":
        n = result.get("images", 0)
        return f"{n} frame{'s' if n != 1 else ''} returned"
    if name == "rollback" and isinstance(data, dict):
        return "original timeline restored" if data.get("ok") else "rollback failed"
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


def build_items(events: list) -> list:
    """Transcript entries in order: (time, kind, payload)."""
    items, pending = [], []
    for e in events:
        if e["kind"] == "message":
            items.append((e["t"], "message", e["text"]))
        elif e["kind"] == "tool":
            items.append((e["t"], "tool", e))
            pending.append(e)
        elif e["kind"] == "result" and pending:
            tool = pending.pop(0)
            items.append((e["t"], "result", summarise(tool, e)))
        elif e["kind"] == "text":
            items.append((e["t"], "text", first_sentence(e["text"])))
    return items


def render_transcript(items: list) -> tuple[Image.Image, list[int]]:
    """Every entry drawn on one tall canvas; returns it and the bottom y of each entry."""
    canvas = Image.new("RGB", (PW, 6000), BG)
    d = ImageDraw.Draw(canvas)
    y, bottoms = 0, []
    reg, bold, mono = font(REG, 22), font(BOLD, 24), font(MONO, 17)
    for _, kind, payload in items:
        if kind == "message":
            y += 10
            d.text((0, y), "You", font=font(REG, 17), fill=QUIET)
            y += 24
            lines = wrap(d, payload, bold, PW - 44)
            h = 22 + 32 * len(lines)
            d.rounded_rectangle((0, y, PW, y + h), radius=16, fill=BUBBLE)
            for i, ln in enumerate(lines):
                d.text((22, y + 11 + 32 * i), ln, font=bold, fill=INK)
            y += h + 18
        elif kind == "tool":
            d.ellipse((2, y + 8, 14, y + 20), fill=ACCENT)
            d.text((26, y), call_line(payload), font=font(MONO, 20), fill=INK)
            y += 34
            code = payload.get("input", {}).get("code")
            if code:
                lines = []
                for raw in code.splitlines():
                    raw = raw.replace("\t", "  ")
                    while d.textlength(raw, font=mono) > PW - 60:
                        cut = len(raw)
                        while cut and d.textlength(raw[:cut], font=mono) > PW - 60:
                            cut -= 1
                        lines.append(raw[:cut])
                        raw = "    " + raw[cut:]
                    lines.append(raw)
                if len(lines) > 11:
                    lines = lines[:10] + ["  …"]
                h = 20 + 23 * len(lines)
                d.rounded_rectangle((26, y, PW, y + h), radius=10, fill=CODE_BG)
                d.text((PW - 52, y + 8), "Lua", font=font(REG, 15), fill=DIM)
                for i, ln in enumerate(lines):
                    d.text((42, y + 10 + 23 * i), ln, font=mono, fill=(200, 210, 225))
                y += h + 8
        elif kind == "result":
            d.text((26, y), "→ " + payload, font=font(REG, 21), fill=OK)  # Arial has no ↳
            y += 36
        elif kind == "text":
            lines = wrap(d, payload, reg, PW - 26)
            for i, ln in enumerate(lines):
                d.text((26, y + 30 * i), ln, font=reg, fill=QUIET)
            y += 30 * len(lines) + 14
        bottoms.append(y)
    return canvas, bottoms


def panel_frame(canvas: Image.Image, bottom: int) -> Image.Image:
    img = Image.new("RGB", (PW, H), BG)
    d = ImageDraw.Draw(img)
    d.text((0, 46), "Claude Code", font=font(BOLD, 30), fill=INK)
    d.text((0, 86), "with resolve-codemode: 4 tools, Claude writes the Lua", font=font(REG, 20), fill=QUIET)
    d.line((0, HEAD - 2, PW, HEAD - 2), fill=(45, 48, 54), width=2)
    avail = H - HEAD - 40
    off = max(0, bottom - avail)
    img.paste(canvas.crop((0, off, PW, off + avail)), (0, HEAD + 16))
    if off:  # fade the top edge where entries scroll away
        fade = Image.new("RGBA", (PW, 60))
        fd = ImageDraw.Draw(fade)
        for i in range(60):
            fd.line((0, i, PW, i), fill=(*BG, 255 - i * 4))
        img.paste(fade, (0, HEAD + 16), fade)
    return img


def text_image(w: int, h: int, lines: list[tuple[str, int, tuple, bool]]) -> Image.Image:
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    y = 0
    for text, size, colour, centred in lines:
        f = font(BOLD, size)
        x = (w - d.textlength(text, font=f)) / 2 if centred else 0
        d.text((x, y), text, font=f, fill=colour)
        y += int(size * 1.35)
    return img


def main() -> None:
    events = json.loads((OUT / "events.json").read_text())
    for e in events:
        e["t"] = max(0.0, e["t"] - START_LAG)
    items = build_items(events)
    canvas, bottoms = render_transcript(items)
    duration = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                     "-of", "csv=p=0", str(OUT / "raw.mp4")],
                                    capture_output=True, text=True).stdout)
    total = duration + HOLD
    texts = " ".join(e.get("text", "") for e in events if e["kind"] in ("text", "result"))
    m = re.search(r'"change_count":\s*(\d+)', texts) or re.search(r"(\d+)\s+clips", texts)
    clips = m.group(1) if m else "all"

    layers = []   # (png path, x, y, start, end)
    starts = [t for t, _, _ in items]
    for i in range(len(items) + 1):
        a = 0.0 if i == 0 else starts[i - 1]
        b = starts[i] if i < len(items) else total + 1
        p = OUT / f"panel_{i}.png"
        panel_frame(canvas, bottoms[i - 1] if i else 0).save(p)
        layers.append((p, PX, 0, a, b))
    apply_t = next(e["t"] for e in events if e["kind"] == "tool" and e.get("mode") == "apply")
    undo_t = next((e["t"] for e in events if e["kind"] == "tool" and e["name"] == "rollback"), total)
    for n, (text, a, b) in enumerate([
            ("Original colours", 0.0, apply_t + EFFECT_DELAY),
            (f"Black and white: all {clips} clips", apply_t + EFFECT_DELAY, undo_t + EFFECT_DELAY),
            ("Colour is back", undo_t + EFFECT_DELAY, total + 1)]):
        p = OUT / f"status_{n}.png"
        text_image(VW, 60, [(text, 38, INK, True)]).save(p)
        layers.append((p, VX, VY + VH + 22, a, b))
    end_at = max(e["t"] for e in events if e["kind"] == "done") + 0.8
    p = OUT / "end.png"
    text_image(VW, 150, [("You describe it. Claude writes the code.", 40, INK, True),
                         ("github.com/tsanirudh/resolve-codemode", 26, ACCENT, True)]).save(p)
    layers.append((p, VX, VY + VH + 96, end_at, total + 1))
    p = OUT / "label.png"
    text_image(VW, 40, [("DaVinci Resolve, live on my road-trip edit", 22, QUIET, False)]).save(p)
    layers.append((p, VX, VY - 44, 0.0, total + 1))

    x, y, cw, ch = VIEWER
    chain = [f"[0:v]crop={cw}:{ch}:{x}:{y},scale={VW}:{VH},tpad=stop_mode=clone:stop_duration={HOLD},"
             f"pad={W}:{H}:{VX}:{VY}:color=0x111214[base]"]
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
