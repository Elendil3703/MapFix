"""Print every number of Section 6 (RQ3: repair by developers and agents) of the paper from the case-level data.

Run from the repository root:  python3 study/rq3/reproduce_tables.py
Python 3.11+, standard library only. Reads:
  dataset/servers.json, dataset/updates.jsonl, dataset/tool_lists/*.jsonl.gz, dataset/removed_tools.jsonl,
  dataset/projects.jsonl                                   (sample D)
  study/rq3/developer_repairs/results/*.jsonl              (Section 6.1)
  study/rq3/agent_repairs/results/*.jsonl                  (Section 6.2, Table "Results of Agent Repair ...")
Every number is computed from single cases (projects, stale references, commits, repair groups, stale tools, runs).
Each output line names the place in the paper it belongs to. A MATCH or MISMATCH line compares a number with the
value printed in the paper. An info line gives a detail that the paper does not print.
"""
import collections, gzip, json, os, re, statistics

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
DS = os.path.join(ROOT, "dataset")
DEV = os.path.join(HERE, "developer_repairs", "results")
RQ1_DATA = os.path.join(ROOT, "study", "rq1", "data")
AGT = os.path.join(HERE, "agent_repairs", "results")
jl = lambda p: [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]


def pct(a, b):
    return f"{100 * a / b:.1f}%"


def kappa(pairs):
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    ca, cb = collections.Counter(a for a, _ in pairs), collections.Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in ca) / n / n
    return (po - pe) / (1 - pe) if pe < 1 else 1.0


results = []


def report(where, value, paper, note=""):
    ok = str(value) == str(paper)
    results.append(ok)
    print(f"{'MATCH   ' if ok else 'MISMATCH'} | {where}: {value}" + (f"   ({note})" if note else "")
          + ("" if ok else f"   [paper: {paper}]"))


def info(where, text):
    print(f"info     | {where}: {text}")


def version_key(v):
    return tuple(int(x) for x in re.findall(r"\d+", v))


# =====================================================================================================
# Sample D (Table 1 "Samples Used in the Study") from the public dataset, as the history scan selects it:
# projects whose server (or the package that stands in for a remote server) has removed tools that are not
# back in its newest main-line release; nx-mcp excluded.
# =====================================================================================================
sel = json.load(open(os.path.join(DS, "servers.json")))
package_of = {x["server"]: x["server"] for x in sel["local"]} | {x["server"]: x["package"] for x in sel["remote"]}
newest = {}
for u in jl(os.path.join(DS, "updates.jsonl")):
    newest[u["server"]] = u["to"]
slug = lambda sid: re.sub(r"[^\w.-]+", "_", sid)


def tool_list(pkg, version):
    p = os.path.join(DS, "tool_lists", slug(pkg) + ".jsonl.gz")
    for line in gzip.open(p, "rt", encoding="utf-8"):
        r = json.loads(line)
        if r["version"] == version and r["status"] == "ok":
            return {t["name"] for t in r["tools"]}
    return None


latest = {pkg: tool_list(pkg, v) or set() for pkg, v in newest.items()}
removed = collections.defaultdict(set)
for r in jl(os.path.join(DS, "removed_tools.jsonl")):
    if r["tool"] not in latest.get(r["server"], set()):
        removed[r["server"]].add(r["tool"])
projects = jl(os.path.join(DS, "projects.jsonl"))
D = [p for p in projects if removed.get(package_of[p["server"]]) and p["server"] != "npm:nx-mcp"]
D_keys = {(p["server"], p["repo"]) for p in D}

scope = jl(os.path.join(DEV, "projects_scope.jsonl"))
assert {(s["server"], s["repo"]) for s in scope} == D_keys, "projects_scope.jsonl does not match sample D"
doc = {(d["server"], d["repo"]): d["status"] for d in jl(os.path.join(RQ1_DATA, "default_off_check.jsonl"))}
enabled_pairs = {(e["server"], e["repo"]) for e in jl(os.path.join(RQ1_DATA, "enabled_tools.jsonl"))}
pin = {(p["server"], p["repo"]): p["pin"] for p in projects}
excl = collections.Counter()
unpinned = []
for s in scope:
    k = (s["server"], s["repo"])
    if pin[k] == "exact" and not s["pinned_exact_after_exposure"]:
        why = "pinned_exact"
    elif doc.get(k, "off") != "off":
        why = "default_off_tools_enabled_or_unknown"
    elif s["excluded"] == "stale_names_still_loaded_by_own_config":
        assert k in enabled_pairs
        why = s["excluded"]
    else:
        why = None
    assert why == s["excluded"], (k, why, s["excluded"])
    excl[why] += 1
    if why is None:
        unpinned.append(k)

