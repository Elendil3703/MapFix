"""Items for the task-need check: one item per removed tool (RQ1 class removal) that an RQ3.2 group
or an RQ3.1 case holds, with the RQ3.1 tasks written for it. Coders judge what became of the tool's job in the
new version and whether the job is still needed (task_need_codebook.md).
Usage: python3 task_need_items.py DATASET_DIR OUT_DIR   (reads data/*_units.jsonl, data/*_groups.jsonl, the per-agent work folders under $RQ2_WORK_ROOT)
"""
import collections, json, os, re, sys
ds, out = sys.argv[1:3]
here = os.path.dirname(os.path.abspath(__file__))
home = os.environ.get("RQ2_WORK_ROOT", "work")  # root that holds one work folder per agent
W = {"claude": "claude-code", "codex": "codex", "cursor": "cursor", "copilot": "copilot", "opencode": "opencode"}
slug = lambda s: re.sub(r"[^\w.-]+", "_", s)
src = open(os.path.join(ds, "rq1_notice.py")).read()
REPO = dict(re.findall(r'"((?:npm|pypi|git|docker):[^"]+)": "([\w.-]+/[\w.-]+)"', src[src.index("REPO = {"):src.index("MORE_RELEASES")]))
hid = collections.defaultdict(set)
for r in map(json.loads, open(os.path.join(ds, "rq1_hidden.jsonl"))):
    hid[(r["server"], r["tool"])].add(r["in_new_code"])
lists = {}
def versions(pkg):
    if pkg not in lists:
        lists[pkg] = [r for r in map(json.loads, open(os.path.join(ds, "tools", slug(pkg) + ".jsonl"))) if r["status"] == "ok"]
    return lists[pkg]
items = {}
def item(pkg, tool, old, new):
    k = (pkg, tool)
    if k not in items:
        vs = {r["version"]: r for r in versions(pkg)}
        desc = next((t.get("description") for t in vs.get(old, {}).get("tools", []) if t["name"] == tool), None)
        if desc is None:
            for r in reversed(versions(pkg)):
                desc = next((t.get("description") for t in r["tools"] if t["name"] == tool), None)
                if desc is not None:
                    old = r["version"]
                    break
        items[k] = {"item": f"t{len(items) + 1:03d}", "server": pkg, "repository": REPO.get(pkg), "tool": tool, "old_version": old,
                    "new_version": new, "old_description": (desc or "")[:1500],
                    "name_found_in_new_code": sorted(hid.get(k, [])) or None,
                    "new_tools": [f"{t['name']}: {(t.get('description') or '').strip().splitlines()[0][:160] if (t.get('description') or '').strip() else ''}"
                                  for t in vs[new]["tools"]], "tasks": {}, "in_groups": 0}
    return items[k]
for a, w in W.items():
    valid = set(json.load(open(os.path.join(here, "data", f"task_validity_{a}.json")))["valid"])
    codes = {json.loads(l)["id"].split("-")[0] for l in open(f"{home}/{w}/judging/final.jsonl")}
    ti = {r["id"]: r for r in map(json.loads, open(f"{home}/{w}/task_inputs.jsonl"))}
    tk = {r["id"]: r["task"] for r in map(json.loads, open(f"{home}/{w}/tasks.jsonl"))}
    for u in map(json.loads, open(os.path.join(here, "data", f"{a}_units.jsonl"))):
        if u["class"] == "\u5220\u9664" and u["id"] in valid and u["id"] in codes:
            item(u["package"], ti[u["id"]]["tool"], u["old"], u["new"])["tasks"][f"{a}:{u['id']}"] = tk[u["id"]]
    for g in map(json.loads, open(os.path.join(here, "data", f"{a}_groups.jsonl"))):
        for s in g["stale"]:
            if s["class"] == "\u5220\u9664":
                item(g.get("package") or g["server"], s["tool"], g["old"], g["new"])["in_groups"] += 1
rows = sorted(items.values(), key=lambda r: (r["server"], r["tool"]))
os.makedirs(out, exist_ok=True)
by = collections.defaultdict(list)
for r in rows:
    s = r["server"]
    by["xcode" if "xcodebuild" in s else "taskmaster" if "task-master" in s else "serena" if "serena" in s else "rest"].append(r)
for b, rs in by.items():
    with open(os.path.join(out, f"items_{b}.jsonl"), "w") as f:
        for r in rs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(b, len(rs), "tools", sum(len(r["tasks"]) for r in rs), "tasks", os.path.getsize(os.path.join(out, f"items_{b}.jsonl")) // 1024, "KB")
print("tools", len(rows), "tasks", sum(len(r["tasks"]) for r in rows), "no description", sum(not r["old_description"] for r in rows), "no repo", {r["server"] for r in rows if not r["repository"]})
