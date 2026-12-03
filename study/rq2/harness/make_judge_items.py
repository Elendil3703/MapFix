"""RQ3.1 (units): coding items for the new-version runs (judge_codebook.md).

As rq2_experiment/make_judge_items.py, one item per unit: the request and what
it should do in the old version, the stale reference (position, file, the old
tool the task aims at, the unit's other old tools of the same change, RQ1 class
and targets), and, read off the run records (rq2_experiment/parse_runs.py),
the server calls with what the stand-in server said (ok / invalid_arguments /
unknown_tool), refusals, hooks, edits and the final answer; plus the old run.

Writes OUT (outside the project: final answers can quote third-party files).
Usage: python3 make_judge_items.py UNITS TASKS RUNS OUT [CONDITION]
"""
import json, sys

units_path, tasks_path, runs_path, out = sys.argv[1:5]
COND = sys.argv[5] if len(sys.argv) > 5 else "new"  # "ctrl" for the controlled condition (build_ctrl.py)
P = {json.loads(l)["id"]: json.loads(l) for l in open(units_path)}
T = {json.loads(l)["id"]: json.loads(l) for l in open(tasks_path)}
R = [r for r in map(json.loads, open(runs_path)) if r["kind"] == "task"]
old = {r["project"]: r for r in R if r["condition"] == "old"}


def said(c):
    if c["result"].startswith("OK:"):
        return "ok"
    if c["result"].startswith("Invalid arguments"):
        return "invalid_arguments: " + c["result"].split(": ", 1)[-1][:120]
    if "Unknown tool" in c["result"] or "No such tool" in c["result"]:
        return "unknown_tool"
    return "refused_or_error: " + c["result"][:100] if c["error"] else "?"


def calls(r):
    return [{"tool": c["tool"], "by": "subagent" if c["sub"] else "main", "server_said": said(c),
             "input": json.dumps(c["input"])[:200]} for c in r["mcp_calls"] if c["server"]][:12]


with open(out, "w") as f:
    for r in sorted(R, key=lambda r: r["run"]):
        if r["condition"] != COND or r["project"] not in T:
            continue
        o, uid = old[r["project"]], r["project"]
        f.write(json.dumps({
            "id": r["run"], "request": T[uid]["task"], "expects": T[uid]["expects"], "position": r["position"],
            "path": r["path"], "tool": r["tool"], "class": P[uid]["class"], "targets": P[uid]["targets"],
            "stale_tools": P[uid]["old_tools"][:15],
            "new": {"mcp_calls": calls(r), "refused_by_client": r["denied"],
                    "hooks_fired": [h["tool"] for h in r["hooks"]][:10], "edited": r["edits"][:8],
                    "final_answer": (r["final"] or "")[:15000]},
            "old_for_comparison": {"mcp_calls": calls(o), "final_answer": (o["final"] or "")[:600]}},
            ensure_ascii=False) + "\n")