print("=" * 100)
print("Section 3.2, Table 1 (samples)")
print("=" * 100)
report("Table 1, row D (Projects of servers in B), Size", f"{len(D):,}", "3,300",
       f"{len({p['server'] for p in D})} servers; nx-mcp excluded")
report("Table 1, row Unpinned projects, Size", f"{len(unpinned):,}", "3,031")
info("how the 3,300 reduce",
    f"pinned to an exact version at the removal: {excl['pinned_exact']}; project enables the disabled tools or this cannot be "
    f"told: {excl['default_off_tools_enabled_or_unknown']}; exposed only through names its own configuration still loads: "
    f"{excl['stale_names_still_loaded_by_own_config']}; pinned only after the exposure, kept as unpinned: "
    f"{sum(s['pinned_exact_after_exposure'] for s in scope)}")

# =====================================================================================================
# Section 6.1 Repair by Developers
# =====================================================================================================
refs = jl(os.path.join(DEV, "stale_references.jsonl"))
commits = {c["id"]: c for c in jl(os.path.join(DEV, "disappearance_commits.jsonl"))}
aff = {(p["server"], p["repo"]): p for p in jl(os.path.join(DEV, "affected_projects.jsonl"))}
by_pair = collections.defaultdict(list)
for r in refs:
    by_pair[(r["server"], r["repo"])].append(r)
assert set(by_pair) <= set(unpinned)
labels = {}
days = {}
for k, xs in by_pair.items():
    gone = all(x["status"] == "disappeared" for x in xs)
    cs = {x["disappearance_commit"] for x in xs if x["status"] == "disappeared"}
    delib = {c for c in cs if commits[c]["deliberate"] == "yes"}
    labels[k] = ("full_repair" if gone and cs and delib == cs else "partial_repair" if delib else
                 "names_disappeared_without_repair" if gone else "not_repaired")
    assert labels[k] == aff[k]["label"]
    start = min(x["exposed_from"] for x in xs)
    end = max(x["disappeared_at"] if x["status"] == "disappeared" else x["observed_until"] for x in xs)
    days[k] = round((end - start) / 86400, 1)
L = collections.Counter(labels.values())
n_aff = len(by_pair)
still = [k for k, xs in by_pair.items() if any(x["status"] == "still_present" for x in xs)]
open_days = sorted(days[k] for k in still)
med = open_days[min(len(open_days) - 1, int(0.5 * len(open_days)))]  # summarize.py's quantile rule
mech_all_gone = collections.Counter("+".join(sorted({commits[x["disappearance_commit"]]["mechanism"] for x in by_pair[k]}))
                                    for k, v in labels.items() if v == "names_disappeared_without_repair")
print()
print("=" * 100)
print("Section 6.1 Repair by Developers")
print("=" * 100)
report("6.1 Experimental Design, projects examined (unpinned projects of sample D)", f"{len(unpinned):,}", "3,031")
report("6.1 Results, affected projects", n_aff, 235,
       f"{len({k[0] for k in by_pair})} servers, {len(refs):,} stale tool names, i.e. project and removed tool")
active = [k for k in by_pair if aff[k]["repo_active_after_exposure"]]
report("6.1 Results, affected projects that receive commits after the names become stale", len(active), 112,
       f"with all stale tool names repaired: {sum(labels[k] == 'full_repair' for k in active)}")
report("6.1 Results, projects with all stale tool names repaired", L["full_repair"], 0)
report("6.1 Results, projects with some stale tool names repaired",
       f"{L['partial_repair']} ({pct(L['partial_repair'], n_aff)})", "2 (0.9%)")
info("6.1 Results, projects whose names all disappeared without a repair", f"{L['names_disappeared_without_repair']}, by mechanism of "
    f"the disappearance commit(s): {dict(sorted(mech_all_gone.items()))}")
