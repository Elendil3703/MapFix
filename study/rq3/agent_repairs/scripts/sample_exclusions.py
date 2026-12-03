"""Stale names, repair groups and task cases left out of the samples.

enabled_check.py found stale names that the project's own configuration still loads on the newest version,
and one project whose config switches the server off for the agent. By RQ2.1's rule these are not
invalidated. The run records, judging files and the unit and group files keep everything that was run; the
summary scripts call this module so that their counts follow the corrected sample.

  tools(agent)        {group id: names no longer counted in that group}
  groups(agent)       group ids with no invalidated name left (or with the server switched off)
  units(agent)        unit ids (task cases) with no invalidated name left at their position and class
  trim(agent, G)      the group records without those groups and names (`stale` and `refs` filtered)
`agent` is the name used in this folder (claude, codex, cursor, copilot, opencode).

Reference copy (replication package). WORK_ROOT stands for the folder that held the local work folders (agent run
records, coding batches); REPORTS_DIR for the folder that held the analysis scripts and their data. Neither is
released: the run records contain third-party repository files. The case-level results are in ../results/ and are
read by ../../reproduce_tables.py.
"""
import json, os

_here = os.path.dirname(os.path.abspath(__file__))
_rows = json.load(open(os.path.join(_here, "data", "enabled_by_project.json")))


def _group_rows(agent):
    return {g["id"]: g for g in map(json.loads, open(os.path.join(_here, "data", f"{agent}_groups.jsonl")))}


def tools(agent):
    return {r["group"]: set(r["stale_loaded"]) for r in _rows if r["agent"] == agent and r["stale_loaded"]}


def groups(agent):
    return {r["group"] for r in _rows if r["agent"] == agent and (r["server_switched_off"] or set(r["stale_loaded"]) == set(r["stale"]))}


def trim(agent, G):
    gone, names = groups(agent), tools(agent)
    out = []
    for g in G:
        if g["id"] in gone:
            continue
        drop = names.get(g["id"], set())
        if drop:
            g = dict(g, stale=[s for s in g["stale"] if s["tool"] not in drop], refs=[r for r in g["refs"] if r["tool"] not in drop])
        out.append(g)
    return out


def units(agent):
    G, gone, names = _group_rows(agent), groups(agent), tools(agent)
    U = {u["id"]: u for u in map(json.loads, open(os.path.join(_here, "data", f"{agent}_units.jsonl")))}
    res = set()
    for gid, g in G.items():
        drop = names.get(gid, set())
        for uid in g["units"]:
            u = U[uid]
            # every stale name the unit could have drawn: the group's names at its position and class, and its own
            cand = {r["tool"] for r in g["refs"] if r["position"] == u["position"] and r["class"] == u["class"]} | set(u["old_tools"])
            if gid in gone or (drop and cand <= drop):
                res.add(uid)
    return res


if __name__ == "__main__":
    for a in ("claude", "codex", "cursor", "copilot", "opencode"):
        print(a, "groups", sorted(groups(a)), "units", sorted(units(a)), "names", {k: sorted(v) for k, v in tools(a).items()})
