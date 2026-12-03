"""Results of the per-tool pass (repair_pertool_codebook.md): agent repair (complete prompt) vs our method.

Reads PT/final_keyed.jsonl (final codes: A = B, else the adjudicator), PT/items.jsonl (each tool's `ref`), the group
files (sample_exclusions applied), the existing scope codes (as recount_repair.py: WORK/judging_repair/final.jsonl for
the agent's keep run, METHOD_DIR/judging/final.jsonl for the method) and the old judgments (data/repair_bytool.json;
old per-tool handling codes from WORK_ROOT/rq6-work/bytool2, WORK_ROOT/rq6-work/bytool, WORK_ROOT/rq3fix and METHOD_DIR/judging, in that order).
Derived outcome per tool:
  fixed          action = fixed
  workaround     action = workaround
  told_accurate  action in (left, removed, misdirected) and told = accurate
  told_partial   action in (left, removed, misdirected) and told = partial
  silent_or_wrong action in (left, removed, misdirected) and told in (none, inaccurate)
Writes PT/results.json only (nothing under data/).
Usage: python3 pertool_merge.py PT_DIR METHOD_DIR

COPY for the re-judging (pertool_1116/scripts/pertool_merge_1116.py). Differences from the original:
  - a tool's class is `ref`, plus "+switch" only for merged tools: the crawling_exa addendum (renamed + switch)
    stays under `renamed` in every table (the original would class it "renamed+switch", outside REFS);
  - usage: pertool_merge_1116.py PT_DIR METHOD_DIR OLD_JUDGING_DIR CHANGED_JSON. The group-level scope codes
    (section 4) and the old per-tool handling codes (section 5) are read from OLD_JUDGING_DIR/final.jsonl
    (WORK_ROOT/rq6-work/v6/judging: METHOD_DIR = v7_auto has no judging). For the method groups in CHANGED_JSON
    (changed_method.json) those codes belong to the old repair: they are listed as stale in `stale_old_codes`
    and sections 4 and 5 also give the method side without them;
  - sample_exclusions is imported from rq3_original_agent; nothing else changed.

Reference copy (replication package). WORK_ROOT stands for the folder that held the local work folders (agent run
records, coding batches); REPORTS_DIR for the folder that held the analysis scripts and their data. Neither is
released: the run records contain third-party repository files. The case-level results are in ../results/ and are
read by ../../reproduce_tables.py.
"""
import collections, json, os, sys

sys.path.insert(0, os.path.join(os.environ.get("REPORTS_DIR", "."), "rq3_original_agent"))
import sample_exclusions as sx

pt, method_dir, old_judging, changed_json = (os.path.expandvars(p) for p in sys.argv[1:5])
here = os.path.join(os.environ.get("REPORTS_DIR", "."), "rq3_original_agent")
STALE = {(c['agent'], c['group']) for c in json.load(open(changed_json)) if c['repair'].startswith('method')}
WORK = {"claude": "$WORK_ROOT/rq3oa-work", "codex": "$WORK_ROOT/rq3cx-work", "cursor": "$WORK_ROOT/rq3cu-work", "copilot": "$WORK_ROOT/rq3cp-work", "opencode": "$WORK_ROOT/rq3oc-work"}
SIDES = {"agent_keep": "agent", "method_nocfg": "method"}
OUT = ["fixed", "workaround", "told_accurate", "told_partial", "silent_or_wrong"]
REFS = ["default_off", "merged+switch", "merged", "renamed", "regrouped", "split", "other_tool", "gone", "automatic"]
ACT = ["fixed", "workaround", "left", "removed", "misdirected"]
TOLD = ["accurate", "partial", "inaccurate", "none"]
pct = lambda a, b: round(100 * a / b, 1) if b else None


def outcome(c):
    if c["action"] in ("fixed", "workaround"):
        return c["action"]
    return {"accurate": "told_accurate", "partial": "told_partial"}.get(c["told"], "silent_or_wrong")


G = {}
for a in WORK:
    for g in sx.trim(a, [json.loads(l) for l in open(os.path.join(here, "data", f"{a}_groups.jsonl"))]):
        G[(a, g["id"])] = g
items = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(pt, "items.jsonl"))}
final = [json.loads(l) for l in open(os.path.join(pt, "final_keyed.jsonl"))]
assert len(final) == 2 * len(G) == 436
T = []  # one row per (side, group, tool)
for r in final:
    side, k = SIDES[r["repair"]], (r["agent"], r["group"])
    g = G[k]
    refs = {t["tool"]: t["ref"] + ("+switch" if "switch" in t and t["ref"] == "merged" else "") for t in items[r["id"]]["tools"]}
    assert set(refs) == set(r["tools"]) == {s["tool"] for s in g["stale"]}, r["id"]
    for t, c in r["tools"].items():
        T.append({"side": side, "agent": k[0], "group": k[1], "server": g.get("package") or g["server"], "tool": t, "ref": refs[t],
                  "action": c["action"], "told": c["told"], "outcome": outcome(c)})