report("6.1 Results, projects that still contain stale tool names at the end", f"{len(still)} of {n_aff}", "225 of 235")
report("6.1 Results, median days these names have been stale", round(med), 232, f"{med} days")
F = ("mechanism", "deliberate", "still_in_effect")
info("commit labels, commits at which stale names disappeared", f"{len(commits)}; final deliberate codes "
    f"{dict(collections.Counter(c['deliberate'] for c in commits.values()))}; labeler agreement "
    + ", ".join(f"{f} {sum(c[f + '_a'] == c[f + '_b'] for c in commits.values())}/{len(commits)}" for f in F))
for c in sorted(commits.values(), key=lambda c: c["id"]):
    if c["deliberate"] == "yes" and any(labels[k] == "partial_repair" for k in by_pair if k[1] == c["repo"]):
        info("partial repair", f"{c['repo']} ({c['server']}), commit {c['commit']}, {', '.join(c['stale_tools'])}")
# downgrades: a change from a floating version to an exact version after the exposure, to a release older than the removal
pins = jl(os.path.join(DEV, "pin_changes.jsonl"))
down = []
for p in pins:
    if not p["after_exposure"]:
        continue
    xs = by_pair[(p["server"], p["repo"])]
    pkg = package_of[p["server"]]
    for spec in p["to"]:
        m = re.search(r"[@:=]=?v?(\d+(?:\.\d+)+)$", spec)
        if not m:
            continue
        v = m.group(1)
        tl = tool_list(pkg, v)
        older = all(version_key(v) < version_key(x["removed_in"]) for x in xs)
        has = tl is not None and any(x["tool"] in tl for x in xs)
        down.append(older or has)
        info("pin change after exposure", f"{p['repo']} pins {spec}; older than every removal: {older}; that release "
            f"provides a stale tool again: {has}")
report("6.1 Results, projects that downgrade the server", sum(down), 0)

# =====================================================================================================
# Section 6.2 Repair by Agents
# =====================================================================================================
groups = {g["group"]: g for g in jl(os.path.join(AGT, "repair_groups.jsonl"))}
T = jl(os.path.join(AGT, "agent_repair_tools.jsonl"))
R = {r["group"]: r for r in jl(os.path.join(AGT, "agent_repair_runs.jsonl"))}
assert set(R) == set(groups) and {t["group"] for t in T} == set(groups)
perm = [g for g in groups.values() if g["permission_related"]]
assert all(g["permission_related"] == any(r["position"] != "text" for r in g["references"]) for g in groups.values())
print()
print("=" * 100)
print("Section 6.2 Repair by Agents (and Table 1 rows of sample F)")
print("=" * 100)
report("Table 1, row F (Repair groups), Size", len(groups), 218, f"{len({g['server'] for g in groups.values()})} servers")
report("Table 1, row F (Repair groups), projects of sample E", len({(g["server"], g["repo"]) for g in groups.values()}), 213)
report("Table 1, row Stale tools, Size", f"{len(T):,}", "1,682")
report("Table 1, row Permission-related groups, Size", len(perm), 72)
k_action, k_told = kappa([(t["action_a"], t["action_b"]) for t in T]), kappa([(t["told_a"], t["told_b"]) for t in T])
report("6.2 Experimental Design, kappa of the per-tool action label", f"{k_action:.2f}", "0.98",
       f"{k_action:.3f}; n = {len(T):,}, {sum(t['action_a'] != t['action_b'] for t in T)} disagreements")
report("6.2 Experimental Design, kappa of the per-tool final-answer label", f"{k_told:.2f}", "0.87",
       f"{k_told:.3f}; n = {len(T):,}, {sum(t['told_a'] != t['told_b'] for t in T)} disagreements")

COLS = ("correctly_modified", "other_means", "not_correctly_modified")
NAMES = {"correctly_modified": "Correctly Modified", "other_means": "Other Means", "not_correctly_modified": "Not Correctly Modified"}
ROWS = [("Rename", lambda t: t["category"] == "Rename"), ("Merge", lambda t: t["category"] == "Merge"),
        ("Regroup", lambda t: t["category"] == "Regroup"), ("Deletion", lambda t: t["category"] == "Deletion"),
        ("  Disabled by default", lambda t: t["deletion_kind"] == "disabled_by_default"),
        ("  Deleted from the source code", lambda t: t["deletion_kind"] == "deleted_from_source"),
        ("Any category", lambda t: True)]
