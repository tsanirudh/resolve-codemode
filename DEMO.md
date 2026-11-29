# Demo video

The 34-second demo (someone types "Make my whole road trip black and white", then "Undo that"; the whole Resolve window on the left with its viewer and Console highlighted, the Claude transcript with every tool call and the Lua it wrote on the right) is made by two scripts:

```bash
.venv/bin/pip install pillow
.venv/bin/python demo/record.py       # Resolve to the front, screen recording, headless Claude does the task
.venv/bin/python demo/make_video.py   # crops Resolve, adds the step panel and end card -> demo/out/codemode-demo.mp4
```

`record.py` resets a "Demo" copy of the source timeline, starts an ffmpeg screen recording, and
runs two `claude -p` messages with only the resolve-codemode tools. It logs when each message and
tool call happened (`demo/out/events.json`), and `make_video.py` lights up each step at that moment.

Needs: ffmpeg, Screen Recording and Accessibility permission for Claude Code, `claude auth login`.
Edit `RESOLVE`, `VIEWER` and `CONSOLE` in `make_video.py` to match where those windows sit on your screen (keep `RESOLVE` to the Resolve window only, so nothing else on your screen is shown), and `SOURCE` in `record.py`.
