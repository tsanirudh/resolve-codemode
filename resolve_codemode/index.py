"""Search over the Resolve API methods verified on the running Resolve (data/api_index.json)."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"

# Words people use for things the API names differently.
SYNONYMS = {
    "clip": ["item", "clip"], "clips": ["item", "clip"], "cut": ["item", "delete", "offset"],
    "colour": ["color"], "grade": ["cdl", "lut", "grade", "node", "graph"],
    "frame": ["frame", "export", "thumbnail"], "screenshot": ["exportframe", "thumbnail"],
    "length": ["duration"], "trim": ["offset", "start", "end"], "move": ["position", "move"],
    "render": ["render", "job", "preset"], "file": ["path", "clipproperty", "mediapoolitem"],
    "playhead": ["timecode", "currenttimecode"], "speed": ["speed"], "track": ["track"],
    "marker": ["marker"], "markers": ["marker"], "title": ["title", "generator"],
    "black": ["cdl", "saturation"], "white": ["cdl", "saturation"], "monochrome": ["cdl", "saturation"],
    "saturation": ["cdl", "saturation"], "look": ["cdl", "lut"], "rename": ["set", "name"], "name": ["name"], "lock": ["lock"], "delete": ["delete"], "remove": ["delete"],
}


def _words(name: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+", name)]


@lru_cache(maxsize=1)
def entries() -> list[dict]:
    data = json.loads((DATA / "api_index.json").read_text())
    notes = json.loads((DATA / "measured_notes.json").read_text())
    out = []
    for e in data["entries"]:
        e = dict(e)
        e["note"] = notes.get(f"{e['class']}.{e['method']}") or e.get("note")
        e["_words"] = (set(_words(e["method"])) | set(_words(e["class"]))
                      | {e["class"].lower(), e["method"].lower()})
        e["_text"] = (" ".join(e["docs"]) + " " + (e["note"] or "")).lower()
        out.append(e)
    return out


def search(query: str, limit: int = 12) -> list[dict]:
    terms: list[str] = []
    for t in re.findall(r"[A-Za-z0-9]+", query):
        terms += _words(t) + [t.lower()]
        terms += SYNONYMS.get(t.lower(), [])
    stop = {"the", "a", "an", "of", "to", "in", "on", "for", "and", "with", "all", "each", "every"}
    terms = [t for t in dict.fromkeys(terms) if t not in stop]
    scored = []
    for e in entries():
        score = 0.0
        for t in terms:
            if t in e["_words"]:
                score += 3
            elif any(w.startswith(t) for w in e["_words"]) and len(t) > 3:
                score += 1.5
            if e["note"] and t in e["note"].lower():
                score += 2      # measured notes are the verified, plain-language part
            elif t in e["_text"]:
                score += 0.5
        if e["note"] and score:
            # Measured broken on this Resolve: still listed, but below what works.
            score += -4 if e["note"].lower().startswith("fails") else 0.5
        if score > 0:
            scored.append((score, e))
    scored.sort(key=lambda s: (-s[0], s[1]["class"], s[1]["method"]))
    return [
        {k: v for k, v in e.items() if not k.startswith("_") and v}
        for _, e in scored[:limit]
    ]


def classes() -> dict[str, int]:
    out: dict[str, int] = {}
    for e in entries():
        out[e["class"]] = out.get(e["class"], 0) + 1
    return out
