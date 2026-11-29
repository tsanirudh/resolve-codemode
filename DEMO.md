# Demo video

The 30-second demo (Resolve on the left, the steps lighting up on the right) is made by two scripts:

```bash
.venv/bin/pip install pillow
.venv/bin/python demo/record.py       # Resolve to the front, screen recording, headless Claude does the task
.venv/bin/python demo/make_video.py   # crops Resolve, adds the step panel and end card -> demo/out/codemode-demo.mp4
```

`record.py` resets a "Demo" copy of the source timeline, starts an ffmpeg screen recording, and
runs `claude -p` with only the resolve-codemode tools and one prompt: dry run, apply, look, roll
back. It logs when each tool was called (`demo/out/events.json`), and `make_video.py` lights up
each step at that moment.

Needs: ffmpeg, Screen Recording and Accessibility permission for Claude Code, `claude auth login`.
Edit `CROP` in `make_video.py` to match where Resolve sits on your screen, and the source timeline
name in `record.py`'s `RESET`.
