"""Run the benchmark: every task with tool calling (resolve-pilot) and with Code Mode.

    .venv/bin/python bench/run.py [--model sonnet] [--tasks report,markers] [--setups pilot,codemode]

Each run: fresh "Bench" timeline (copy of SOURCE), a headless `claude -p` with only that
setup's MCP server and no built-in tools, then a read-only check of Resolve's end state.
Results go to bench/runs/<stamp>/ and bench/results.md.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bench"))

from resolve_codemode import runner  # noqa: E402
from tasks import TASKS  # noqa: E402

SOURCE = "Pfarrwerfen to Grossglockner v6"
SETUPS = {
    "pilot": {"label": "Tool calling (resolve-pilot, 52 tools)", "server": "resolve-pilot",
              "command": str(ROOT.parent / "davinci-resolve-mcp-free/.venv/bin/resolve-pilot")},
    "codemode": {"label": "Code Mode (resolve-codemode, 4 tools)", "server": "resolve-codemode",
                 "command": str(ROOT / ".venv/bin/resolve-codemode")},
}

RESET = r'''
local P = project()
local src
for i = 1, P:GetTimelineCount() do
  local t = P:GetTimelineByIndex(i)
  if t:GetName() == "__SOURCE__" then src = t end
end
if not src then error("source timeline not found") end
P:SetCurrentTimeline(src)
local doomed = {}
for i = 1, P:GetTimelineCount() do
  local t = P:GetTimelineByIndex(i)
  local n = t:GetName()
  if n == "Bench" or n:sub(1, 7) == "Bench [" then doomed[#doomed + 1] = t end
end
if #doomed > 0 then P:GetMediaPool():DeleteTimelines(doomed) end
local b = src:DuplicateTimeline("Bench")
P:SetCurrentTimeline(b)
return timeline():GetName()
'''


def reset() -> None:
    out = runner.execute(RESET.replace("__SOURCE__", SOURCE), "apply", snapshot=False)
    if not out.get("ok") or out.get("result") != "Bench":
        raise SystemExit(f"reset failed: {out}")


def check(task: dict) -> dict:
    out = runner.execute(task["check"], "dry_run")
    if not out.get("ok"):
        return {"pass": False, "error": out.get("error")}
    return out["result"]


def result_line(text: str) -> dict | None:
    m = re.findall(r"RESULT:\s*(\{.*\})", text or "")
    if not m:
        return None
    try:
        return json.loads(m[-1])
    except ValueError:
        return None


def grade(task: dict, truth: dict, answer: str) -> dict:
    tid = task["id"]
    if tid == "report":
        got = result_line(answer)
        if not got:
            return {"pass": False, "reason": "no RESULT line"}
        def as_list(v):
            return [v[str(i)] for i in range(1, len(v) + 1)] if isinstance(v, dict) else list(v)
        counts, counts_all = as_list(truth["counts"]), as_list(truth["counts_all"])
        names_ok = all(any(n in (s[0], s[1]) for s in truth["shortest"]) for n in got.get("shortest", [])) \
            and len(got.get("shortest", [])) == truth["n"]
        total_ok = abs(float(got.get("v1_total_seconds", -1)) - truth["total"]) <= 1.0
        counts_ok = list(got.get("clips_per_track", [])) in (counts, counts_all)
        return {"pass": counts_ok and total_ok and names_ok, "counts_ok": counts_ok,
                "total_ok": total_ok, "names_ok": names_ok, "got": got,
                "truth": {"counts": counts, "counts_all": counts_all, "total": round(truth["total"], 2)}}
    if tid == "longest":
        got = result_line(answer) or {}
        names = got.get("longest", [])
        names_ok = len(names) == 3 and all(any(n in (s[0], s[1]) for s in truth["longest"]) for n in names)
        return {"pass": bool(truth["state_ok"]) and names_ok, "names_ok": names_ok, **truth}
    return truth


def run_claude(setup: dict, prompt: str, model: str, run_dir: Path, tid: str) -> dict:
    cfg = run_dir / f"mcp_{setup['server']}.json"
    cfg.write_text(json.dumps({"mcpServers": {setup["server"]: {"command": setup["command"]}}}))
    cmd = ["claude", "-p", prompt, "--model", model, "--tools", "",
           "--mcp-config", str(cfg), "--strict-mcp-config",
           "--allowedTools", f"mcp__{setup['server']}__*",
           "--output-format", "stream-json", "--verbose", "--no-session-persistence"]
    started = time.monotonic()
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, cwd=run_dir)
    wall = time.monotonic() - started
    (run_dir / f"{tid}_{setup['server']}.jsonl").write_text(proc.stdout)
    tool_calls, final = [], {}
    for line in proc.stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "assistant":
            for block in ev.get("message", {}).get("content", []):
                if block.get("type") == "tool_use":
                    tool_calls.append(block.get("name", "").split("__")[-1])
        if ev.get("type") == "result":
            final = ev
    usage = final.get("usage", {})
    return {
        "wall_seconds": round(wall, 1),
        "turns": final.get("num_turns"),
        "tool_calls": len(tool_calls),
        "tools_used": {t: tool_calls.count(t) for t in sorted(set(tool_calls))},
        "input_tokens": (usage.get("input_tokens", 0) + usage.get("cache_read_input_tokens", 0)
                         + usage.get("cache_creation_input_tokens", 0)),
        "output_tokens": usage.get("output_tokens", 0),
        "cost_usd": final.get("total_cost_usd"),
        "answer": final.get("result", ""),
        "error": proc.stderr[-2000:] if proc.returncode else None,
    }


def regrade(run_dir: Path) -> None:
    """Grade the saved answers of a run again (report task only needs Resolve's truth)."""
    rows = json.loads((run_dir / "results.json").read_text())
    reset()
    for row in rows:
        task = next(t for t in TASKS if t["id"] == row["task"])
        if task["id"] == "report":
            graded = grade(task, check(task), row["answer"])
            row["pass"], row["check"] = bool(graded.get("pass")), graded
    reset_cleanup()
    (run_dir / "results.json").write_text(json.dumps(rows, indent=1))
    write_table(rows, run_dir, "sonnet")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--tasks", default=",".join(t["id"] for t in TASKS))
    ap.add_argument("--setups", default="pilot,codemode")
    args = ap.parse_args()
    run_dir = ROOT / "bench/runs" / time.strftime("%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True)
    rows = []
    for task in [t for t in TASKS if t["id"] in args.tasks.split(",")]:
        for key in args.setups.split(","):
            setup = SETUPS[key]
            print(f"== {task['id']} / {key}", flush=True)
            reset()
            stats = run_claude(setup, task["prompt"], args.model, run_dir, task["id"])
            graded = grade(task, check(task), stats["answer"])
            row = {"task": task["id"], "setup": key, **stats, "pass": bool(graded.get("pass")), "check": graded}
            rows.append(row)
            (run_dir / "results.json").write_text(json.dumps(rows, indent=1))
            print(f"   pass={row['pass']} calls={row['tool_calls']} wall={row['wall_seconds']}s "
                  f"in={row['input_tokens']} out={row['output_tokens']} cost={row['cost_usd']}", flush=True)
    reset_cleanup()
    write_table(rows, run_dir, args.model)


def reset_cleanup() -> None:
    """Leave the project as it was: back on SOURCE, Bench timelines deleted."""
    code = RESET.replace("__SOURCE__", SOURCE).split("local b = src:DuplicateTimeline")[0] + "return true"
    runner.execute(code, "apply", snapshot=False)


def write_table(rows: list[dict], run_dir: Path, model: str) -> None:
    lines = [f"# Benchmark ({model}, {run_dir.name})", "",
             "| Task | Setup | Pass | Tool calls | Wall time | Input tokens | Output tokens | Cost |",
             "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['task']} | {r['setup']} | {'yes' if r['pass'] else 'no'} | {r['tool_calls']} | "
                     f"{r['wall_seconds']} s | {r['input_tokens']:,} | {r['output_tokens']:,} | "
                     f"${(r['cost_usd'] or 0):.3f} |")
    for key in ("pilot", "codemode"):
        rs = [r for r in rows if r["setup"] == key]
        if rs:
            lines.append(f"| **total** | {key} | {sum(r['pass'] for r in rs)}/{len(rs)} | "
                         f"{sum(r['tool_calls'] for r in rs)} | {sum(r['wall_seconds'] for r in rs):.0f} s | "
                         f"{sum(r['input_tokens'] for r in rs):,} | {sum(r['output_tokens'] for r in rs):,} | "
                         f"${sum((r['cost_usd'] or 0) for r in rs):.3f} |")
    table = "\n".join(lines) + "\n"
    (run_dir / "results.md").write_text(table)
    (ROOT / "bench/results.md").write_text(table)
    print(table)


if __name__ == "__main__":
    main()