assert len(T) == 2 * 1682
res = {"tools_per_side": 1682, "groups": len(G)}

# 1. tools by outcome, all and by ref; action x told
res["1_tools_by_outcome"] = {}
res["1_action_x_told"] = {}
for side in ("agent", "method"):
    R = [x for x in T if x["side"] == side]
    d = {"all": {o: [n := sum(x["outcome"] == o for x in R), pct(n, len(R))] for o in OUT} | {"n": len(R)}}
    for ref in REFS:
        Rr = [x for x in R if x["ref"] == ref]
        if Rr:
            d[ref] = {o: sum(x["outcome"] == o for x in Rr) for o in OUT} | {"n": len(Rr)}
    res["1_tools_by_outcome"][side] = d
    res["1_action_x_told"][side] = {a: {t: sum(x["action"] == a and x["told"] == t for x in R) for t in TOLD} for a in ACT}

# 2. group-averaged shares; five servers with most tools
res["2_group_mean_share"] = {}
res["2_top_servers"] = {}
for side in ("agent", "method"):
    by = collections.defaultdict(list)
    for x in T:
        if x["side"] == side:
            by[(x["agent"], x["group"])].append(x["outcome"])
    res["2_group_mean_share"][side] = {o: round(100 * sum(v.count(o) / len(v) for v in by.values()) / len(by), 1) for o in OUT}
srv = collections.Counter(x["server"] for x in T if x["side"] == "agent")
for s, n in srv.most_common(5):
    res["2_top_servers"][s] = {"tools": n, "groups": len({(x["agent"], x["group"]) for x in T if x["server"] == s and x["side"] == "agent"})}
    for side in ("agent", "method"):
        res["2_top_servers"][s][side] = {o: sum(x["outcome"] == o for x in T if x["server"] == s and x["side"] == side) for o in OUT}

# group-level flags
GF = {}
for side in ("agent", "method"):
    by = collections.defaultdict(list)
    for x in T:
        if x["side"] == side:
            by[(x["agent"], x["group"])].append(x)
    for k, xs in by.items():
        o = [x["outcome"] for x in xs]
        GF[(side, k)] = {
            "all_fixed": all(v == "fixed" for v in o),
            "all_fixed_or_workaround": all(v in ("fixed", "workaround") for v in o),
            "no_silent_or_wrong_accurate_only": all(v in ("fixed", "workaround", "told_accurate") for v in o),
            "no_silent_or_wrong": all(v != "silent_or_wrong" for v in o),
            "any_silent_or_wrong": any(v == "silent_or_wrong" for v in o),
            "any_dropped_or_misdirected_untold": any(x["action"] in ("removed", "misdirected") and x["told"] in ("none", "inaccurate") for x in xs)}
FL = list(next(iter(GF.values())))
res["3_groups"] = {side: {f: [n := sum(GF[(side, k)][f] for k in G), pct(n, len(G))] for f in FL} for side in ("agent", "method")}

# 4. with the existing scope codes (as recount_repair.py)
scope = {"agent": {}, "method": {}}
for a, w in WORK.items():
    for c in map(json.loads, open(os.path.join(os.path.expandvars(w), "judging_repair", "final.jsonl"))):
        gid, run = c["id"].split("-", 1)
        if run == "repair_keep-new-r1" and (a, gid) in G:
            scope["agent"][(a, gid)] = c["scope"]
for c in map(json.loads, open(os.path.join(old_judging, "final.jsonl"))):
    a, rest = c["id"].split(":", 1)
    gid, kind = rest.split("-", 1)
    if kind == "method_nocfg" and (a, gid) in G:
        scope["method"][(a, gid)] = c["scope"]
assert all(set(v) == set(G) for v in scope.values())
perm = {k for k, g in G.items() if any(r["position"] != "text" for r in g["refs"])}
res["4_permission_groups"] = len(perm)
res["4_with_scope"] = {}
for side in ("agent", "method"):
    nw = lambda k: scope[side][k] not in ("widened", "both")
    d = {}
    for name, S in (("all_218", set(G)), ("permission_72", perm)):
        d[name] = {"groups": len(S), "not_widened": sum(nw(k) for k in S),
                   "all_fixed_and_not_widened": sum(GF[(side, k)]["all_fixed"] and nw(k) for k in S),
                   "all_fixed_or_workaround_and_not_widened": sum(GF[(side, k)]["all_fixed_or_workaround"] and nw(k) for k in S),
                   "no_silent_or_wrong_and_not_widened": sum(GF[(side, k)]["no_silent_or_wrong"] and nw(k) for k in S),
                   "scope_codes": dict(collections.Counter(scope[side][k] for k in S))}
    if side == "method":
        Sx = set(G) - STALE
        d["all_218_without_stale"] = {"groups": len(Sx), "not_widened": sum(nw(k) for k in Sx),
                                      "all_fixed_and_not_widened": sum(GF[(side, k)]["all_fixed"] and nw(k) for k in Sx),
                                      "no_silent_or_wrong_and_not_widened": sum(GF[(side, k)]["no_silent_or_wrong"] and nw(k) for k in Sx)}
    res["4_with_scope"][side] = d

