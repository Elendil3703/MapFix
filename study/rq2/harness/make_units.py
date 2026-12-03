"""RQ3.1 research units: one per (project, agent, position, RQ1 class).

Input: dataset/step6_stale_loaded.jsonl (the RQ2 stale references), mapped to
their RQ1.2 change (the latest main-line change that removed the tool; remote
servers use their package's history, as in step6_latest.py). Inside one unit
the concrete (file, change) is drawn at random (fixed seed), so a project whose
Cursor rules name three deleted tools gets one deletion unit, not three.
The agent is the one that reads the file and has this server in the project's
MCP config; AGENTS.md goes to every configured agent (as in step6_loaded.py).

Writes data/units.jsonl: id, server, repo, agent, position, class, path, change
(from, to), old tools of the change written in that file, their targets.
Usage: python3 make_units.py DATASET_DIR
"""
import collections, json, os, random, sys

d = sys.argv[1]
here = os.path.dirname(os.path.abspath(__file__))
AGENTS = ["claude", "cursor", "vscode", "codex", "opencode"]
CLASS = {"1→1": "\u91cd\u547d\u540d", "n→1": "\u5408\u5e76", "1→n": "\u62c6\u5206", "n→m": "\u91cd\u7ec4", "1→0": "\u5220\u9664"}
cfg = {(r["server"], r["repo"]): set(r["agents"]) for r in map(json.loads, open(os.path.join(d, "sample_projects.jsonl")))}
sel = json.load(open(os.path.join(d, "server_list.json")))
package_of = {x["server"]: x["package"] for x in sel["remote"]}
change = {}
for r in map(json.loads, open(os.path.join(d, "rq1_coded.jsonl"))):
    k = (r["server"], r["tool"])
    if k not in change or r["to_date"] > change[k]["to_date"]:
        change[k] = {"from": r["from"], "to": r["to"], "group": r.get("group") or r["tool"],
                     "class": r["class"], "targets": r["targets"], "to_date": r["to_date"]}

cand = collections.defaultdict(lambda: collections.defaultdict(set))
for r in map(json.loads, open(os.path.join(d, "step6_stale_loaded.jsonl"))):
    pair = (r["server"], r["repo"])
    c = change[(package_of.get(r["server"], r["server"]), r["tool"])]
    readers = {r["agent"]} if r["agent"] != "shared" else set(AGENTS)
    for a in sorted(readers & cfg[pair]):
        unit = (r["server"], r["repo"], a, r["position"], CLASS[c["class"]])
        cand[unit][(r["path"], c["from"], c["to"], c["group"])].add((r["tool"], tuple(c["targets"])))

rng = random.Random(20261101)
os.makedirs(os.path.join(here, "data"), exist_ok=True)
with open(os.path.join(here, "data", "units.jsonl"), "w") as f:
    for i, unit in enumerate(sorted(cand)):
        key = rng.choice(sorted(cand[unit]))
        tools = sorted(cand[unit][key])
        f.write(json.dumps({"id": f"u{i + 1:03d}", **dict(zip(("server", "repo", "agent", "position", "class"), unit)),
                            "path": key[0], "from": key[1], "to": key[2],
                            "old_tools": [t for t, _ in tools], "targets": sorted({x for _, ts in tools for x in ts}),
                            "alternatives": len(cand[unit])}, ensure_ascii=False) + "\n")
units = [json.loads(l) for l in open(os.path.join(here, "data", "units.jsonl"))]
print(len(units), "units,", len({(u["server"], u["repo"]) for u in units}), "projects")
for k in ("agent", "position", "class"):
    print(k, dict(collections.Counter(u[k] for u in units)))
print("task-master-ai", sum("task-master" in u["server"] for u in units))
