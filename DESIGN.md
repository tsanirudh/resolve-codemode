# Resolve Code Mode — design

Cloudflare's "Code Mode" idea applied to DaVinci Resolve (Free, 21.2): instead of
dozens of single-purpose MCP tools called one at a time, the model gets a small,
searchable API reference and writes **one Lua program** that does the whole job.
The program runs inside Resolve in a single round trip.

## Why it matters here

On Resolve Free 21.1.2+ the only live channel is the Console window (Lua typed
into Workspace > Console via macOS Accessibility, answers read back). Every call
costs ~1 s plus transfer time. Tool-calling agents make many calls per task;
Code Mode makes one or two. The slower the channel, the bigger the win.

## Tools (the whole surface)

| Tool | What it does |
|---|---|
| `search_api(query)` | Returns matching Resolve API methods: class, name, signature/notes from Blackmagic's docs, and whether it was **verified present on this Resolve** (21.2). |
| `execute(code, mode)` | Runs a Lua program inside Resolve. `mode="dry_run"` (default) or `"apply"`. Returns the program's return value, printed output, and the change log. |
| `look(seconds[])` | Exports timeline frames with `Timeline:ExportFrame` and returns them as images, so the model can check its own edit. |
| `rollback()` | Switches back to the snapshot timeline taken before the last `apply`. |

## Safety: dry run against the real project

`dry_run` wraps `resolve` in a Lua proxy. Read calls (`Get*`, `Is*`, …) pass
through to the real API and return real data. Calls that change something
(`Set*`, `Add*`, `Delete*`, `Append*`, `Insert*`, `Import*`, `Create*`,
`Move*`, `Apply*`, …) are **recorded, not executed**, and return a stand-in.
The model sees exactly which changes its program would make, computed from
the real timeline, before anything is touched.

`apply` first duplicates the current timeline as a snapshot
(`<name> [before codemode N]`), then runs the program for real. If the program
errors, the snapshot is made current again automatically. `rollback()` does the
same on request.

## The API index

The Resolve install ships README.md + CHANGELOG.md but not the
`DaVinciResolveScript.pyi` method reference the README points to. So:

1. Collect candidate method names from the README, CHANGELOG, resolve-pilot's
   Lua and a known class/method list.
2. Probe each candidate on live objects (`type(obj.Name) == "function"`;
   unknown names come back `nil`).
3. Keep the verified ones, attach doc text and measured notes (e.g.
   `ExportFrame(frameOffset, {maxDimension=…})` works, returns base64 JPEG;
   `ExportCurrentFrameAsStill` fails on Free 21.2).

## Reuse

Transport comes from `davinci-resolve-mcp-free` (`resolve_pilot.bridge.console`);
this project adds only the Code Mode layer.

## Benchmark

Same tasks, same project (on a duplicate of "Pfarrwerfen to Grossglockner v6"),
run headless with `claude -p` in two configurations:

- **A. Tool calling** — resolve-pilot's 52 tools.
- **B. Code Mode** — the 4 tools above.

Measured per run: wall time, input/output tokens, tool calls, Console round
trips, and correctness (a checker Lua script verifies the end state).

Tasks:

1. **Report**: clips per track, total duration, the 5 shortest clips and their source files.
2. **Markers**: a blue marker at the start of every V1 clip longer than 10 s, named after its source file.
3. **Clip colors**: color V1 clips by length — under 2 s orange, 2–6 s green, over 6 s blue.
4. **Tracks**: rename V1–V3 to "Drive", "Overlays", "Titles" and lock V3.
5. **Cleanup**: remove all markers added by tasks 2 and report how many were removed.

## Deliverables

- The `resolve-codemode` MCP server.
- Benchmark results (JSON + table).
- A demo video: the same task, tool calling vs Code Mode, side by side.
- A blog post.
