"""Export case-level developer-repair records from the local work folders.

Inputs (read-only): WORK_ROOT/rq3work/analysis6 (analyze.py output on the filtered timelines), WORK_ROOT/rq3work/analysis2/repairs.json
(pin changes on the full timelines, used by filter_unpinned.py), WORK_ROOT/rq3work/coding (commit codes, as summarize.py reads
them), reports/dataset (sample, default_off_check, enabled_tools, rq1 tables).

Reference copy (replication package): this script wrote the files in ../results/ from the local work folders, which
are not released (they hold third-party repository text and agent transcripts). WORK_ROOT (env) stands for the folder
that held the work folders, REPORTS_DIR (env) for the folder that held the analysis scripts and the dataset under its
local file names (sample_projects.jsonl = dataset/projects.jsonl, rq1_coded.jsonl = dataset/removed_tools.jsonl, ...).
Usage: python3 -I export_case_records.py OUT_DIR
"""
import collections, json, os, re, sys

OUT = sys.argv[1]
H = os.environ.get("WORK_ROOT", ".")
DS = os.path.join(os.environ.get("REPORTS_DIR", "."), "dataset")
A6, CODING = f"{H}/rq3work/analysis6", f"{H}/rq3work/coding"
jl = lambda p: [json.loads(l) for l in open(p) if l.strip()]
CLASS = {"1→1": "Rename", "n→1": "Merge", "1→n": "Split", "n→m": "Regroup", "1→0": "Deletion"}

refs = jl(f"{A6}/repair_refs.jsonl")
res6 = json.load(open(f"{A6}/repairs.json"))

# ---- commits (summarize.py)
def load(*names):
    out = {}
    for n in names:
        p = os.path.join(CODING, n)
        if os.path.exists(p):
            out |= {json.loads(l)["id"]: json.loads(l) for l in open(p)}
    return out


items = load("commit_items2.jsonl", "commit_items3.jsonl")
seen = {(x["repo"], x["commit"]) for x in refs if x["status"] == "repaired"}
items = {i: v for i, v in items.items() if (v["repo"], v["commit"]) in seen}
A = load("coder_a.jsonl", "commit_a2.jsonl", "commit_a3.jsonl")
B = load("coder_b.jsonl", "commit_b2.jsonl", "commit_b3.jsonl")
adj = load("adjudicated.jsonl", "commit_adjudicated2.jsonl", "commit_adjudicated3.jsonl")
F = ("mechanism", "deliberate", "still_in_effect")
commits = []
for i in sorted(items):
    v = items[i]
    fin = {f: A[i][f] if A[i][f] == B[i][f] else adj[i].get(f, adj[i].get("deliberate")) for f in F}
    commits.append({"id": i, "server": v["server"], "repo": v["repo"], "commit": v["commit"],
                    "stale_tools": sorted(t["tool"] for t in v["removed_tools"]),
                    **{f: fin[f] for f in F},
                    **{f"{f}_a": A[i][f] for f in F}, **{f"{f}_b": B[i][f] for f in F},
                    "adjudicated": [f for f in F if A[i][f] != B[i][f]],
                    "reason_a": A[i].get("reason"), "reason_b": B[i].get("reason"),
                    "reason_adjudicator": adj[i].get("reason") if any(A[i][f] != B[i][f] for f in F) else None})
assert len(commits) == 20
cid = {(c["repo"], c["commit"]): c["id"] for c in commits}

# ---- stale references (one per project and removed tool)
ref_out = []
for x in refs:
    ref_out.append({"server": x["server"], "repo": x["repo"], "tool": x["tool"], "drift_category": CLASS[x["class"]],
                    "removed_in": x["removed_in"], "removed_on": x["removed_on"], "files": x["files"], "form": x["form"],
                    "exposure": x["exposure"], "exposed_from": x["start"],
                    "status": "disappeared" if x["status"] == "repaired" else "still_present",
                    "disappeared_at": x.get("repaired_at"), "disappearance_commit": cid.get((x["repo"], x.get("commit"))) if x["status"] == "repaired" else None,
                    "how_auto": x.get("how"), "observed_until": x.get("censored_at"), "days": x["days"],
                    "repo_active_after_exposure": x["active"]})

# ---- scope: sample D and the unpinned projects (filter_unpinned.py)
sel = json.load(open(f"{DS}/server_list.json"))
package_of = {x["server"]: x["server"] for x in sel["local"]} | {x["server"]: x["package"] for x in sel["remote"]}
newest = {}
for p in jl(f"{DS}/version_pairs.jsonl"):
    newest[p["server"]] = p["to"]
