"""Side-by-side demo from record_live.py: the real Claude Code session (left) and Resolve (right).

Inputs (demo/out/): live_claude.cast, live_screen.mp4, live_sync.json.
Output: demo/out/codemode-live.mp4 (1920x1080).

The viewer tag and the Console highlight are timed from the screen recording itself: the
viewer's colour saturation (black and white = near zero) and how much the Console changes
between frames (a script arriving).
"""
from __future__ import annotations

import glob
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageStat

OUT = Path(__file__).resolve().parent / "out"
W, H = 1920, 1080
# Screen-pixel rectangles (x, y, w, h). RESOLVE is the Resolve window only: anything left of it is
# another app and may be private, so it is never shown.
RESOLVE = (256, 104, 2684, 1806)
VIEWER = (1134, 314, 940, 586)
CONSOLE = (2074, 606, 866, 1004)
RX, RY, RW = 896, 136, 1008
RH = round(RESOLVE[3] * RW / RESOLVE[2]) // 2 * 2
CX, CY, CW = 20, 136, 856          # Claude panel
HOLD = 3.0

REG = "/System/Library/Fonts/Supplemental/Arial.ttf"
BOLD = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
INK, QUIET = (240, 240, 240), (160, 165, 172)
YELLOW, GREEN, BLUE = (255, 204, 0), (110, 200, 140), (82, 145, 255)


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def run(cmd: list[str]) -> str:
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def on_screen(rect: tuple) -> tuple[int, int, int, int]:
    s = RW / RESOLVE[2]
    x, y, w, h = rect
    return (round(RX + (x - RESOLVE[0]) * s), round(RY + (y - RESOLVE[1]) * s), round(w * s), round(h * s))


def signals() -> list[tuple[float, float, float]]:
    """(time, viewer saturation, Console change) five times a second."""
    tmp = OUT / "sig"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(OUT / "live_screen.mp4"),
         "-vf", "fps=5", str(tmp / "f_%04d.png")])
    rows, prev = [], None
    v = (VIEWER[0] + 20, VIEWER[1] + 20, VIEWER[0] + VIEWER[2] - 40, VIEWER[1] + VIEWER[3] - 40)
    c = (CONSOLE[0] + 16, CONSOLE[1] + 70, CONSOLE[0] + CONSOLE[2] - 20, CONSOLE[1] + CONSOLE[3] - 30)
    for i, f in enumerate(sorted(glob.glob(str(tmp / "f_*.png")))):
        im = Image.open(f)
        sat = ImageStat.Stat(im.crop(v).convert("HSV").split()[1]).mean[0]
        con = im.crop(c).convert("L")
        diff = ImageStat.Stat(ImageChops.difference(con, prev)).mean[0] if prev else 0.0
        prev = con
        rows.append((i / 5, sat, diff))
    shutil.rmtree(tmp, ignore_errors=True)
    return rows


def spans(points: list[float], pad: float = 0.5, join: float = 1.2) -> list[tuple[float, float]]:
    out: list[list[float]] = []
    for t in sorted(points):
        if out and t - pad <= out[-1][1] + join:
            out[-1][1] = t + pad
        else:
            out.append([t - pad, t + pad])
    return [(max(0, a), b) for a, b in out]


