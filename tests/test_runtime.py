"""runtime.lua under LuaJIT against a small fake Resolve (userdata objects, like the real API)."""
from __future__ import annotations

import json
import shutil
import subprocess
import textwrap

import pytest

from resolve_codemode import runner

LUAJIT = shutil.which("luajit")
pytestmark = pytest.mark.skipif(LUAJIT is None, reason="luajit not installed")

FAKE_RESOLVE = textwrap.dedent("""
local function obj(methods)
  local u = newproxy(true)
  getmetatable(u).__index = function(_, k) return methods[k] end
  return u
end
local markers, colors, timelines = {}, {}, {}
local function make_timeline(name)
  local t = {}
  local items = {}
  for i = 1, 3 do
    local mpi = obj({ GetName = function() return "clip" .. i .. ".mp4" end })
    items[i] = obj({
      GetName = function() return "clip" .. i end,
      GetMediaPoolItem = function() return mpi end,
      GetDuration = function() return i * 100 end,
      SetClipColor = function(_, c) colors[name .. i] = c; return true end,
    })
  end
  local tl
  tl = obj({
    GetName = function() return t.name end,
    SetName = function(_, n) t.name = n; return true end,
    GetSetting = function() return "25" end,
    GetStartFrame = function() return 0 end,
    GetItemListInTrack = function() return items end,
    AddMarker = function(_, f, c, n) markers[#markers + 1] = { f, c, n }; return true end,
    DuplicateTimeline = function(_, n) local c = make_timeline(n); return c end,
  })
  t.name = name
  timelines[#timelines + 1] = tl
  return tl
end
local current = make_timeline("main")
local project = obj({
  GetName = function() return "proj" end,
  GetCurrentTimeline = function() return current end,
  SetCurrentTimeline = function(_, tl) current = tl; return true end,
  GetTimelineCount = function() return #timelines end,
  GetTimelineByIndex = function(_, i) return timelines[i] end,
})
local pm = obj({ GetCurrentProject = function() return project end })
resolve = obj({ GetProjectManager = function() return pm end })
FAKE = { markers = markers, colors = colors, timelines = timelines }
""")

# Minimal JSON encoder for the test harness (the real Console wrapper has its own).
ENCODE = textwrap.dedent("""
local function enc(v)
  local t = type(v)
  if t == "table" then
    local is_list = #v > 0 or next(v) == nil
    local parts = {}
    if is_list then
      for _, x in ipairs(v) do parts[#parts + 1] = enc(x) end
      return "[" .. table.concat(parts, ",") .. "]"
    end
    for k, x in pairs(v) do parts[#parts + 1] = string.format("%q", tostring(k)) .. ":" .. enc(x) end
    return "{" .. table.concat(parts, ",") .. "}"
  elseif t == "string" then return string.format("%q", v)
  elseif t == "nil" then return "null"
  else return tostring(v) end
end
""")


def run(program: str, mode: str = "dry_run", snapshot: bool = True, after: str = "") -> dict:
    runtime = (runner.RUNTIME
               .replace('"__MODE__"', json.dumps(mode))
               .replace("__SNAPSHOT__", "true" if snapshot else "false")
               .replace('"__STAMP__"', '"T"')
               .replace("__PROGRAM__", runner._long_string(program)))
    lua = (FAKE_RESOLVE + ENCODE + "local R = (function()\n" + runtime + "\nend)()\n"
           + after + "\nprint(enc(R))")
    proc = subprocess.run([LUAJIT, "-"], input=lua, capture_output=True, text=True, check=True)
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_dry_run_reads_real_and_records_changes():
    out = run("""
      local tl = timeline()
      for _, it in ipairs(tl:GetItemListInTrack("video", 1)) do it:SetClipColor("Orange") end
      tl:AddMarker(10, "Blue", "x")
      return #tl:GetItemListInTrack("video", 1)
    """, after='R.colors_made = next(FAKE.colors) ~= nil; R.markers_made = #FAKE.markers')
    assert out["ok"] is True and out["result"] == 3
    assert out["change_count"] == 4
    assert out["colors_made"] is False and out["markers_made"] == 0
    assert out["changes"][-1] == '"main":AddMarker(10, "Blue", "x")'


def test_apply_makes_changes_and_snapshots():
    out = run('timeline():AddMarker(5, "Red", "y")', mode="apply",
              after="R.markers_made = #FAKE.markers")
    assert out["ok"] is True and out["markers_made"] == 1
    assert out["snapshot"] == {"timeline": "main", "snapshot": "main [before codemode T]"}


def test_apply_error_rolls_back():
    out = run('timeline():AddMarker(5, "Red", "y"); error("boom")', mode="apply",
              after="R.current = resolve:GetProjectManager():GetCurrentProject():GetCurrentTimeline():GetName()")
    assert out["ok"] is False and "boom" in out["error"]
    assert out["rolled_back"] is True
    assert out["current"] == "main"   # the snapshot, renamed back


def test_compile_error_runs_nothing():
    out = run("this is not lua", mode="apply")
    assert out["ok"] is False and out["stage"] == "compile"


def test_dry_run_creators_return_stand_ins():
    out = run('local c = timeline():DuplicateTimeline("copy"); c:SetName("z"); return tostring(c)')
    assert out["ok"] is True and out["stand_ins"] == 1
    assert out["result"] == "<new from DuplicateTimeline>"
    assert out["change_counts"] == {"DuplicateTimeline": 1, "SetName": 1}


def test_long_string_cannot_be_closed_by_program():
    s = runner._long_string("x = ']]' .. ']=]'")
    assert s.startswith("[==[") and s.endswith("]==]")
