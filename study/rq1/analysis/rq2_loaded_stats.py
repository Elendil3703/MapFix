"""Original script behind the downstream numbers of paper Sections 4.2.1 and 4.2.2: the projects with stale tool
names (sample E: 218 projects, 26 servers), their locations, and the drift categories of their stale names.
It reads the stale tool names that a project's own agent loads (step6_stale_loaded.jsonl, published as
dataset/stale_tool_names.jsonl).

Project = one (server, repository) pair of the sample. A reference belongs to the latest main-line change
that removed its tool (rq1_coded.jsonl, published as dataset/removed_tools.jsonl; a remote server uses its
package's history).
  projects, servers, distinct stale names per project, and a split that the paper does not report:
         every stale name of the project is off by default in the newest version (it comes back when the
         server's options are turned on, ../fate_table/switch_tools.jsonl) against the rest. Only this split
         ("only_off_by_default" / "removed_or_replaced") depends on that file; see MANIFEST.
  positions: projects per location (allow rule, tool list of a subagent or agent file, allowed-tools of
         a skill or command, hook matcher, instruction text)
  occurrences (one file, one position, one change) and projects, location by drift category
Also the distinct stale names by package.
Usage: python3 rq2_loaded_stats.py DATA_DIR [STALE_LOADED_JSONL] [OUT_JSON]
"""
import collections, json, os, statistics, sys

d = sys.argv[1]
path = sys.argv[2] if len(sys.argv) > 2 else os.path.join(d, "step6_stale_loaded.jsonl")
CLASS = {"1→1": "rename", "n→1": "merge", "1→n": "split", "n→m": "regroup", "1→0": "deletion"}
sel = json.load(open(os.path.join(d, "server_list.json")))
package_of = {x["server"]: x["package"] for x in sel["remote"]}
change = {}
for r in map(json.loads, open(os.path.join(d, "rq1_coded.jsonl"))):
    k = (r["server"], r["tool"])
    if k not in change or r["to_date"] > change[k]["to_date"]:
        change[k] = {"from": r["from"], "to": r["to"], "group": r.get("group") or r["tool"], "class": CLASS[r["class"]], "to_date": r["to_date"]}
switch_on = collections.defaultdict(set)      # newest version, any server option turned on (all tools, or one group)
for r in map(json.loads, open(os.path.join(d, "..", "fate_table", "switch_tools.jsonl"))):
    if r["status"] == "ok" and (r["label"] != "default" or r["env"] or r["args"]):
        switch_on[r["server"]] |= set(r["tools"])
rows = [json.loads(l) for l in open(path)]
tools, pos, occ = collections.defaultdict(set), collections.defaultdict(set), set()
for r in rows:
    pair, sid = (r["server"], r["repo"]), package_of.get(r["server"], r["server"])
    c = change[(sid, r["tool"])]
    tools[pair].add(r["tool"])
    pos[r["position"]].add(pair)
    occ.add((pair, r["path"], r["position"], c["from"], c["to"], c["group"], c["class"]))


def hidden(pair):
    sid = package_of.get(pair[0], pair[0])
    return all(t in switch_on.get(sid, ()) for t in tools[pair])


n = [len(v) for v in tools.values()]
only_off = {p for p in tools if hidden(p)}
POS, CLS = ["text", "tool_list", "allow", "allowed_tools", "hook"], ["rename", "merge", "split", "deletion", "regroup"]
by_occ = collections.Counter((o[2], o[6]) for o in occ)
by_proj = collections.defaultdict(set)
for o in occ:
    by_proj[(o[2], o[6])].add(o[0])
    by_proj[(o[2], "any")].add(o[0])
    by_proj[("any", o[6])].add(o[0])
res = {"references": len(rows), "projects": len(tools), "repositories": len({p[1] for p in tools}), "servers": len({p[0] for p in tools}),
       "only_off_by_default": len(only_off), "removed_or_replaced": len(tools) - len(only_off),
       "only_off_by_server": dict(collections.Counter(p[0] for p in only_off)),
       "names_per_project": {"median": statistics.median(n), "max": max(n)},
       "positions": {p: len(pos[p]) for p in POS} | {"other": sorted(set(pos) - set(POS))},
       "one_position_only": sum(sum(p in pos[k] for k in pos) == 1 for p in tools),
       "occurrences": len(occ),
       "occ_table": {p: {c: by_occ[(p, c)] for c in CLS} | {"all": sum(by_occ[(p, c)] for c in CLS)} for p in POS}
                    | {"any": {c: sum(by_occ[(p, c)] for p in POS) for c in CLS}},
       "project_table": {p: {c: len(by_proj[(p, c)]) for c in CLS} | {"all": len(by_proj[(p, "any")])} for p in POS}
                        | {"any": {c: len(by_proj[("any", c)]) for c in CLS}},
       "taskmaster_deletion_occurrences": sum(o[6] == "deletion" and "task-master" in o[0][0] for o in occ),
       "distinct_stale_names": len({(package_of.get(p[0], p[0]), t) for p in tools for t in tools[p]})}
if len(sys.argv) > 3:
    json.dump(res, open(sys.argv[3], "w"), ensure_ascii=False, indent=1)
print(json.dumps(res, ensure_ascii=False, indent=1))