def highlight(rect: tuple, label: str, colour: tuple, path: Path) -> tuple[int, int]:
    """Box round `rect` with a label chip above it, kept inside the frame."""
    x, y, w, h = rect
    f = font(BOLD, 20)
    chip_w = int(ImageDraw.Draw(Image.new("RGB", (1, 1))).textlength(label, font=f)) + 24
    chip_h, pad = 34, 4
    left = min(x - pad, W - chip_w - 6)          # the chip may sit left of the box near the edge
    img = Image.new("RGBA", (max(x + w + pad, left + chip_w) - left, h + chip_h + 2 * pad), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    bx = x - pad - left
    d.rounded_rectangle((bx, chip_h + pad - 2, bx + w + 2 * pad - 1, chip_h + pad + h), radius=6, outline=colour, width=4)
    cx = img.width - chip_w if left < x - pad else 0
    d.rounded_rectangle((cx, 0, cx + chip_w, chip_h - 4), radius=8, fill=colour)
    d.text((cx + 12, 5), label, font=f, fill=(15, 15, 15))
    img.save(path)
    return left, y - chip_h - pad


def text_png(path: Path, w: int, h: int, lines: list[tuple[str, str, int, tuple]]) -> None:
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    y = 0
    for text, face, size, colour in lines:
        d.text((0, y), text, font=font(face, size), fill=colour)
        y += int(size * 1.35)
    img.save(path)


def session_calls(cast_start: float) -> list[dict]:
    """Tool calls of the recorded session, from Claude Code's transcript: name, input, sent/returned
    (seconds from the cast's start)."""
    import datetime
    root = Path.home() / ".claude/projects"
    best = None
    def started(f: Path) -> float | None:
        for line in f.open(errors="ignore"):
            m = re.search(r'"timestamp":"([^"]+)"', line)
            if m:
                return datetime.datetime.fromisoformat(m.group(1).replace("Z", "+00:00")).timestamp()
        return None

    # The recorded session is the transcript that *started* with the recording (other sessions,
    # like the one that ran this script, can be newer and mention resolve-codemode too).
    for f in root.glob("*/*.jsonl"):
        if abs(f.stat().st_mtime - cast_start) > 3600:
            continue
        s = started(f)
        if s is not None and -5 < s - cast_start < 60:
            best = f if best is None or s < started(best) else best
    if best is None:
        return []
    calls, pending = [], {}
    for line in best.read_text().splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        ts = e.get("timestamp")
        content = (e.get("message") or {}).get("content")
        if not ts or not isinstance(content, list):
            continue
        t = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() - cast_start
        for b in content:
            if b.get("type") == "tool_use":
                pending[b["id"]] = {"name": b["name"].split("__")[-1], "input": b.get("input", {}), "sent": t}
            elif b.get("type") == "tool_result" and b.get("tool_use_id") in pending:
                c = pending.pop(b["tool_use_id"])
                c["returned"] = t
                calls.append(c)
    return calls


def script_card(path: Path, title: str, code: str, colour: tuple) -> int:
    f, mono = font(BOLD, 22), ImageFont.truetype("/System/Library/Fonts/Menlo.ttc", 16)
    d = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    lines = []
    for raw in code.strip().splitlines():
        indent = raw[: len(raw) - len(raw.lstrip())]
        while d.textlength(raw, font=mono) > CW - 40:     # wrap long lines, never cut them
            cut = len(raw)
            while d.textlength(raw[:cut], font=mono) > CW - 40 or (cut > len(indent) + 10 and raw[cut - 1] not in " ,("):
                cut -= 1
            lines.append(raw[:cut].rstrip())
            raw = indent + "    " + raw[cut:].lstrip()
        lines.append(raw)
    lines = lines[:18]
    h = 64 + 22 * len(lines) + 18
    img = Image.new("RGBA", (CW, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, CW - 1, h - 1), radius=12, fill=(18, 22, 32, 245), outline=colour, width=3)
    d.text((18, 14), title, font=f, fill=colour)
    for i, ln in enumerate(lines):
        d.text((18, 54 + 22 * i), ln, font=mono, fill=(210, 220, 235))
    img.save(path)
    return h


def main() -> None:
    sync = json.loads((OUT / "live_sync.json").read_text())
    offset = sync["cast_offset"]
    duration = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                          str(OUT / "live_screen.mp4")]))
    # Claude side: render the cast with real timing (no idle squeeze), cut before the session closes.
    lines = (OUT / "live_claude.cast").read_text().splitlines()[1:]
    t, end_content = 0.0, None
    for ln in lines:
        try:
            d, kind, data = json.loads(ln)
        except ValueError:
            continue
        t += d
        if kind == "o" and "\x1b[?1049l" in data:     # Claude Code closing: the screen clears
            end_content = t - 0.05
            break
    end_content = end_content or t
    gif = OUT / "live_claude_full.gif"
    run(["agg", "--font-size", "16", "--theme", "monokai", "--idle-time-limit", "600", "--fps-cap", "30",
         str(OUT / "live_claude.cast"), str(gif)])
    claude_len = min(end_content, duration - offset)

    if "--clean" in sys.argv:
        # Just the two real recordings side by side, in sync: no labels, boxes or cards.
        tw = 800
        th = round(1008 * tw / 944) // 2 * 2
        rw = W - tw - 72
        rh = round(RESOLVE[3] * rw / RESOLVE[2]) // 2 * 2
        tx, ty, rx, ry = 24, (H - th) // 2, tw + 48, (H - rh) // 2
        x, y, cw, ch = RESOLVE
        chain = [
            f"[0:v]crop={cw}:{ch}:{x}:{y},scale={rw}:{rh},tpad=stop_mode=clone:stop_duration={HOLD}[res]",
            f"[1:v]trim=0:{claude_len:.2f},setpts=PTS-STARTPTS,scale={tw}:{th},"
            f"tpad=start_mode=clone:start_duration={offset:.2f}:stop_mode=clone:stop_duration=600[cl]",
            f"color=c=0x0d0e10:s={W}x{H}:r=30:d={duration + HOLD:.2f}[bg]",
            f"[bg][res]overlay={rx}:{ry}[a]",
            f"[a][cl]overlay={tx}:{ty}:shortest=1[out]",
        ]
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(OUT / "live_screen.mp4"),
             "-i", str(gif), "-filter_complex", ";".join(chain), "-map", "[out]",
             "-t", f"{duration + HOLD:.2f}", "-r", "30", "-c:v", "libx264", "-pix_fmt", "yuv420p",
             "-crf", "18", "-movflags", "+faststart", str(OUT / "codemode-live-clean.mp4")])
        print("clean:", OUT / "codemode-live-clean.mp4", round(duration + HOLD, 1), "s")
        return

    rows = signals()
    bw = [t for t, sat, _ in rows if sat < 20]
    bw_start, bw_end = (min(bw), max(bw) + 0.2) if bw else (None, None)
    busy = spans([t for t, _, diff in rows if diff > 1.0 and t > offset + 1])

    layers = []
    p = OUT / "lbl_claude.png"
    text_png(p, CW, 80, [("Claude Code", BOLD, 30, INK), ("a real session, with my prompt", REG, 20, QUIET)])
    layers.append((p, CX, 40, 0, 999))
    p = OUT / "lbl_resolve.png"
    text_png(p, RW, 80, [("DaVinci Resolve", BOLD, 30, INK), ("free version, live on my Grossglockner edit", REG, 20, QUIET)])
    layers.append((p, RX, 40, 0, 999))
    cpath = OUT / "hl_console.png"
    cx, cy = highlight(on_screen(CONSOLE), "Resolve's Console: Claude's script runs here", BLUE, cpath)
    for a, b in busy:
        layers.append((cpath, cx, cy, a, b))
    if bw_start is not None:
        vbox = on_screen(VIEWER)
        p = OUT / "hl_bw.png"
        layers.append((p, *highlight(vbox, "Black and white: all 64 clips", YELLOW, p), bw_start, bw_end))
        p = OUT / "hl_colour.png"
        layers.append((p, *highlight(vbox, "Colour is back", GREEN, p), bw_end, 999))
    status_y = RY + RH + 26
    for name, text, a, b in [("st_0", "Original colours", 0, bw_start or 999),
                             ("st_1", "Black and white, from one sentence", bw_start or 999, bw_end or 999),
                             ("st_2", "Undone: the original timeline is back", bw_end or 999, 999)]:
        p = OUT / f"{name}.png"
        text_png(p, RW, 60, [(text, BOLD, 34, INK)])
        layers.append((p, RX, status_y, a, b))
    header = json.loads((OUT / "live_claude.cast").read_text().splitlines()[0])
    calls = [c for c in session_calls(header["timestamp"]) if c["name"] == "execute"]
    apply = next((c for c in calls if c["input"].get("mode") == "apply"), None)
    # The transcript clock and the cast header differ by up to a second: line the apply call's
    # return up with the moment the viewer actually turned black and white.
    shift = (bw_start - apply["returned"]) if (apply and bw_start is not None) else offset
    for n, c in enumerate(calls):
        is_apply = c["input"].get("mode") == "apply"
        title = ("The script Claude wrote \u00b7 apply: for real" if is_apply
                 else "The script Claude wrote \u00b7 dry run: nothing changes yet")
        p = OUT / f"card_{n}.png"
        h = script_card(p, title, c["input"].get("code", ""), YELLOW if is_apply else BLUE)
        layers.append((p, CX, CY + 918 - h - 6, c["sent"] + shift, c["returned"] + shift + 2.5))
    end_at = offset + claude_len + 0.5
    p = OUT / "end.png"
    text_png(p, RW, 120, [("You describe it. Claude writes the script.", BOLD, 34, INK),
                          ("github.com/tsanirudh/resolve-codemode", BOLD, 24, BLUE)])
    layers.append((p, RX, status_y + 62, end_at, 999))

    x, y, cw, ch = RESOLVE
    chain = [
        f"[0:v]crop={cw}:{ch}:{x}:{y},scale={RW}:{RH},tpad=stop_mode=clone:stop_duration={HOLD}[res]",
        f"[1:v]trim=0:{claude_len:.2f},setpts=PTS-STARTPTS,scale={CW}:-2,"
        f"tpad=start_mode=clone:start_duration={offset:.2f}:stop_mode=clone:stop_duration=600[cl]",
        f"color=c=0x111214:s={W}x{H}:r=30:d={duration + HOLD:.2f}[bg]",
        f"[bg][res]overlay={RX}:{RY}[a]",
        f"[a][cl]overlay={CX}:{CY}:shortest=1[base]",
    ]
    inputs, last = [], "base"
    for i, (path, lx, ly, a, b) in enumerate(layers, start=2):
        inputs += ["-i", str(path)]
        chain.append(f"[{last}][{i}:v]overlay={lx}:{ly}:enable='between(t,{a:.2f},{b:.2f})'[l{i}]")
        last = f"l{i}"
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(OUT / "live_screen.mp4"),
         "-i", str(gif), *inputs, "-filter_complex", ";".join(chain), "-map", f"[{last}]",
         "-t", f"{duration + HOLD:.2f}", "-r", "30", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-crf", "19", "-movflags", "+faststart", str(OUT / "codemode-live.mp4")])
    print(json.dumps({"bw": [bw_start, bw_end], "console": busy, "claude_len": round(claude_len, 1),
                      "length": round(duration + HOLD, 1)}))


if __name__ == "__main__":
    main()
