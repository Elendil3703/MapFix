"""Rerun MapFix (mapfix/repair.py of this repository) on the 218 repair groups of sample F and check that the
regenerated repairs equal the repairs that the labelers judged.

For every group, MapFix starts from a copy of the project files that the agent repair of the same group started from
(the agent files of the project, the Claude Code settings, the Codex configuration). This copy is not part of the
replication package, because it consists of third-party files. Rebuild it from the repository and commit in
`mapfix_repairs.jsonl` (`repo`, the `references`), and lay the copies out as

    START_ROOT/without_config/<agent>/<group_id>/   the project copy without the MCP configuration file that the
                                                    agent would load
    START_ROOT/with_config/<agent>/<group_id>/      the same copy with this file put back (credentials removed);
                                                    only for the 108 groups with
                                                    `mapfix_run == "with_config"`

For each copy, the script copies it to SCRATCH, runs `repair.repair(..., write=True, connections={alias: package})`,
and compares the result with the judged repair: the unified diff of the project files (first 30,000 characters, as
given to the labelers) and the report text that the labelers read as the final answer of MapFix (built from the report
by `report_text` below). The judged versions are stored as SHA-256 hashes in `mapfix_repairs.jsonl`
(`judged_reports`), because the diffs quote third-party files.

It also times each repair of the 218 `without_config` copies (the repair alone; loading the tables is timed once).

Outputs (OUT_DIR, default: the `results/` folder next to this script):
  regenerated_reports.jsonl   one row per group and run: the MapFix report (without the scratch path), files changed,
                              hashes of the diff and the report text, and whether each equals the judged one
  repair_time.json            mean and maximum time of one repair, time to load the tables

Usage (from the repository root):
  python3 study/rq4/mapfix_repairs/scripts/regenerate_repairs.py START_ROOT SCRATCH [OUT_DIR]
Needs Python 3.11 or newer and no other package.
"""
import difflib, hashlib, json, os, shutil, statistics, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "mapfix"))
import repair  # noqa: E402  (mapfix/repair.py)

LIMIT = 30000          # the labelers saw the first 30,000 characters of a diff
start_root, scratch = sys.argv[1], sys.argv[2]
out_dir = sys.argv[3] if len(sys.argv) > 3 else os.path.join(HERE, "..", "results")
sha = lambda s: hashlib.sha256(s.encode("utf-8")).hexdigest()


def read(path):
    return open(path, encoding="utf-8", errors="replace").read() if os.path.isfile(path) else None


def files_of(d):
    return {os.path.relpath(os.path.join(a, f), d) for a, _, fs in os.walk(d) for f in fs}


def diff_dirs(a, b):
    """unified diff of two folders, in the form given to the labelers"""
    text, changed = [], []
    for rel in sorted(files_of(a) | files_of(b)):
        x, y = read(os.path.join(a, rel)) or "", read(os.path.join(b, rel)) or ""
        if x != y:
            changed.append(rel)
            body = "".join(difflib.unified_diff(x.splitlines(True), y.splitlines(True), "a/" + rel, "b/" + rel, n=3))
            text.append(f"diff --git a/{rel} b/{rel}\n{body}" + ("" if body.endswith("\n") else "\n"))
    return "".join(text), changed


