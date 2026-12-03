"""RQ3.2 / RQ3.3 numbers for the HTML: analyze.py's output plus the final codes
of the commits at which a stale reference disappeared (repair_commit_codebook.md)
and of the bare-name items (bare_codebook.md, via bare_merge.py).

Final code = the two coders' code where they agree, else the adjudicator's.
Commit items: commit_items2.jsonl (make_commit_items.py); codes of the first
round (coder_a/coder_b/adjudicated.jsonl) and of the new commits
(commit_a2/commit_b2/commit_adjudicated2.jsonl).
Writes data/results.json, or OUT_NAME in data/ (counts only, no third-party text).
Only commits that still appear in ANALYSIS_DIR's references are counted, so a
filtered analysis (filter_unpinned.py) drops the commits of removed pairs.
Usage: python3 summarize.py ANALYSIS_DIR CODING_DIR [OUT_NAME]

Reference copy (replication package). It reads the dataset under its local file names: sample_projects.jsonl =
dataset/projects.jsonl, rq1_coded.jsonl = dataset/removed_tools.jsonl, server_list.json = dataset/servers.json,
version_pairs.jsonl = dataset/updates.jsonl, tools/<package>.jsonl = dataset/tool_lists/<package>.jsonl.gz. The
history scan clones public repositories; its intermediate outputs (timelines, snippets, coding items) hold repository
text and are not released. The case-level results are in ../results/ and are read by ../../reproduce_tables.py.
"""
import collections, json, os, re, sys

analysis, coding = sys.argv[1:3]
out_name = sys.argv[3] if len(sys.argv) > 3 else "results.json"
here = os.path.dirname(os.path.abspath(__file__))
res = json.load(open(os.path.join(analysis, "repairs.json")))
refs = [json.loads(l) for l in open(os.path.join(analysis, "repair_refs.jsonl"))]


def load(*names):
    out = {}
    for n in names:
        p = os.path.join(coding, n)
        if os.path.exists(p):
            out |= {json.loads(l)["id"]: json.loads(l) for l in open(p)}
    return out


items = load("commit_items2.jsonl", "commit_items3.jsonl")
seen = {(x["repo"], x["commit"]) for x in refs if x["status"] == "repaired"}
items = {i: v for i, v in items.items() if (v["repo"], v["commit"]) in seen}
A, B = load("coder_a.jsonl", "commit_a2.jsonl", "commit_a3.jsonl"), load("coder_b.jsonl", "commit_b2.jsonl", "commit_b3.jsonl")
adj = load("adjudicated.jsonl", "commit_adjudicated2.jsonl", "commit_adjudicated3.jsonl")
FIELDS = ("mechanism", "deliberate", "still_in_effect")
final, agree = {}, collections.Counter()
for i in items:
    final[i] = {f: A[i][f] if A[i][f] == B[i][f] else adj[i].get(f, adj[i].get("deliberate")) for f in FIELDS}
    for f in FIELDS:
        agree[f] += A[i][f] == B[i][f]
commit_of = {(items[i]["repo"], items[i]["commit"]): i for i in items}
gone_pairs = collections.defaultdict(set)
for x in refs:
    if x["status"] == "repaired":
        gone_pairs[(x["server"], x["repo"])].add(commit_of[(x["repo"], x["commit"])])


def agent(p):
    if re.search(r"(^|/)\.claude/|CLAUDE(\.local)?\.md$|(^|/)\.mcp\.json$", p): return "claude"
    if re.search(r"(^|/)\.cursor", p): return "cursor"
    if re.search(r"(^|/)\.(github|vscode)/", p): return "vscode"
    if re.search(r"(^|/)\.codex/", p): return "codex"
    if re.search(r"(^|/)\.opencode/|opencode\.jsonc?$", p): return "opencode"
    return "shared"


by_agent = collections.defaultdict(set)
for x in refs:
    for p in x["files"]:
        by_agent[agent(p)].add((x["server"], x["repo"]))
agents = {a: len(v) for a, v in sorted(by_agent.items())}
bare_log = os.path.join(coding, "bare_merge.json")
pairs_gone = [k for k, v in gone_pairs.items() if all(y["status"] == "repaired" for y in refs if (y["server"], y["repo"]) == k)]
out = {
    "scan": {"repos_ok": None, "pairs_exposed": res["pairs"]["exposed"], "servers": res["pairs"]["servers"],
             "refs_exposed": res["references"]["exposed"], "repos_exposed": len({x["repo"] for x in refs}),
             "pairs_with_structured": res["pairs"]["structured"], "refs_bare_only": res["references"]["bare_only"],
             "pairs_by_agent": agents},
    "exposure": {"pairs_any_written_after_removal": len({(x["server"], x["repo"]) for x in refs if x["exposure"] == "written_after_removal"}),
                 "pairs_only_written_after_removal": res["pairs"]["all_written_after_removal"],
                 "refs_written_after_removal": res["references"]["written_after_removal"],
                 "refs_dropped_before_removal": res["references"]["dropped_early"]},
    "disappeared": {"refs": res["references"]["repaired"], "pairs_all_refs_gone": res["pairs"]["repaired"],
                    "commits": len(items), "how_auto": res["references"]["how"],
                    "commit_codes": {f: dict(collections.Counter(c[f] for c in final.values())) for f in FIELDS},
                    "pairs_all_gone_by_mechanism": dict(collections.Counter(
                        "+".join(sorted({final[c]["mechanism"] for c in gone_pairs[k]})) for k in pairs_gone)),
                    "agreement": {f: f"{agree[f]}/{len(items)}" for f in FIELDS}},
    "open": {"pairs": res["pairs"]["exposed"] - res["pairs"]["repaired"], "active_pairs": res["pairs"]["active"],
             "open_active_pairs": res["pairs"]["open_active"]},
    "km_pairs": res["km_pairs"], "km_pairs_active": res["km_pairs_active"], "at_risk_pairs": res["at_risk_pairs"],
    "open_days_quartiles": None,
    "bare_coding": json.load(open(bare_log)) if os.path.exists(bare_log) else None,
    "rq3_3": {"floating_to_exact": len(res["pinned_exact_after_removal"]),
              "after_exposure": sum(p["after_exposure"] for p in res["pinned_exact_after_removal"]),
              "after_exposure_cases": [{k: p[k] for k in ("server", "repo", "from", "to", "date")}
                                       for p in res["pinned_exact_after_removal"] if p["after_exposure"]]},
}
o = sorted(res["open_days"])
q = lambda p: o[min(len(o) - 1, int(p * len(o)))]
out["open_days_quartiles"] = [q(.25), q(.5), q(.75), o[-1]]
log = os.path.join(os.path.dirname(analysis), "full2", "scan_log.jsonl")
if os.path.exists(log):
    L = [json.loads(l) for l in open(log)]
    out["scan"]["repos_ok"], out["scan"]["repos_failed"] = sum(x["ok"] for x in L), sum(not x["ok"] for x in L)
os.makedirs(os.path.join(here, "data"), exist_ok=True)
json.dump(out, open(os.path.join(here, "data", out_name), "w"), indent=1, ensure_ascii=False)
print(json.dumps(out, indent=1, ensure_ascii=False))
