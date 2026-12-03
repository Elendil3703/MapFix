"""The RQ4.3 / RQ6.4 permission table, read-only, exactly as rq3_original_agent/recount_repair.py computes it
(that script also rewrites data/recount_repair.json, so it is not run here).

Groups: the 218 repair groups after sample_exclusions.trim; the 72 = groups with at least one stale reference
whose `position` is not `text` (allow, ask/deny, tool_list, allowed_tools, hook ...), from data/<agent>_groups.jsonl.
Rows: the group-level `scope` code (repair_codebook.md Q2) of the agent's keep run (WORK/judging_repair/final.jsonl,
run repair_keep-new-r1) and of the method's repair (METHOD_FINAL, id <agent>:<group>-method_nocfg), mapped
kept -> permission unchanged, widened|both -> widened, narrowed -> narrowed only, na -> permission positions not edited.
Also wider_told (the group-level `told` of widened groups) and the merge/regroup split, as recount_repair.py.
Usage (module): table(METHOD_FINAL_PATH) -> dict

Reference copy (replication package). WORK_ROOT stands for the folder that held the local work folders (agent run
records, coding batches); REPORTS_DIR for the folder that held the analysis scripts and their data. Neither is
released: the run records contain third-party repository files. The case-level results are in ../results/ and are
read by ../../reproduce_tables.py.
"""
import collections, json, os, sys
R = os.path.join(os.environ.get("REPORTS_DIR", "."), "rq3_original_agent")
sys.path.insert(0, R)
import sample_exclusions as sx
WORK = {"claude": "$WORK_ROOT/rq3oa-work", "codex": "$WORK_ROOT/rq3cx-work", "cursor": "$WORK_ROOT/rq3cu-work", "copilot": "$WORK_ROOT/rq3cp-work", "opencode": "$WORK_ROOT/rq3oc-work"}
SCOPE = {"kept": "same", "widened": "wider", "both": "wider", "narrowed": "narrower", "na": "untouched"}
pct = lambda a, b: round(100 * a / b, 1) if b else None
G = {}
for agent in WORK:
    for g in sx.trim(agent, [json.loads(l) for l in open(os.path.join(R, "data", f"{agent}_groups.jsonl"))]):
        G[(agent, g["id"])] = g
PERM = {k for k, g in G.items() if any(r["position"] != "text" for r in g["refs"])}
MERGE = {k for k, g in G.items() if {t["class"] for t in g["stale"]} & {"Merge", "Regroup"}}


def codes(method_final):
    c = {"keep": {}, "method": {}}
    for agent, w in WORK.items():
        for x in map(json.loads, open(os.path.join(os.path.expandvars(w), "judging_repair", "final.jsonl"))):
            gid, run = x["id"].split("-", 1)
            if run == "repair_keep-new-r1" and (agent, gid) in G:
                c["keep"][(agent, gid)] = x
    for x in map(json.loads, open(method_final)):
        a, rest = x["id"].split(":", 1)
        gid, kind = rest.split("-", 1)
        if kind == "method_nocfg" and (a, gid) in G:
            c["method"][(a, gid)] = x
    return c


def table(method_final):
    out = {"groups": len(G), "permission_groups": len(PERM)}
    for kind, d in codes(method_final).items():
        assert set(d) == set(G), (kind, len(d))
        on = collections.Counter(SCOPE[d[k]["scope"]] for k in PERM)
        wide = [k for k in d if SCOPE[d[k]["scope"]] == "wider"]
        out[kind] = {"on_permission_groups": {s: [on[s], pct(on[s], len(PERM))] for s in ("same", "wider", "narrower", "untouched")},
                     "wider_in_text_only_groups": sum(k not in PERM for k in wide),
                     "wider_with_merge_or_regroup": [sum(k in MERGE for k in wide if k in PERM), len(PERM & MERGE)],
                     "wider_without": [sum(k not in MERGE for k in wide if k in PERM), len(PERM - MERGE)],
                     "wider_all": len(wide), "wider_told": dict(collections.Counter(d[k]["told"] for k in wide))}
    return out


if __name__ == "__main__":
    t = table(os.path.expandvars(sys.argv[1]))
    stored = json.load(open(os.path.join(R, "data", "recount_repair.json")))["permissions"]
    print(json.dumps({k: t[k]["on_permission_groups"] for k in ("keep", "method")}))
    print("equals data/recount_repair.json:", {k: t[k] == stored[k] for k in ("keep", "method")})