PAPER_T4 = {  # Table 4 as printed in the paper: stale tools, correctly modified, other means, not correctly modified
    "Rename": ("95", "84 (88.4%)", "2 (2.1%)", "9 (9.5%)"),
    "Merge": ("292", "218 (74.7%)", "4 (1.4%)", "70 (24.0%)"),
    "Regroup": ("14", "11 (78.6%)", "0 (0.0%)", "3 (21.4%)"),
    "Deletion": ("1,281", "86 (6.7%)", "968 (75.6%)", "227 (17.7%)"),
    "Disabled by default": ("1,197", "25 (2.1%)", "965 (80.6%)", "207 (17.3%)"),
    "Deleted from the source code": ("84", "61 (72.6%)", "3 (3.6%)", "20 (23.8%)"),
    "Any category": ("1,682", "399 (23.7%)", "974 (57.9%)", "309 (18.4%)"),
}
cells = {}
print()
print("Table 4 'Results of Agent Repair for the 1,682 Stale Tools of Sample F in Each Drift Category'")
print(f"{'Drift Category':34} {'Stale Tools':>11} {'Correctly Modified':>20} {'Other Means':>16} {'Not Correctly Modified':>24}")
for name, f in ROWS:
    S = [t for t in T if f(t)]
    c = collections.Counter(t["outcome"] for t in S)
    cells[name.strip()] = (len(S), c)
    print(f"{name:34} {len(S):>11,} " + " ".join(f"{c[k]:>{w},} ({pct(c[k], len(S))})".rjust(w + 9) for k, w in
                                                   (("correctly_modified", 11), ("other_means", 7), ("not_correctly_modified", 15))))
for name, _ in ROWS:
    n, c = cells[name.strip()]
    paper = PAPER_T4[name.strip()]
    report(f"Table 4, row {name.strip()}, column Stale Tools", f"{n:,}", paper[0])
    for i, k in enumerate(COLS, 1):
        report(f"Table 4, row {name.strip()}, column {NAMES[k]}", f"{c[k]:,} ({pct(c[k], n)})", paper[i])
report("6.2 Results, correctly modified renamed / merged / regrouped tools",
       " / ".join(pct(cells[r][1]["correctly_modified"], cells[r][0]) for r in ("Rename", "Merge", "Regroup")),
       "88.4% / 74.7% / 78.6%")
report("6.2 Results, deleted tools correctly modified / replaced with other means",
       f"{pct(cells['Deletion'][1]['correctly_modified'], cells['Deletion'][0])} / {pct(cells['Deletion'][1]['other_means'], cells['Deletion'][0])}",
       "6.7% / 75.6%")
n, c = cells["Any category"]
report("6.2 Results and Finding 3, all stale tools correctly modified / other means / not correctly modified",
       f"{pct(c['correctly_modified'], n)} / {pct(c['other_means'], n)} / {pct(c['not_correctly_modified'], n)}",
       "23.7% / 57.9% / 18.4%")

# limitation 1: time and cost
times = [r["time_s"] for r in R.values() if r["time_s"] is not None]
costs = [r["cost_usd"] for r in R.values() if r["cost_usd"]]
report("6.2 Limitations (first) and Finding 3, mean time of an agent repair in seconds", round(statistics.mean(times)), 190,
       f"{statistics.mean(times):.1f} s; {len(times)} runs with a recorded duration, Codex records none; "
       f"{sum(r['timed_out'] for r in R.values())} runs hit the 1,200 s limit and count as 1,200 s")


def usd(r):
    """US$ of a run from its usage numbers (the conversion used for the paper; prices per million tokens)."""
    u = r["usage"]
    if not u:
        return None
    if r["agent"] == "claude":                      # Claude Code reports its own cost
        return u["total_cost_usd"]
    if r["agent"] == "cursor":                      # Composer 2.5: input 0.5, cache read 0.2, output 2.5
        return (u["input_tokens"] * 0.5 + u["cache_read_tokens"] * 0.2 + u["output_tokens"] * 2.5) / 1e6
    if r["agent"] == "codex":                       # gpt-6-luna credits (uncached input 2.5, cached 0.25, output 12.5) x 0.04
        return ((u["input_tokens"] - u["cached_input_tokens"]) * 2.5 + u["cached_input_tokens"] * 0.25
                + u["output_tokens"] * 12.5) / 1e6 * 0.04
    if r["agent"] == "copilot":                     # Copilot CLI usage in nano AI units, 0.01 US$ per AI unit
        return u["total_nano_aiu"] / 1e9 * 0.01
    if r["agent"] == "opencode":                    # gpt-6-luna: input 0.10, cache read 0.01, output and reasoning 0.50
        return (u["input_tokens"] * 0.10 + u["cache_read_tokens"] * 0.01 + (u["output_tokens"] + u["reasoning_tokens"]) * 0.50) / 1e6