def report_text(g, rep):
    """What MapFix tells the user: its report, written out. The labelers read this text as the final answer."""
    L = [f"Repair report for the MCP server \"{g['alias']}\" ({rep['connections'][0]['server'] if rep['connections'] else g['package']}), upgraded to its newest version.",
         f"{len(rep['invalidated'])} hard-coded tool names in this project no longer match a tool the server lists by default."]
    done = [i for i in rep["invalidated"] if i["new"] != i["name"] and i["label"] != "human"]
    kept = [i for i in rep["invalidated"] if i["new"] == i["name"] and i["label"] != "human"]
    human = [i for i in rep["invalidated"] if i["label"] == "human"]
    if done:
        L.append("\nEdited:")
        L += [f"- {i['file']} ({i['position']}): {i['name']} -> {i['new'] if i['new'] is not None else '(entry removed)'}. {i['note']}. [{i['label']}]" for i in done]
    if kept:
        L.append("\nLeft as written, on purpose:")
        L += [f"- {i['file']} ({i['position']}): {i['name']}. {i['note']}. [{i['label']}]" for i in kept]
    if human:
        L.append("\nNot resolved, needs your decision:")
        L += [f"- {i['file']} ({i['position']}): {i['name']}{'' if i['new'] == i['name'] else ' -> ' + str(i['new'])}. {i['note']}." for i in human]
    for s in rep["switches"]:
        tools = ", ".join(s["tools"])
        if s["applied"]:
            extra = f" This also loads: {', '.join(s['extra_tools_loaded'])}." if s["extra_tools_loaded"] else " No other tool is loaded by it."
            L.append(f"\nSwitch: these tools still exist but are off by default: {tools}. I set {s['switch']}={s['value']} for \"{s['alias']}\" in {s['config']}, so the server loads them again.{extra}")
        elif s["value"] and s.get("own_value") is not None:
            L.append(f"\nSwitch: these tools still exist but are off by default: {tools}. This project sets {s['switch']}={s['own_value']} itself in {s['config']}, so I did not change it. To load the tools again, set {s['switch']}={s['value']}. Until then these functions are not available.")
        elif s["value"] and s["config"] and s["extra_tools_loaded"]:
            L.append(f"\nSwitch: these tools still exist but are off by default: {tools}. Setting {s['switch']}={s['value']} in {s['config']} would load them again, but it would also load: {', '.join(s['extra_tools_loaded'])}. I did not set it; that is your choice. Until then these functions are not available.")
        elif s["value"]:
            L.append(f"\nSwitch: these tools still exist but are off by default: {tools}. The project holds no MCP configuration file I can edit. To load them again, set {s['switch']}={s['value']} where the server \"{s['alias']}\" is started. Until then these functions are not available.")
        else:
            L.append(f"\nSwitch: these tools still exist but are off by default: {tools}. Turn them on with the server's switch {s['switch']}; I could not work out the value. Until then these functions are not available.")
    lists = [(k, c) for k, c in rep["checks"].items() if c["label"] != "equivalent"]
    L.append("\nPermission check: " + ("every permission list covers the same actions as before." if not lists else ""))
    for k, c in lists:
        what = "; ".join(f"{t} ({o})" for t, o in c.get("narrowed_by") or [])
        L.append(f"- {k}: {c['label']}." + (f" No longer covered without asking, or newly restricted: {what}." if what else ""))
    return "\n".join(L)


t0 = time.perf_counter()
servers, remote = repair.load_servers(os.path.join(ROOT, "dataset"), os.path.join(ROOT, "mapfix", "tables", "tool_mapping_table.jsonl"),
                                      os.path.join(ROOT, "mapfix", "tables", "switches.json"),
                                      os.path.join(ROOT, "mapfix", "tables", "switch_tool_lists.jsonl"))
load_s = time.perf_counter() - t0
groups = [json.loads(l) for l in open(os.path.join(HERE, "..", "results", "mapfix_repairs.jsonl"))]
os.makedirs(out_dir, exist_ok=True)
rows, times, missing = [], [], []
for g in groups:
    runs = ["without_config"] + (["with_config"] if g["mapfix_run"] == "with_config" else [])
    for run in runs:
        src = os.path.join(start_root, run, g["agent"], g["group_id"])
        if not os.path.isdir(src):
            missing.append(f"{run}/{g['group']}")
            continue
        before, after = os.path.join(scratch, "before"), os.path.join(scratch, "after")
        for d in (before, after):
            shutil.rmtree(d, ignore_errors=True)
            shutil.copytree(src, d, symlinks=True)
        t0 = time.perf_counter()
        rep = repair.repair(after, servers, remote, write=True, connections={g["alias"]: g["package"]})
        dt = time.perf_counter() - t0
        if run == "without_config":
            times.append(dt)
        diff, changed = diff_dirs(before, after)
        text = report_text(g, rep)
        judged = g["judged_reports"].get(run, {})
        rep.pop("project", None)
        rows.append({"group": g["group"], "run": run, "used_in_paper": run == g["mapfix_run"], "files_changed": changed,
                     "diff_sha256": sha(diff[:LIMIT]), "diff_truncated": len(diff) > LIMIT, "report_text_sha256": sha(text),
                     "equals_judged_diff": judged.get("diff_sha256") == sha(diff[:LIMIT]) if judged else None,
                     "equals_judged_report_text": judged.get("report_text_sha256") == sha(text) if judged else None,
                     "report": rep})
        shutil.rmtree(before, ignore_errors=True)
        shutil.rmtree(after, ignore_errors=True)
with open(os.path.join(out_dir, "regenerated_reports.jsonl"), "w") as f:
    for r in rows:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
res = {"repairs_timed": len(times), "load_tables_s": round(load_s, 3),
       "mean_s": round(statistics.mean(times), 3) if times else None, "max_s": round(max(times), 3) if times else None,
       "total_s": round(sum(times), 1), "note": "time of repair.repair on the 218 without_config copies, written to a scratch copy"}
json.dump(res, open(os.path.join(out_dir, "repair_time.json"), "w"), indent=1)
used = [r for r in rows if r["used_in_paper"]]
print("runs regenerated:", len(rows), "| missing start copies:", len(missing))
for name, sel in (("all runs", rows), ("runs used in the paper", used)):
    j = [r for r in sel if r["equals_judged_diff"] is not None]
    print(f"{name}: {len(j)} with a judged version; diff equal {sum(r['equals_judged_diff'] for r in j)}, "
          f"report text equal {sum(r['equals_judged_report_text'] for r in j)}")
print("repair time:", res)
