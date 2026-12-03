"""Paper Section 4.2.1 (pinning and affected projects): keep only stale references that the project's
own agent actually loads. The output is published as dataset/stale_tool_names.jsonl.

A reference counts when an agent that reads its file has this server in the
project's MCP config (project sample, `agents`). The reading agent is the one
step6_summary.py assigned to the file; AGENTS.md (any directory) is read by all five
agents; other shared files (SKILL.md outside every agent's skill folder, e.g.
skills/, docs/zh-CN/skills/, archived copies) are loaded by no agent and are
dropped. Unpinned pairs only, minus pairs whose default-off tools are turned
on or cannot be judged (default_off_check.jsonl), minus single names the
project's own configuration still loads for every agent that reads the file,
and files whose only reading agents have the server switched off
(enabled_tools.jsonl, written by enabled_check.py). Both inputs are staged in study/rq1/data/.

Writes step6_stale_loaded.jsonl (the step6_stale_refs rows that count).
Usage: python3 step6_loaded.py DATA_DIR
"""
import json, os, sys

d = sys.argv[1]
AGENTS = ["claude", "cursor", "vscode", "codex", "opencode"]
cfg = {(r["server"], r["repo"]): set(r["agents"]) for r in map(json.loads, open(os.path.join(d, "sample_projects.jsonl")))}
drop = {(x["server"], x["repo"]) for x in map(json.loads, open(os.path.join(d, "default_off_check.jsonl"))) if x["status"] != "off"}
on = {(x["server"], x["repo"], x["agent"], x["tool"]) for x in map(json.loads, open(os.path.join(d, "enabled_tools.jsonl")))}


def still_loaded(r, agent):
    return (r["server"], r["repo"], agent, r["tool"]) in on or (r["server"], r["repo"], agent, "*") in on


def readers(r):
    if r["agent"] != "shared":
        return {r["agent"]}
    return set(AGENTS) if os.path.basename(r["path"]) == "AGENTS.md" else set()


n = 0
with open(os.path.join(d, "step6_stale_loaded.jsonl"), "w") as f:
    for line in open(os.path.join(d, "step6_stale_refs.jsonl")):
        r = json.loads(line)
        pair = (r["server"], r["repo"])
        if r["pin"] == "exact" or pair in drop or not (readers(r) & cfg[pair]):
            continue
        if all(still_loaded(r, a) for a in readers(r) & cfg[pair]):
            continue
        f.write(line)
        n += 1
print(n, "references kept")