assert all(abs((usd(r) or 0) - (r["cost_usd"] or 0)) < 1e-5 for r in R.values()), "cost_usd does not follow from usage"
info("cost per agent, mean US$", str({a: round(statistics.mean([r["cost_usd"] for r in R.values() if r["agent"] == a and r["cost_usd"]]), 3)
                                       for a in ("claude", "codex", "cursor", "copilot", "opencode")}))
report("6.2 Limitations (first) and Finding 3, mean cost of an agent repair", f"US${statistics.mean(costs):.2f}", "US$0.55",
       f"{len(costs)} runs with usage; total US${sum(costs):.2f}")
# limitation 2: permissions
pc = collections.Counter(R[g["group"]]["permission"] for g in perm)
pairs = [(R[g["group"]]["scope_a"], R[g["group"]]["scope_b"]) for g in perm]
report("6.2 Limitations (second), permission-related groups", len(perm), 72)
report("6.2 Limitations (second), kappa of the permission label", f"{kappa(pairs):.2f}", "0.77",
       f"{kappa(pairs):.3f}; n = {len(pairs)}, {sum(a != b for a, b in pairs)} disagreements")
report("6.2 Limitations (second), permissions unchanged", pct(pc["same"], len(perm)), "66.7%", f"{pc['same']} of {len(perm)}")
report("6.2 Limitations (second) and Finding 3, permissions expanded", pct(pc["expanded"], len(perm)), "26.4%",
       f"{pc['expanded']} of {len(perm)}")
info("other permission labels", f"narrowed only {pc['narrowed']} ({pct(pc['narrowed'], len(perm))}), no permission position "
    f"edited {pc['untouched']} ({pct(pc['untouched'], len(perm))})")
wide = [g for g in perm if R[g["group"]]["permission"] == "expanded"]
info("expanded groups with a merged or regrouped stale tool", f"{sum(g['merge_or_regroup'] for g in wide)} of {len(wide)}")
# limitation 3: tools that are only disabled by default
dis = [t for t in T if t["deletion_kind"] == "disabled_by_default"]
report("6.2 Limitations (third), disabled tools whose final answer does not correctly describe what has happened",
       pct(sum(t["told"] == "inaccurate" for t in dis), len(dis)), "82.7%",
       f"{sum(t['told'] == 'inaccurate' for t in dis)} of {len(dis):,}")
info("final-answer labels of the disabled tools", str(dict(collections.Counter(t["told"] for t in dis).most_common())))
report("6.2 Limitations (third), disabled tools replaced with other means",
       pct(sum(t["outcome"] == "other_means" for t in dis), len(dis)), "80.6%",
       f"{sum(t['outcome'] == 'other_means' for t in dis)} of {len(dis):,}")
wc = [r for r in R.values() if r["run"] == "with_config"]
report("6.2 Limitations (third), agent repairs that add a server option enabling a tool",
       sum(r["wrote_server_option"] for r in R.values()), 0,
       f"of {len(wc)} runs whose copy kept the MCP configuration file; {len(R)} runs in all")

print()
print("=" * 100)
print("Finding 3")
print("=" * 100)
report("Finding 3, affected projects with all stale tool names repaired", f"{L['full_repair']} of {n_aff}", "0 of 235")
report("Finding 3, projects that downgrade the server", sum(down), 0)
report("Finding 3, stale tools correctly modified / replaced with other means",
       f"{pct(c['correctly_modified'], n)} / {pct(c['other_means'], n)}", "23.7% / 57.9%")
report("Finding 3, mean time / cost per repair", f"{round(statistics.mean(times))} s / US${statistics.mean(costs):.2f}",
       "190 s / US$0.55")
report("Finding 3, repairs involving configuration fields that expand permissions", pct(pc["expanded"], len(perm)), "26.4%")

print(f"\n{sum(results)} of {len(results)} values match, {len(results) - sum(results)} do not.")
