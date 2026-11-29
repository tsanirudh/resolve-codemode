"""Sends a model-written Lua program into Resolve wrapped in runtime.lua, and reads the answer."""
from __future__ import annotations

import base64
import json
import time
from pathlib import Path
from typing import Any

from resolve_pilot import control

RUNTIME = (Path(__file__).resolve().parent / "runtime.lua").read_text()
STATE = Path.home() / ".resolve-codemode"


def _long_string(text: str) -> str:
    """`text` as a Lua long-bracket string that cannot be closed early by its own content."""
    level = 0
    while f"]{'=' * level}]" in text:
        level += 1
    eq = "=" * level
    return f"[{eq}[\n{text}]{eq}]"


def _channel() -> str:
    channel = control.choose_channel("auto", studio_supported=False)
    if channel == "manual":
        # resolve-pilot only picks the Console by itself when it can read Resolve's version,
        # and it looks in /Applications/DaVinci Resolve/ only; Resolve dragged straight into
        # /Applications is missed. The Console works either way, so use it when it is usable.
        from resolve_pilot.bridge import console
        if console.status().usable:
            return "console"
        raise RuntimeError(
            "No live connection to Resolve. Is Resolve open, and does Claude Code have "
            "Accessibility permission (System Settings > Privacy & Security > Accessibility)?")
    return channel


def _exec(lua: str, timeout: float) -> Any:
    res = control.exec_live(_channel(), lua, timeout=timeout)
    if not res.ok:
        raise RuntimeError(res.error or "Resolve did not run the program")
    return res.result, res.output


def execute(code: str, mode: str = "dry_run", snapshot: bool = True,
            timeout: float = 120.0) -> dict[str, Any]:
    if mode not in ("dry_run", "apply"):
        raise ValueError("mode must be 'dry_run' or 'apply'")
    stamp = time.strftime("%H%M%S")
    lua = (RUNTIME
           .replace('"__MODE__"', json.dumps(mode))
           .replace("__SNAPSHOT__", "true" if snapshot else "false")
           .replace('"__STAMP__"', json.dumps(stamp))
           .replace("__PROGRAM__", _long_string(code)))
    started = time.monotonic()
    result, output = _exec(lua, timeout)
    out = dict(result or {})
    if output:
        out["printed"] = output
    out["elapsed_seconds"] = round(time.monotonic() - started, 2)
    if mode == "apply" and out.get("snapshot"):
        STATE.mkdir(exist_ok=True)
        (STATE / "last_snapshot.json").write_text(json.dumps(out["snapshot"]))
    return out


def rollback() -> dict[str, Any]:
    path = STATE / "last_snapshot.json"
    if not path.exists():
        return {"ok": False, "error": "No snapshot from an earlier apply in this setup."}
    snap = json.loads(path.read_text())
    lua = f"""
local P = resolve:GetProjectManager():GetCurrentProject()
local want, orig = {json.dumps(snap.get('snapshot'))}, {json.dumps(snap['timeline'])}
local edited, s
for i = 1, P:GetTimelineCount() do
  local t = P:GetTimelineByIndex(i)
  if t:GetName() == want then s = t end
  if t:GetName() == orig then edited = t end
end
if not s then return {{ ok = false, error = "snapshot timeline " .. tostring(want) .. " not found" }} end
local stamp = os.date("%H%M%S")
if edited then edited:SetName(orig .. " [rolled back " .. stamp .. "]") end
s:SetName(orig)
P:SetCurrentTimeline(s)
return {{ ok = true, current = orig, kept_edited_as = edited and (orig .. " [rolled back " .. stamp .. "]") or nil }}
"""
    result, _ = _exec(lua, 60.0)
    if result and result.get("ok"):
        path.unlink()
    return result


def look(seconds: list[float], width: int = 640, quality: int = 50) -> list[dict[str, Any]]:
    """Frames of the current timeline as Resolve renders them, at offsets from its start."""
    secs = "{" + ",".join(repr(float(s)) for s in seconds) + "}"
    lua = f"""
local tl = resolve:GetProjectManager():GetCurrentProject():GetCurrentTimeline()
local fps = tonumber(tl:GetSetting("timelineFrameRate")) or 24
local last = tl:GetEndFrame() - tl:GetStartFrame() - 1
local out = {{}}
for i, s in ipairs({secs}) do
  local f = math.max(0, math.min(last, math.floor(s * fps + 0.5)))
  local r = tl:ExportFrame(f, {{ maxDimension = {int(width)}, quality = {int(quality)} }})
  out[i] = {{ seconds = s, frame = f, ok = r and r.success, data = r and r.data, error = r and r.error }}
end
return {{ timeline = tl:GetName(), frames = out }}
"""
    result, _ = _exec(lua, 30.0 + 8.0 * len(seconds))
    frames = []
    for f in (result or {}).get("frames", []):
        if f.get("ok") and f.get("data"):
            frames.append({"seconds": f["seconds"], "frame": f["frame"],
                           "jpeg": base64.b64decode(f["data"])})
        else:
            frames.append({"seconds": f.get("seconds"), "error": f.get("error") or "export failed"})
    return frames
