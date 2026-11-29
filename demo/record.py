"""Record the demo: Resolve in front, screen recording running, headless Claude doing the task.

Writes demo/out/raw.mp4 (whole display) and demo/out/events.json (seconds since the
recording started for every tool call and result), which make_video.py turns into the
captioned clip.
"""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
PROMPT = (
    'Using the resolve-codemode tools on the current DaVinci Resolve timeline "Demo": color every '
    "clip on video track 1 by length (under 5 s Orange, 5 to 10 s Green, over 10 s Blue) and add a "
    "red marker at the start of the 3 longest clips, named with their length in seconds. First do a "
    "dry run and tell me the planned changes in one line. Then apply it. Only after the apply has "
    "finished, look at the frames at the three markers and describe them in one line each. Then roll "
    "it back. Do one tool call at a time, in that order. Keep every message short.")

RESET = r'''
local P = project()
local src
for i = 1, P:GetTimelineCount() do local t = P:GetTimelineByIndex(i); if t:GetName() == "Pfarrwerfen to Grossglockner v6" then src = t end end
P:SetCurrentTimeline(src)
local doomed = {}
for i = 1, P:GetTimelineCount() do local t = P:GetTimelineByIndex(i); local n = t:GetName(); if n == "Demo" or n:sub(1, 6) == "Demo [" then doomed[#doomed + 1] = t end end
if #doomed > 0 then P:GetMediaPool():DeleteTimelines(doomed) end
local d = src:DuplicateTimeline("Demo")
P:SetCurrentTimeline(d)
resolve:OpenPage("edit")
return timeline():GetName()
'''


def main() -> None:
    OUT.mkdir(exist_ok=True)
    import sys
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
    time.sleep(3)  # a few seconds of the untouched timeline first
    events = [{"t": round(time.monotonic() - t0, 2), "kind": "start"}]
    cmd = ["claude", "-p", PROMPT, "--model", "sonnet", "--tools", "", "--mcp-config", str(cfg),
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
                    events.append({"t": t, "kind": "tool", "name": b["name"].split("__")[-1],
                                   "input": b.get("input", {})})
                elif b.get("type") == "text" and b.get("text", "").strip():
                    events.append({"t": t, "kind": "text", "text": b["text"].strip()})
        elif ev.get("type") == "user":
            for b in ev.get("message", {}).get("content", []):
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    events.append({"t": t, "kind": "result"})
        elif ev.get("type") == "result":
            events.append({"t": t, "kind": "done", "cost": ev.get("total_cost_usd")})
        (OUT / "events.json").write_text(json.dumps(events, indent=1))
    proc.wait()
    time.sleep(4)  # hold on the rolled-back timeline
    rec.communicate(input=b"q", timeout=60)  # ffmpeg finishes the file cleanly on "q"
    events.append({"t": round(time.monotonic() - t0, 2), "kind": "end"})
    (OUT / "events.json").write_text(json.dumps(events, indent=1))
    print(json.dumps([{k: v for k, v in e.items() if k != "input"} for e in events], indent=1))
    print("stderr:", proc.stderr.read()[-500:])


if __name__ == "__main__":
    main()
