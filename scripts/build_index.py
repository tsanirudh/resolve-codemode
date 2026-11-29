"""Build data/api_index.json: every Resolve API method that exists on the running Resolve.

Candidate names come from Blackmagic's README/CHANGELOG, resolve-pilot's code and a known
method list. Each candidate is probed on live objects inside Resolve: a real method comes
back as a function, an unknown name as nil. Doc lines mentioning the method are attached.

Run with Resolve open on a project that has a timeline with at least one video clip.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from resolve_pilot import control

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "resolve_codemode" / "data"
DOCS = Path("/Applications/DaVinci Resolve.app/Contents/Resources/Developer/Scripting")

# Lua expressions that reach one live object of each class. `nil` when the project has none.
OBJECTS = {
    "Resolve": "resolve",
    "ProjectManager": "resolve:GetProjectManager()",
    "Project": "resolve:GetProjectManager():GetCurrentProject()",
    "MediaStorage": "resolve:GetMediaStorage()",
    "MediaPool": "P:GetMediaPool()",
    "Folder": "P:GetMediaPool():GetRootFolder()",
    "MediaPoolItem": "ITEM and ITEM:GetMediaPoolItem()",
    "Timeline": "P:GetCurrentTimeline()",
    "TimelineItem": "ITEM",
    "Gallery": "P:GetGallery()",
    "GalleryStillAlbum": "P:GetGallery():GetCurrentStillAlbum()",
    "Graph": "ITEM and ITEM:GetNodeGraph()",
    "ColorGroup": "(P:GetColorGroupsList() or {})[1]",
    "PhotoAlbum": "P.GetCurrentPhotoAlbum and P:GetCurrentPhotoAlbum()",
}


def candidates() -> list[str]:
    names = set(json.loads((DATA / "candidates_docs.json").read_text()))
    names |= set((DATA / "candidates_known.txt").read_text().split())
    return sorted(n for n in names if re.fullmatch(r"[A-Z][A-Za-z0-9]{3,}", n))


def probe(names: list[str]) -> dict[str, list[str]]:
    lua_names = "{" + ",".join(json.dumps(n) for n in names) + "}"
    objs = "\n".join(
        f'do local ok, o = pcall(function() return {expr} end)\n'
        f'  if ok and o then out["{cls}"] = has(o) end end'
        for cls, expr in OBJECTS.items())
    code = f"""
local names = {lua_names}
local P = resolve:GetProjectManager():GetCurrentProject()
local TL = P:GetCurrentTimeline()
local ITEM
for _, it in ipairs(TL and TL:GetItemListInTrack("video", 1) or {{}}) do
  if it:GetMediaPoolItem() then ITEM = it; break end
end
local function has(o)
  local found = {{}}
  for _, n in ipairs(names) do
    local ok, v = pcall(function() return o[n] end)
    if ok and type(v) == "function" then found[#found + 1] = n end
  end
  return found
end
local out = {{}}
{objs}
return out
"""
    res = control.exec_live("console", code, timeout=120.0)
    if not res.ok:
        raise SystemExit(f"probe failed: {res.error}")
    return res.result


def doc_lines() -> list[str]:
    lines = []
    for f in ("README.md", "CHANGELOG.md"):
        lines += [ln.strip() for ln in (DOCS / f).read_text().splitlines() if ln.strip()]
    return lines


def main() -> None:
    names = candidates()
    print(f"{len(names)} candidates")
    found = probe(names)
    docs = doc_lines()
    notes = json.loads((DATA / "measured_notes.json").read_text())
    entries = []
    for cls, methods in sorted(found.items()):
        for m in sorted(methods):
            pat = re.compile(rf"\b{m}\b")
            mentions = [ln for ln in docs if pat.search(ln)][:4]
            entries.append({
                "class": cls,
                "method": m,
                "docs": mentions,
                "note": notes.get(f"{cls}.{m}") or notes.get(m),
            })
        print(f"{cls:18} {len(methods)}")
    out = {"resolve_version": "21.2.0 Free (probed live)", "entries": entries}
    (DATA / "api_index.json").write_text(json.dumps(out, indent=1))
    print(f"{len(entries)} verified methods -> data/api_index.json")


if __name__ == "__main__":
    main()