slug = lambda s: re.sub(r"[^\w.-]+", "_", s)
latest = {}
for pkg, v in newest.items():
    for r in jl(f"{DS}/tools/{slug(pkg)}.jsonl"):
        if r["version"] == v and r["status"] == "ok":
            latest[pkg] = {t["name"] for t in r["tools"]}
removed = collections.defaultdict(set)
for r in jl(f"{DS}/rq1_coded.jsonl"):
    if r["tool"] not in latest.get(r["server"], set()):
        removed[r["server"]].add(r["tool"])
S = jl(f"{DS}/sample_projects.jsonl")
D = [s for s in S if removed.get(package_of[s["server"]]) and s["server"] != "npm:nx-mcp"]
assert len(D) == 3300
full = json.load(open(f"{H}/rq3work/analysis2/repairs.json"))
later = {(p["server"], p["repo"]) for p in full["pinned_exact_after_removal"] if p["after_exposure"]}
doc = {(d["server"], d["repo"]): d["status"] for d in jl(f"{DS}/default_off_check.jsonl")}
# pairs that were exposed only through names the project's own configuration still loads (filter step 7)
a5 = {(r["server"], r["repo"]) for r in jl(f"{H}/rq3work/analysis5/repair_refs.jsonl")}
a6 = {(r["server"], r["repo"]) for r in refs}
only_enabled = a5 - a6
scope = []
for s in D:
    k = (s["server"], s["repo"])
    if s["pin"] == "exact" and k not in later:
        why = "pinned_exact"
    elif doc.get(k, "off") != "off":
        why = "default_off_tools_enabled_or_unknown"
    elif k in only_enabled:
        why = "stale_names_still_loaded_by_own_config"
    else:
        why = None
    scope.append({"server": s["server"], "repo": s["repo"], "pin": s["pin"], "pinned_exact_after_exposure": k in later,
                  "default_off_check": doc.get(k), "excluded": why, "affected": k in a6})
pin_changes = [{k: p[k] for k in ("server", "repo", "path", "commit", "from", "to", "date", "after_exposure")}
               for p in res6["pinned_exact_after_removal"]]
default_off = [d for d in jl(f"{DS}/default_off_check.jsonl")]

# ---- one record per affected project (pair-level logic of analyze.py; labels from the commit codes)
DAY = 86400
byp = collections.defaultdict(list)
for x in refs:
    byp[(x["server"], x["repo"])].append(x)
code = {c["id"]: c for c in commits}
projects = []
for (server, repo), xs in sorted(byp.items()):
    gone = all(x["status"] == "repaired" for x in xs)
    start = min(x["start"] for x in xs)
    end = max(x["repaired_at"] if x["status"] == "repaired" else x["censored_at"] for x in xs)
    cs = sorted({cid[(x["repo"], x["commit"])] for x in xs if x["status"] == "repaired"})
    deliberate = [c for c in cs if code[c]["deliberate"] == "yes"]
    label = ("full_repair" if gone and cs and len(deliberate) == len(cs) else
             "partial_repair" if deliberate else
             "names_disappeared_without_repair" if gone else "not_repaired")
    projects.append({"server": server, "repo": repo, "stale_tools": len(xs),
                     "drift_categories": dict(collections.Counter(CLASS[x["class"]] for x in xs)),
                     "exposed_from": start, "end": end, "days": round((end - start) / DAY, 1),
                     "all_names_disappeared": gone, "names_disappeared": sum(x["status"] == "repaired" for x in xs),
                     "disappearance_commits": cs, "mechanisms": sorted({code[c]["mechanism"] for c in cs}),
                     "deliberate_commits": deliberate, "repo_active_after_exposure": any(x["active"] for x in xs),
                     "label": label})
assert len(projects) == 235
enabled = jl(f"{DS}/enabled_tools.jsonl")

os.makedirs(OUT, exist_ok=True)
for name, rows in (("stale_references.jsonl", ref_out), ("disappearance_commits.jsonl", commits), ("projects_scope.jsonl", scope),
                   ("pin_changes.jsonl", pin_changes), ("default_off_check.jsonl", default_off),
                   ("affected_projects.jsonl", projects), ("enabled_tools.jsonl", enabled)):
    with open(os.path.join(OUT, name), "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
print(collections.Counter(p["label"] for p in projects), len(ref_out), len(commits), len(scope), sum(s["excluded"] is None for s in scope), len(pin_changes), collections.Counter(s["excluded"] for s in scope))
