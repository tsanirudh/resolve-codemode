"""resolve-codemode: Code Mode for DaVinci Resolve.

Four tools instead of dozens: search the API, run one Lua program (dry run first),
look at the result, roll back.
"""
from __future__ import annotations

import base64
import json
from typing import Annotated, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, ImageContent, TextContent, ToolAnnotations
from pydantic import Field

from resolve_codemode import index, runner

INSTRUCTIONS = """\
Code Mode for DaVinci Resolve. Do a whole task with ONE Lua program instead of many calls.

1. search_api("what you need") to find the exact methods (verified on this Resolve).
2. execute(code) — dry run by default: reads hit the real project, changes are only
   recorded. Check `changes`, then execute(code, mode="apply") to do it for real.
   apply snapshots the current timeline first and restores it if the program errors.
3. look([seconds...]) to see frames of the edit; rollback() to undo the last apply.

Lua (LuaJIT 5.1). Globals: resolve, project(), timeline(), fps(). Lists are 1-based tables.
`return` a value to get it back as JSON; print() output is returned too.
Clips: tl:GetItemListInTrack("video", 1) also returns transitions; keep items whose
item:GetMediaPoolItem() is not nil. Durations are in frames: divide by fps().
Marker frames and look() seconds are relative to the timeline start.
"""

mcp = MCPServer("resolve-codemode", instructions=INSTRUCTIONS)


def _text(obj) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(obj, indent=1))])


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def search_api(
    query: Annotated[str, Field(description="What you want to do or a method name, e.g. 'add marker', 'clip color', 'track name'.")],
    limit: Annotated[int, Field(ge=1, le=40)] = 12,
) -> CallToolResult:
    """Find Resolve scripting API methods. Every result was verified to exist on the running
    Resolve; `note` holds measured behaviour (signatures, gotchas) where known."""
    results = index.search(query, limit)
    return _text({"results": results} if results else
                 {"results": [], "classes": index.classes(),
                  "hint": "No match; try other words or a class name."})


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
def execute(
    code: Annotated[str, Field(description="A Lua program. Use `return` for the result.")],
    mode: Annotated[Literal["dry_run", "apply"], Field(description=(
        "dry_run: reads are real, changes are recorded but not made. apply: changes are made, "
        "after snapshotting the current timeline."))] = "dry_run",
    snapshot: Annotated[bool, Field(description="apply only: duplicate the current timeline first.")] = True,
    timeout_seconds: Annotated[float, Field(gt=0, le=600)] = 120.0,
) -> CallToolResult:
    """Run one Lua program inside Resolve. Returns its result, printed output, and the list of
    changes it made (apply) or would make (dry_run)."""
    try:
        out = runner.execute(code, mode, snapshot, timeout_seconds)
    except Exception as e:  # noqa: BLE001 - reported to the model as a result
        return _text({"ok": False, "stage": "transport", "error": str(e)})
    return _text(out)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def look(
    seconds: Annotated[list[float], Field(min_length=1, max_length=12, description="Offsets from the timeline start, in seconds.")],
    width: Annotated[int, Field(ge=160, le=1920)] = 640,
) -> CallToolResult:
    """See frames of the current timeline as Resolve renders them (grades, titles, effects)."""
    try:
        frames = runner.look(seconds, width)
    except Exception as e:  # noqa: BLE001
        return _text({"ok": False, "error": str(e)})
    content = []
    for f in frames:
        if "jpeg" in f:
            content.append(TextContent(type="text", text=f"t={f['seconds']}s (frame {f['frame']})"))
            content.append(ImageContent(type="image", mimeType="image/jpeg",
                                        data=base64.b64encode(f["jpeg"]).decode()))
        else:
            content.append(TextContent(type="text", text=f"t={f['seconds']}s: {f['error']}"))
    return CallToolResult(content=content)


@mcp.tool(annotations=ToolAnnotations(destructiveHint=True))
def rollback() -> CallToolResult:
    """Undo the last apply: the snapshot taken before it becomes the current timeline again
    (under the original name); the edited one is kept, renamed."""
    try:
        return _text(runner.rollback())
    except Exception as e:  # noqa: BLE001
        return _text({"ok": False, "error": str(e)})


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