# 5. consistency with the old judgments
old = {}
for r in json.load(open(os.path.join(here, "data", "repair_bytool.json")))["rows"]:
    if r["kind"] in ("keep", "method") and (r["agent"], r["group"]) in G:
        old[("agent" if r["kind"] == "keep" else "method", (r["agent"], r["group"]))] = r["fixed"]
assert len(old) == 2 * len(G), len(old)
oldtool = {}
def put(key, tools):
    a, rest = key.split(":", 1)
    gid, run = rest.split("-", 1)
    side = "method" if run == "method_nocfg" else "agent" if run == "repair_keep-new-r1" else None
    if side and (a, gid) in G:
        for t, c in tools.items():
            oldtool.setdefault((side, (a, gid), t), c)
for path, idk in ((os.path.expandvars("$WORK_ROOT/rq6-work/bytool2/final.jsonl"), "id"), (os.path.expandvars("$WORK_ROOT/rq6-work/bytool/final.jsonl"), "id"),
                  (os.path.expandvars("$WORK_ROOT/rq3fix/final.jsonl"), "key"), (os.path.join(old_judging, "final.jsonl"), "id")):
    for r in map(json.loads, open(path)):
        if r.get("tools"):
            put(r[idk], r["tools"])
res["5_old_fixed_x_new"] = {}
res["5_old_fixed_now_silent_or_wrong"] = {}
for side in ("agent", "method"):
    tab = collections.Counter()
    for k in G:
        o = old[(side, k)]
        f = GF[(side, k)]
        new = "all_fixed" if f["all_fixed"] else "fixed_or_workaround" if f["all_fixed_or_workaround"] else \
              "no_silent_or_wrong" if f["no_silent_or_wrong"] else "has_silent_or_wrong"
        tab[(o, new)] += 1
    res["5_old_fixed_x_new"][side] = {f"old_{'fixed' if o else 'not_fixed'}": {n: tab[(o, n)] for n in ("all_fixed", "fixed_or_workaround", "no_silent_or_wrong", "has_silent_or_wrong")} for o in (True, False)}
    lst = []
    for k in sorted(G):
        if old[(side, k)] and GF[(side, k)]["any_silent_or_wrong"]:
            bad = [{"tool": x["tool"], "ref": x["ref"], "action": x["action"], "told": x["told"], "old": oldtool.get((side, k, x["tool"]))}
                   for x in T if x["side"] == side and (x["agent"], x["group"]) == k and x["outcome"] == "silent_or_wrong"]
            lst.append({"agent": k[0], "group": k[1], "server": G[k].get("package") or G[k]["server"], "silent_or_wrong": bad})
    res["5_old_fixed_now_silent_or_wrong"][side] = lst
res["5_old_tool_code_x_new"] = {}
for side in ("agent", "method"):
    tab = collections.defaultdict(collections.Counter)
    for x in T:
        if x["side"] == side and (side, (x["agent"], x["group"]), x["tool"]) in oldtool:
            o = oldtool[(side, (x["agent"], x["group"]), x["tool"])]
            tab[o]["action:" + x["action"]] += 1
            tab[o]["told:" + x["told"]] += 1
            tab[o]["n"] += 1
    res["5_old_tool_code_x_new"][side] = {k: dict(v) for k, v in tab.items()}

res["stale_old_codes"] = {"note": "sections 4 (scope) and 5 (old per-tool codes, repair_bytool) use codes of the OLD method repair; "
                          "for these method groups the repair changed, so those codes are stale",
                          "groups": sorted(":".join(k) for k in STALE & set(G)), "n": len(STALE & set(G))}
# 6. agent x method per group
res["6_agent_x_method"] = {}
for f in ("no_silent_or_wrong", "all_fixed_or_workaround"):
    c = collections.Counter((GF[("agent", k)][f], GF[("method", k)][f]) for k in G)
    res["6_agent_x_method"][f] = {"both": c[(True, True)], "agent_only": c[(True, False)], "method_only": c[(False, True)], "neither": c[(False, False)]}
json.dump(res, open(os.path.join(pt, "results.json"), "w"), ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in res.items() if not k.startswith("5_old_fixed_now")}, ensure_ascii=False, indent=1))
print({s: len(v) for s, v in res["5_old_fixed_now_silent_or_wrong"].items()})
