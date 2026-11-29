"""Benchmark tasks: the prompt both setups get, and a Lua checker that grades the end state.

Every run starts from a fresh "Bench" timeline duplicated from the source timeline.
Checkers run read-only (dry_run) and return {"pass": bool, "detail": ...}.
Report tasks end their answer with a line `RESULT: {json}` that the checker compares.
"""
from __future__ import annotations

COMMON = ("You are controlling DaVinci Resolve. Work on the current timeline, named \"Bench\". "
          "Do not open or change any other timeline. Clips means real clips, not transitions. "
          "Clip lengths are timeline durations in seconds. ")

# Lua that builds the ground truth used by several checkers.
TRUTH = r'''
local tl = timeline()
local f = fps()
local start = tl:GetStartFrame()
local function clips(track)
  local out = {}
  for _, it in ipairs(tl:GetItemListInTrack("video", track) or {}) do
    local mpi = it:GetMediaPoolItem()
    if mpi then
      out[#out + 1] = { item = it, name = mpi:GetName(), file = mpi:GetClipProperty("File Name"),
                        start = it:GetStart() - start, secs = it:GetDuration() / f }
    end
  end
  return out
end
local function source_ok(name, c)
  return name == c.name or name == c.file
end
'''

TASKS = [
    {
        "id": "report",
        "prompt": COMMON + (
            "Report: the number of clips on each video track, the total length of the clips on "
            "video track 1 in seconds, and the source file names of the 5 shortest clips on "
            "video track 1. Change nothing. End your answer with exactly one line: "
            'RESULT: {"clips_per_track": [n1, n2, ...], "v1_total_seconds": x, "shortest": ["name", ...]}'),
        "check": TRUTH + r'''
-- "Clips" is ambiguous for titles/generators: accept media-only or everything but transitions.
local counts, counts_all = {}, {}
for t = 1, tl:GetTrackCount("video") do
  counts[t] = #clips(t)
  local n = 0
  for _, it in ipairs(tl:GetItemListInTrack("video", t) or {}) do
    local ok, ty = pcall(function() return it:GetType() end)
    if not (ok and ty == "transition") then n = n + 1 end
  end
  counts_all[t] = n
end
local v1 = clips(1)
local total = 0
for _, c in ipairs(v1) do total = total + c.secs end
table.sort(v1, function(a, b) return a.secs < b.secs end)
-- Ties: any clip as short as the 5th shortest is a valid answer.
local cutoff, eligible = v1[math.min(5, #v1)].secs, {}
for _, c in ipairs(v1) do if c.secs <= cutoff then eligible[#eligible + 1] = { c.name, c.file, c.secs } end end
return { counts = counts, counts_all = counts_all, total = total, shortest = eligible, n = math.min(5, #v1) }
''',
    },
    {
        "id": "markers",
        "prompt": COMMON + (
            "Add a blue marker at the start of every clip on video track 1 that is longer than "
            "10 seconds. Name each marker after the clip's source file name."),
        "check": TRUTH + r'''
local want, bad = {}, {}
for _, c in ipairs(clips(1)) do if c.secs > 10 then want[c.start] = c end end
local markers, nwant, hit, extra = tl:GetMarkers(), 0, 0, 0
for _ in pairs(want) do nwant = nwant + 1 end
for frame, m in pairs(markers) do
  local c = want[frame]
  if c and m.color == "Blue" and source_ok(m.name, c) then hit = hit + 1
  elseif c then bad[#bad + 1] = frame .. ":" .. tostring(m.color) .. ":" .. tostring(m.name)
  else extra = extra + 1 end
end
return { pass = hit == nwant and extra == 0 and #bad == 0, want = nwant, correct = hit, extra = extra, wrong = bad }
''',
    },
    {
        "id": "colors",
        "prompt": COMMON + (
            "Color every clip on video track 1 by its length: shorter than 2 seconds Orange, "
            "2 to 6 seconds Green, longer than 6 seconds Blue."),
        "check": TRUTH + r'''
local n, ok, wrong = 0, 0, {}
for _, c in ipairs(clips(1)) do
  n = n + 1
  local want = c.secs < 2 and "Orange" or (c.secs <= 6 and "Green" or "Blue")
  local got = c.item:GetClipColor()
  if got == want then ok = ok + 1 elseif #wrong < 5 then wrong[#wrong + 1] = string.format("%.2fs want %s got %s", c.secs, want, tostring(got)) end
end
return { pass = n == ok, clips = n, correct = ok, wrong = wrong }
''',
    },
    {
        "id": "tracks",
        "prompt": COMMON + (
            "Rename video tracks 1, 2 and 3 to \"Drive\", \"Overlays\" and \"Titles\", "
            "and lock video track 3."),
        "check": r'''
local tl = timeline()
local names = { tl:GetTrackName("video", 1), tl:GetTrackName("video", 2), tl:GetTrackName("video", 3) }
local locked = tl:GetIsTrackLocked("video", 3)
local others = tl:GetIsTrackLocked("video", 1) or tl:GetIsTrackLocked("video", 2)
return { pass = names[1] == "Drive" and names[2] == "Overlays" and names[3] == "Titles" and locked and not others,
         names = names, v3_locked = locked }
''',
    },
    {
        "id": "longest",
        "prompt": COMMON + (
            "Find the 3 longest clips on video track 1. For each: add a red marker at its start "
            "named with its length rounded to whole seconds followed by \" s\" (e.g. \"42 s\"), and "
            "set its clip color to Teal. Change nothing else. End your answer with exactly one "
            'line: RESULT: {"longest": ["source file name", ...]}'),
        "check": TRUTH + r'''
local v1 = clips(1)
table.sort(v1, function(a, b) return a.secs > b.secs end)
-- Ties: any 3 distinct clips at least as long as the 3rd longest are valid.
local cutoff = v1[3].secs
local by_start, info = {}, {}
for _, c in ipairs(v1) do
  by_start[c.start] = c
  if c.secs >= cutoff then info[#info + 1] = { c.name, c.file, c.secs } end
end
local good, bad_markers, marked = 0, 0, {}
for frame, m in pairs(tl:GetMarkers()) do
  local c = by_start[frame]
  local want = c and (string.format("%d", math.floor(c.secs + 0.5)) .. " s")
  if c and c.secs >= cutoff and m.color == "Red" and m.name == want then good = good + 1; marked[c.start] = true
  else bad_markers = bad_markers + 1 end
end
local teal, teal_marked = 0, 0
for _, c in ipairs(v1) do
  if c.item:GetClipColor() == "Teal" then
    teal = teal + 1
    if marked[c.start] then teal_marked = teal_marked + 1 end
  end
end
return { state_ok = good == 3 and bad_markers == 0 and teal == 3 and teal_marked == 3,
         markers_ok = good, other_markers = bad_markers, teal_total = teal, teal_on_marked = teal_marked,
         longest = info }
''',
    },
]
