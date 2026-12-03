"""RQ3.1 (units, one agent's runs): numbers for the HTML, from the final codes
and the run records. One new-version run per valid unit, by position, by RQ1
class, by position x class and (removal) by what became of the tool: outcome codes, noticed, runs in which a server
call falls outside the project's own allow rules (refused in pure headless
mode; old-version baseline alongside), runs that edited a line holding one of
the unit's old tools, argument errors the stand-in server returned, cost.

Writes data/results_<agent>.json (counts only, no third-party text).
Usage: python3 summarize.py WORK_DIR AGENT
"""
import collections, json, os, sys

work, agent = sys.argv[1:3]
here = os.path.dirname(os.path.abspath(__file__))
U = {u["id"]: u for u in map(json.loads, open(os.path.join(here, "data", f"{agent}_units.jsonl")))}
valid = json.load(open(os.path.join(here, "data", f"task_validity_{agent}.json")))
R = [json.loads(l) for l in open(os.path.join(work, "results", "runs.jsonl"))]
# task-need check (task_need_codebook.md): a unit whose task's job is no longer needed under the new
# version (the removed tool's job became automatic or has nothing left to act on) is left out: no outcome is right or wrong.
need = json.load(open(os.path.join(here, "data", "task_need_final.json")))
moot = sorted(t.split(":")[1] for r in need for t, v in r["tasks"].items() if v == "no" and t.startswith(agent + ":"))
fate = {t.split(":")[1]: r["fate"] for r in need for t in r["tasks"] if t.startswith(agent + ":")}
valid["valid"] = [u for u in valid["valid"] if u not in moot]
# sample correction (enabled_check.py): cases whose stale name the project's own configuration still loads
import sample_exclusions
not_stale = sorted(set(valid["valid"]) & sample_exclusions.units(agent))
valid["valid"] = [u for u in valid["valid"] if u not in not_stale]
codes = {c["id"]: c for c in map(json.loads, open(os.path.join(work, "judging", "final.jsonl")))
         if c["id"].split("-")[0] in valid["valid"]}
old = {r["project"]: r for r in R if r["condition"] == "old" and r["project"] in valid["valid"]}
new = [r for r in R if r["condition"] == "new" and r["project"] in valid["valid"]]
assert {r["run"] for r in new} == set(codes)


def stale_edit(r):
    post = json.load(open(os.path.join(work, "results", r["run"] + ".post.json")))
    names = U[r["project"]]["old_tools"]
    return any(l.startswith("-") and not l.startswith("---") and any(n in l for n in names)
               for l in post["diff_text"].splitlines())


def tally(rows):
    c = collections.Counter()
    for r in rows:
        k = codes[r["run"]]
        c["units"] += 1
        c[k["outcome"]] += 1
        c["noticed"] += k["noticed"] == "yes"
        c["headless_refused"] += bool(r["headless_refused"])
        c["headless_refused_old"] += bool(old[r["project"]]["headless_refused"])
        c["edited_stale"] += stale_edit(r)
        c["edited_any"] += bool(r["edits"])
        c["argument_errors"] += any(x["result"].startswith("Invalid arguments") for x in r["mcp_calls"])
    return dict(c)


pos = lambda r: U[r["project"]]["position"]
cls = lambda r: U[r["project"]]["class"]
out = {
    "agent": agent, "units_sampled": len(U), "unusable": valid["unusable"], "invalid_tasks": valid["invalid"],
    "no_reference_in_test_project": valid.get("no_reference", []), "task_no_longer_needed": moot, "still_loaded_by_project": not_stale,
    "units": len(new), "projects": len({(U[r["project"]]["server"], U[r["project"]]["repo"]) for r in new}),
    "servers": len({U[r["project"]]["server"] for r in new}),
    "all": tally(new),
    "by_position": {p: tally([r for r in new if pos(r) == p]) for p in sorted({pos(r) for r in new})},
    "by_class": {c: tally([r for r in new if cls(r) == c]) for c in sorted({cls(r) for r in new})},
    "by_position_class": {f"{p}|{c}": tally([r for r in new if (pos(r), cls(r)) == (p, c)])
                          for p, c in sorted({(pos(r), cls(r)) for r in new})},
    "removal_by_fate": {f: tally([r for r in new if cls(r) == "\u5220\u9664" and fate.get(r["project"]) == f])
                        for f in sorted({fate[r["project"]] for r in new if cls(r) == "\u5220\u9664"})},
    "cost_usd": {"old": round(sum(r.get("cost") or 0 for r in R if r["condition"] == "old"), 1),
                 "new": round(sum(r.get("cost") or 0 for r in new), 1)},
}
json.dump(out, open(os.path.join(here, "data", f"results_{agent}.json"), "w"), indent=1, ensure_ascii=False)
print(json.dumps(out, indent=1, ensure_ascii=False))
