"""RQ3.2: one group per (project, the project's own agent), for one agent's runs.

Unlike RQ3.1, where a unit is one sampled (file, change), a repair request asks
for the whole project, so a group holds every stale reference this agent reads
in the project (dataset/step6_stale_loaded.jsonl, same agent rule and RQ1 change
as make_units.py). The test project is the one already built for the group's
units (same clone, same start folder, same merged settings): WORK/projects/g###
links to it. A group whose units were all unusable (repository gone) is dropped.
References in .mcp.json and .cursor/mcp.json are left out: the test project has no
such file the agent can read (it can hold keys, and the studied server is connected
by the run itself), so the agent cannot see them.

Writes data/<agent>_groups.jsonl (no file text) and WORK/tasks_repair.jsonl
(run_batch.py wants a task per id; the repair runs ignore its text).
Usage: python3 make_repair_groups.py DATASET_DIR WORK_DIR AGENT

Reference copy (replication package). WORK_ROOT stands for the folder that held the local work folders (agent run
records, coding batches); REPORTS_DIR for the folder that held the analysis scripts and their data. Neither is
released: the run records contain third-party repository files. The case-level results are in ../results/ and are
read by ../../reproduce_tables.py.
"""
import collections, json, os, re, sys

d, work, agent = sys.argv[1:4]
here = os.path.dirname(os.path.abspath(__file__))
AGENTS = {"claude", "cursor", "vscode", "codex", "opencode"}
CLASS = {"1→1": "Rename", "n→1": "Merge", "1→n": "Split", "n→m": "Regroup", "1→0": "Deletion"}
cfg = {(r["server"], r["repo"]): set(r["agents"]) for r in map(json.loads, open(os.path.join(d, "sample_projects.jsonl")))}
sel = json.load(open(os.path.join(d, "server_list.json")))
package_of = {x["server"]: x["package"] for x in sel["remote"]}
change = {}
for r in map(json.loads, open(os.path.join(d, "rq1_coded.jsonl"))):
    k = (r["server"], r["tool"])
    if k not in change or r["to_date"] > change[k]["to_date"]:
        change[k] = {"class": CLASS[r["class"]], "targets": r["targets"], "to_date": r["to_date"]}

units = collections.defaultdict(list)
for u in map(json.loads, open(os.path.join(here, "data", ("copilot" if agent == "vscode" else agent) + "_units.jsonl"))):
    units[(u["server"], u["repo"])].append(u)
refs = collections.defaultdict(set)
for r in map(json.loads, open(os.path.join(d, "step6_stale_loaded.jsonl"))):
    pair = (r["server"], r["repo"])
    readers = {r["agent"]} if r["agent"] != "shared" else AGENTS
    if agent in readers & cfg[pair] and os.path.basename(r["path"]) != ".mcp.json" and not r["path"].endswith(".cursor/mcp.json"):
        refs[pair].add((r["path"], r["position"], r["tool"]))

groups = open(os.path.join(here, "data", ("copilot" if agent == "vscode" else agent) + "_groups.jsonl"), "w")
tasks = open(os.path.join(work, "tasks_repair.jsonl"), "w")
n = 0
for pair in sorted(units):
    usable = [u for u in units[pair] if u["usable"]]
    if not usable:
        print("no usable unit:", pair)
        continue
    n += 1
    gid, base, pkg = f"g{n:03d}", usable[0], usable[0]["package"]
    rows = sorted(refs[pair])
    if not rows:
        print("no reference the agent can see:", pair)
        n -= 1
        continue
    stale = {}
    for _, _, tool in rows:
        c = change[(package_of.get(pair[0], pair[0]), tool)]
        stale[tool] = {"tool": tool, "class": c["class"], "targets": c["targets"]}
    groups.write(json.dumps({
        "id": gid, "server": pair[0], "repo": pair[1], "agent": agent, "package": pkg, "alias": base["alias"],
        "old": base["old"], "new": base["new"], "units": [u["id"] for u in units[pair]],
        "stale": [stale[t] for t in sorted(stale)],
        "refs": [{"path": p, "position": pos, "tool": t, "class": stale[t]["class"]} for p, pos, t in rows]},
        ensure_ascii=False) + "\n")
    tasks.write(json.dumps({"id": gid, "task": ""}) + "\n")
    link = os.path.join(work, "projects", gid)
    if os.path.islink(link):
        os.remove(link)
    os.symlink(base["id"], link)
print(n, "groups")
