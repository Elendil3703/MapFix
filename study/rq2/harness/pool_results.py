"""Add up the per-agent results (data/results_<agent>.json, repair_results_<agent>.json) for
the HTML tables, where agents are not reported apart. Writes data/results_pooled.json.
Usage: python3 pool_results.py AGENT [AGENT ...]
"""
import collections, json, os, sys

here = os.path.dirname(os.path.abspath(__file__))
agents = sys.argv[1:]


def add(a, b):
    for k, v in b.items():
        if isinstance(v, dict):
            add(a.setdefault(k, {}), v)
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            a[k] = a.get(k, 0) + v
    return a


def load(prefix, agent):
    p = os.path.join(here, "data", f"{prefix}_{agent}.json")
    return json.load(open(p)) if os.path.exists(p) else None


task, repair = {}, {}
for a in agents:
    t = load("results", a)
    if t:
        add(task, {k: t[k] for k in ("all", "by_class", "by_position", "by_position_class", "removal_by_fate", "units")})
    r = load("repair_results", a)
    if r:
        add(repair, {k: r[k] for k in ("groups", "stale_refs", "plain", "keep")})
json.dump({"agents": agents, "task": task, "repair": repair}, open(os.path.join(here, "data", "results_pooled.json"), "w"), indent=1, ensure_ascii=False)
print(json.dumps(task, ensure_ascii=False, indent=0)[:0])
