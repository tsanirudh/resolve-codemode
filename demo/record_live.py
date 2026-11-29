"""Record a real Claude Code session driving Resolve, plus Resolve's window, at the same time.

- Resolve: ffmpeg screen recording -> demo/out/live_screen.mp4
- Claude Code: the real interactive TUI, recorded headless by asciinema -> demo/out/live_claude.cast
- demo/out/live_sync.json: when each recording started, so make_live_video.py can line them up.

    .venv/bin/python demo/record_live.py
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
from record import RESET  # noqa: E402

PROMPT = ("Make my whole road trip black and white in DaVinci Resolve (the current timeline, \"Demo\"), "
          "using the resolve-codemode tools. Show me the dry run first, then apply it and check one "
          "frame. Then undo it with rollback, so I can see the before and after. Keep every reply to "
          "one short line.")
CWD = HERE.parent.parent          # a folder Claude Code already trusts
TIMEOUT = 240


def main() -> None:
    from resolve_codemode import runner
    OUT.mkdir(exist_ok=True)
    if runner.execute(RESET, "apply", snapshot=False).get("result") != "Demo":
        raise SystemExit("could not reset the Demo timeline")
    subprocess.run(["open", "-a", "DaVinci Resolve"], check=True)
    time.sleep(2.5)
    screen = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "avfoundation",
                               "-framerate", "30", "-pixel_format", "nv12", "-capture_cursor", "0",
                               "-i", "Capture screen 0:none", "-c:v", "h264_videotoolbox", "-b:v", "16M",
                               str(OUT / "live_screen.mp4")],
                              stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    t_screen = time.monotonic()
    time.sleep(2)
    cast = OUT / "live_claude.cast"
    # `--` ends --allowedTools' list; without it the prompt is read as one more allowed tool.
    # --verbose shows each tool call's input (the Lua script) instead of "Called ... 4 times".
    claude_cmd = ("claude --model sonnet --verbose --allowedTools 'mcp__resolve-codemode__*' -- "
                  + "'" + PROMPT.replace("'", "'\\''") + "'")
    rec = subprocess.Popen(["asciinema", "rec", "--headless", "--overwrite", "--window-size", "96x44",
                            "-c", claude_cmd, str(cast)],
                           cwd=CWD, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.PIPE, start_new_session=True,
                           # Started from inside another Claude session: drop the child marker,
                           # or Claude Code prints a "transcript saving is off" banner.
                           env={k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_CHILD_SESSION"})
    t_cast = time.monotonic()
    done_at = None
    last_size, last_change = 0, time.monotonic()
    while time.monotonic() - t_cast < TIMEOUT:
        time.sleep(1)
        text = cast.read_text(errors="ignore") if cast.exists() else ""
        # The rollback result names the kept timeline "Demo [rolled back HHMMSS]"; that text
        # never appears in the prompt. Then give Claude time for its closing line.
        plain = re.sub(r"\\u001b\[[0-9;?<>]*[A-Za-z]", " ", text)
        if done_at is None and re.search(r"rolled\s+back\s+\d{6}", plain):
            done_at = time.monotonic()
        size = len(text)
        if size != last_size:
            last_size, last_change = size, time.monotonic()
        # Done = the rollback has happened and Claude has been quiet for 6 s (or 45 s passed).
        if done_at and (time.monotonic() - last_change > 6 or time.monotonic() - done_at > 45):
            break
        if rec.poll() is not None:
            break
    os.killpg(rec.pid, signal.SIGTERM)       # Claude Code stays open after answering; end it
    try:
        rec.wait(timeout=15)
    except subprocess.TimeoutExpired:
        os.killpg(rec.pid, signal.SIGKILL)
    time.sleep(1)
    screen.communicate(input=b"q", timeout=60)
    sync = {"cast_offset": round(t_cast - t_screen, 2), "done": done_at is not None,
            "cast_seconds": round((done_at or time.monotonic()) - t_cast, 1)}
    (OUT / "live_sync.json").write_text(json.dumps(sync, indent=1))
    print(json.dumps(sync), (rec.stderr.read() or b"")[-300:])


if __name__ == "__main__":
    main()
