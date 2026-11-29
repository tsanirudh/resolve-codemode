"""Record the demo: Resolve in front, screen recording running, headless Claude doing the work.

Two plain-English messages, as a person would type them, each a fresh `claude -p` run with only
the resolve-codemode tools: make the film black and white, then undo it. Writes
demo/out/raw.mp4 (whole display) and demo/out/events.json (seconds since recording started for
every message, tool call and reply), which make_video.py turns into the captioned clip.

    .venv/bin/python demo/record.py [--no-reset]
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
SOURCE = "Pfarrwerfen to Grossglockner v6"
MESSAGES = [
    ("Make my whole road trip black and white.",
     "Make my whole road trip black and white. Use the resolve-codemode tools on the current "
     "DaVinci Resolve timeline. Show me what would change first with a dry run, then do it, then "
     "check one frame. Keep each reply to one short line."),
    ("Undo that.",
     "Undo the last change in DaVinci Resolve with the resolve-codemode tools. One short line."),
]
PAUSE = 4.0  # seconds between the two messages, so the black-and-white film stays on screen

RESET = r'''
local P = project()
local src
for i = 1, P:GetTimelineCount() do local t = P:GetTimelineByIndex(i); if t:GetName() == "__SOURCE__" then src = t end end
P:SetCurrentTimeline(src)
local doomed = {}
for i = 1, P:GetTimelineCount() do local t = P:GetTimelineByIndex(i); local n = t:GetName(); if n == "Demo" or n:sub(1, 6) == "Demo [" then doomed[#doomed + 1] = t end end
if #doomed > 0 then P:GetMediaPool():DeleteTimelines(doomed) end
local d = src:DuplicateTimeline("Demo")
P:SetCurrentTimeline(d)
resolve:OpenPage("edit")
return timeline():GetName()
'''.replace("__SOURCE__", SOURCE)


def run_claude(prompt: str, cfg: Path, t0: float, run: int, events: list) -> None:
    cmd = ["claude", "-p", prompt, "--model", "sonnet", "--tools", "", "--mcp-config", str(cfg),
           "--strict-mcp-config", "--allowedTools", "mcp__resolve-codemode__*",
           "--output-format", "stream-json", "--verbose", "--no-session-persistence"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=OUT)
    for line in proc.stdout:
        t = round(time.monotonic() - t0, 2)
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "assistant":
            for b in ev.get("message", {}).get("content", []):
                if b.get("type") == "tool_use":
                    events.append({"t": t, "run": run, "kind": "tool", "name": b["name"].split("__")[-1],
                                   "mode": (b.get("input") or {}).get("mode", "dry_run"),
                                   "input": b.get("input") or {}})
                elif b.get("type") == "text" and b.get("text", "").strip():
                    events.append({"t": t, "run": run, "kind": "text", "text": b["text"].strip()})
        elif ev.get("type") == "user":
            # What each tool call returned (text parts only; frames from `look` are skipped).
            for b in ev.get("message", {}).get("content", []):
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    parts = b.get("content")
                    text = parts if isinstance(parts, str) else " ".join(
                        p.get("text", "") for p in (parts or []) if isinstance(p, dict) and p.get("type") == "text")
                    images = 0 if isinstance(parts, str) else sum(
                        1 for p in (parts or []) if isinstance(p, dict) and p.get("type") == "image")
                    events.append({"t": t, "run": run, "kind": "result", "text": text[:3000], "images": images})
        elif ev.get("type") == "result":
            events.append({"t": t, "run": run, "kind": "done", "cost": ev.get("total_cost_usd")})
        (OUT / "events.json").write_text(json.dumps(events, indent=1))
    proc.wait()
    err = proc.stderr.read()
    if proc.returncode:
        print("claude failed:", err[-800:])


def main() -> None:
    OUT.mkdir(exist_ok=True)
    sys.path.insert(0, str(HERE.parent))
    from resolve_codemode import runner
    if "--no-reset" not in sys.argv and runner.execute(RESET, "apply", snapshot=False).get("result") != "Demo":
        raise SystemExit("could not reset the Demo timeline")
    cfg = OUT / "mcp.json"
    cfg.write_text(json.dumps({"mcpServers": {"resolve-codemode": {
        "command": str(HERE.parent / ".venv/bin/resolve-codemode")}}}))
    subprocess.run(["open", "-a", "DaVinci Resolve"], check=True)
    time.sleep(2.5)
    rec = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "avfoundation",
                            "-framerate", "30", "-pixel_format", "nv12", "-capture_cursor", "0",
                            "-i", "Capture screen 0:none", "-c:v", "h264_videotoolbox", "-b:v", "16M",
                            str(OUT / "raw.mp4")],
                           stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    t0 = time.monotonic()
    time.sleep(3)  # the untouched film first
    events: list = []
    for run, (shown, prompt) in enumerate(MESSAGES):
        if run:
            time.sleep(PAUSE)
        events.append({"t": round(time.monotonic() - t0, 2), "run": run, "kind": "message", "text": shown})
        run_claude(prompt, cfg, t0, run, events)
    time.sleep(4)  # hold on the restored film
    rec.communicate(input=b"q", timeout=60)  # ffmpeg finishes the file cleanly on "q"
    events.append({"t": round(time.monotonic() - t0, 2), "kind": "end"})
    (OUT / "events.json").write_text(json.dumps(events, indent=1))
    for e in events:
        print(e["t"], e["kind"], e.get("name", ""), e.get("mode", "") if e["kind"] == "tool" else "",
              (e.get("text") or "")[:140])


if __name__ == "__main__":
    main()
