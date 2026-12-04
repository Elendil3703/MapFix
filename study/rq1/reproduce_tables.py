"""Recompute every number of paper Section 3 (dataset construction, Table "Samples Used in the Study") and
Section 4 (RQ1: Table "Drift Categories of the 692 Changes in Sample B", the in-text numbers and Finding 1),
including the Cohen's kappa values of the labeling, from case-level data.

Inputs, relative to the repository root:
  dataset/servers.json, releases.json, tool_lists/*.jsonl.gz, updates.jsonl, tool_changes.jsonl,
  removed_tools.jsonl, deleted_tools_in_source.jsonl, release_notes.jsonl, projects.jsonl,
  stale_tool_names.jsonl
  study/rq1/data/config_repos.jsonl.gz      repositories and the servers they declare (Steps 1 to 3)
  study/rq1/data/agent_files.jsonl.gz       agent files listed and downloaded in Step 5
  study/rq1/data/stale_tool_names_unfiltered.jsonl, default_off_check.jsonl, enabled_tools.jsonl
                                            stale tool names before the "loaded by an agent" filter
  study/rq1/data/labels/                    the two labelers' outputs and the adjudications

Counting units (as in the original scripts in study/rq1/analysis/):
  * Server: the paper counts 49 servers. A remote server has no release history of its own and reuses the
    history of the package of the same operator; that history is counted once for each server. The dataset
    files store histories per package (45 packages), so removed_tools.jsonl has 851 rows (per package) and
    the paper's sample B has 930 removed tools (per server). updates.jsonl has 2,220 rows per package; per
    server there are 2,449 updates, of which 2,443 are comparable (both releases started in the same kind
    of working directory): sample A.
  * Change: the connected group of removed tools and their replacements in one update (field `group`).
  * Project: a (server, repository) pair of projects.jsonl.
Percentages are rounded half up to one decimal place.

Each output line gives the place in the paper, the computed value, the value printed in the paper, and
MATCH or MISMATCH. The paper values are typed in for comparison only; nothing is derived from them.
Lines marked "check" verify that a published file follows from the staged inputs; lines marked "extra"
print a number that the paper does not report.

Usage (from the repository root, Python 3.11+, standard library only):
  python3 study/rq1/reproduce_tables.py
"""
import collections
import glob
import gzip
import json
import os
import re
import statistics
import sys
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

ROOT = os.getcwd()
DS = os.path.join(ROOT, "dataset")
HERE = os.path.join(ROOT, "study", "rq1", "data")
if not os.path.isdir(DS) or not os.path.isdir(HERE):
    sys.exit("run from the repository root: python3 study/rq1/reproduce_tables.py")

results = []


def pct(a, b):
    return str((Decimal(a) * 100 / Decimal(b)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def fmt(n):
    return f"{n:,}" if isinstance(n, int) else str(n)


def report(where, computed, paper):
    computed, paper = str(computed), (None if paper is None else str(paper))
    status = "extra" if paper is None else ("MATCH" if computed == paper else "MISMATCH")
    results.append(status)
    tail = "" if paper is None else f"   (paper: {paper})"
    print(f"[{status:8}] {where}: {computed}{tail}")


def check(where, ok, detail=""):
    results.append("check-ok" if ok else "check-FAIL")
    print(f"[{'check' if ok else 'CHECKFAIL':8}] {where}: {'holds' if ok else 'does not hold'}{(' ' + detail) if detail else ''}")


def jl(path):
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def section(title):
    print("\n== " + title)


# ---------------------------------------------------------------- shared inputs
sel = json.load(open(os.path.join(DS, "servers.json")))
history = {x["server"]: x["server"] for x in sel["local"]} | {x["server"]: x["package"] for x in sel["remote"]}
package_of = {x["server"]: x["package"] for x in sel["remote"]}
SERVERS = list(history)
subcommand = {x["server"] for x in sel["local"] if x["mcp_subcommand"]}
releases = json.load(open(os.path.join(DS, "releases.json")))
updates_pkg = jl(os.path.join(DS, "updates.jsonl"))
changes_pkg = jl(os.path.join(DS, "tool_changes.jsonl"))


def per_server(rows):
    """One copy of each per-package row for every server whose history the package is."""
    return [dict(r, server=s, package=r["server"]) for s, pkg in history.items() for r in rows if r["server"] == pkg]


def slug(sid):
    return re.sub(r"[^\w.-]+", "_", sid)


_tool_cache = {}


def tool_rows(pkg):
    """version -> row of tool_lists (a successful row wins over a failed one for the same version)."""
    if pkg not in _tool_cache:
        best = {}
        for r in jl(os.path.join(DS, "tool_lists", slug(pkg) + ".jsonl.gz")):
            if r["status"] == "ok" or r["version"] not in best:
                best[r["version"]] = r
        _tool_cache[pkg] = best
    return _tool_cache[pkg]


def tools_of(pkg, version):
    r = tool_rows(pkg)[version]
    assert r["status"] == "ok", (pkg, version)
    return {t["name"]: t for t in r.get("tools") or []}


def kappa(a, b):
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = collections.Counter(a), collections.Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / n / n
    return round(po, 3), (round((po - pe) / (1 - pe), 3) if pe < 1 else None)


updates = per_server(updates_pkg)
comparable = [u for u in updates if u["comparable"]]
changes = per_server(changes_pkg)
by_update = collections.defaultdict(list)
for c in changes:
    by_update[(c["server"], c["from"], c["to"])].append(c)
removed = per_server(jl(os.path.join(DS, "removed_tools.jsonl")))
in_source = {(r["server"], r["to"], r["tool"]): r["in_new_code"] for r in jl(os.path.join(DS, "deleted_tools_in_source.jsonl"))}
notes = jl(os.path.join(DS, "release_notes.jsonl"))
projects = jl(os.path.join(DS, "projects.jsonl"))
stale = jl(os.path.join(DS, "stale_tool_names.jsonl"))

# ================================================================ Section 3
section("Section 3.1 Dataset Construction")
repos = jl(os.path.join(HERE, "config_repos.jsonl.gz"))
report("Step 1, repositories after excluding forks, templates and files no agent reads",
       fmt(sum(r["in_step1"] for r in repos)), "82,641")
third = [r for r in repos if r["servers"]]
report("Step 2, repositories that declare a public server", fmt(len(third)), "50,189")
report("Step 2, public servers", fmt(len({s for r in third for s in r["servers"]})), "15,203")
chosen = set(SERVERS)
report("Step 3, selected servers", len(chosen), 49)
owners = {x["server"]: x["owners"] for x in sel["considered"]}
report("Step 3, popularity threshold (repository owners; servers.json min_owners)", sel["min_owners"], 100)
check("Step 3, every selected server has at least min_owners owners",
      all(owners[s] >= sel["min_owners"] for s in chosen), f"(smallest: {min(owners[s] for s in chosen)})")
report("Step 3, servers installed from packages", len(sel["local"]), 44)
report("Step 3, remote servers", len(sel["remote"]), 5)
covered = sum(any(s in chosen for s in r["servers"]) for r in third)
report("Step 3, repositories covered by the 49 servers", fmt(covered), "28,558")
report("Step 3, share of the 50,189 repositories (%)", pct(covered, len(third)), "56.9")

n_rel = n_ok = 0
for s, pkg in history.items():
    vs = [v for v in releases[pkg] if "margin_hours" not in v]          # stable releases, no "as of" points
    if s in subcommand:                                                 # CLIs: from the first MCP release on
        first = min(u["from_date"] for u in updates_pkg if u["server"] == pkg)
        vs = [v for v in vs if v["published"] >= first]
    rows = tool_rows(pkg)
    n_rel += len(vs)
    n_ok += sum(1 for v in vs if v["version"] in rows and rows[v["version"]]["status"] == "ok")
report("Step 4, releases of the 49 servers", fmt(n_rel), "2,646")
report("Step 4, releases that start successfully", fmt(n_ok), "2,537")
report("Step 4, updates in the dataset (comparable updates, per server)", fmt(len(comparable)), "2,443")
report("Step 4, extra: all main-line updates per server, incl. 6 not comparable", fmt(len(updates)), None)

per_srv = collections.Counter(p["server"] for p in projects)
report("Step 5, projects sampled per server", "100" if set(per_srv.values()) == {100} else str(sorted(set(per_srv.values()))), "100")
check("Step 5, one repository per owner within each server",
      max(collections.Counter((p["server"], p["owner"]) for p in projects).values()) == 1)
report("Step 5, projects", fmt(len(projects)), "4,900")
report("Step 5, repositories", fmt(len({p["repo"] for p in projects})), "4,535")
files = jl(os.path.join(HERE, "agent_files.jsonl.gz"))
report("Step 5, downloaded agent files", fmt(sum(f["fetched"] for f in files)), "192,148")
check("Step 5, the agent files belong to the sampled repositories",
      {f["repo"] for f in files} <= {p["repo"] for p in projects})

# ================================================================ Samples table
section("Section 3.2, Table 1 'Samples Used in the Study'")
report("Table 1, row A (all updates), Size", fmt(len(comparable)), "2,443")
b_updates = {(r["server"], r["from"], r["to"]) for r in removed}
b_servers = {r["server"] for r in removed}
report("Table 1, row B (updates that remove tools), Size", len(b_updates), 118)
report("Table 1, row B, servers", len(b_servers), 34)
removed_in_a = {(u["server"], u["from"], u["to"]) for u in comparable
                if any(c["kind"] == "tool_removed" for c in by_update[(u["server"], u["from"], u["to"])])}
check("Table 1, row B = updates in A whose new tool list lacks a tool of the old list", removed_in_a == b_updates)
report("Table 1, row Removed tools, Size", len(removed), 930)
report("Table 1, row Removed tools, extra: rows of dataset/removed_tools.jsonl (per package)",
       len(jl(os.path.join(DS, "removed_tools.jsonl"))), None)
change_groups = collections.defaultdict(list)
for r in removed:
    change_groups[(r["server"], r["group"])].append(r)
report("Table 1, row Changes, Size", len(change_groups), 692)
report("Table 1, row C (all projects), Size", fmt(len(projects)), "4,900")
d_servers = b_servers - {"npm:nx-mcp"}
d_projects = [p for p in projects if p["server"] in d_servers]
report("Table 1, row D (projects of servers in B, without nx-mcp), Size", fmt(len(d_projects)), "3,300")
print("[n/a     ] Table 1, row Unpinned projects (3,031): needs the commit history of the projects "
      "(pinning at the time of each removal); reproduced in the RQ3 part of the package, not here")
e_projects = {(r["server"], r["repo"]) for r in stale}
report("Table 1, row E (projects with stale tool names), Size", len(e_projects), 218)
report("Table 1, row E, servers", len({s for s, _ in e_projects}), 26)
print("[n/a     ] Table 1, rows F (218 repair groups, 1,682 stale tools, 72 permission-related groups), "
      "G (230 task cases), H (254 distinct stale tool names): built from the repair and task experiments; "
      "reproduced in the RQ2, RQ3 and evaluation parts of the package, not here")
report("Table 1, extra: distinct (package, stale tool name) pairs in E (not sample H; see MANIFEST)",
       len({(package_of.get(r["server"], r["server"]), r["tool"]) for r in stale}), None)

# ================================================================ Section 4.1.1
section("Section 4.1.1 Release and Removal Frequency")
gaps = []
for s, pkg in history.items():
    vs = [v for v in releases[pkg] if "margin_hours" not in v]
    if s in subcommand:
        first = min(u["from_date"] for u in updates_pkg if u["server"] == pkg)
        vs = [v for v in vs if v["published"] >= first]
    ts = sorted(datetime.fromisoformat(v["published"][:19]) for v in vs)
    g = [(b - a).total_seconds() / 86400 for a, b in zip(ts, ts[1:])]
    if g:
        gaps.append(round(statistics.median(g), 1))
report("4.1.1, median release interval of the servers (days)", statistics.median(gaps), "4.8")
mod = sum(bool(by_update[(u["server"], u["from"], u["to"])]) for u in comparable)
report("4.1.1, updates with at least one modification (%)", pct(mod, len(comparable)), "39.9")
GROUP = {"tool_added": "tools added", "tool_removed": "tools removed", "description_changed": "descriptions",
         "annotations_changed": "annotations"}
kinds = collections.Counter()
for u in comparable:
    for k in {GROUP.get(c["kind"], "parameters") for c in by_update[(u["server"], u["from"], u["to"])]}:
        kinds[k] += 1
report("4.1.1, extra: updates by kind of modification (one update can have several)",
       ", ".join(f"{k} {v}" for k, v in kinds.most_common()), None)
rem = sum(any(c["kind"] == "tool_removed" for c in by_update[(u["server"], u["from"], u["to"])]) for u in comparable)
report("4.1.1, updates that remove tools (%)", pct(rem, len(comparable)), "4.8")
srv_rem = {u["server"] for u in comparable if any(c["kind"] == "tool_removed" for c in by_update[(u["server"], u["from"], u["to"])])}
report("4.1.1, servers that remove a tool at least once (%)", pct(len(srv_rem), len(SERVERS)), "69.4")
report("4.1.1, servers that remove a tool at least once (count)", f"{len(srv_rem)} of {len(SERVERS)}", "34 of 49")

# ================================================================ labels: removed tools
section("Section 4.1.2 Drift Categories: labeling")
LAB = os.path.join(HERE, "labels")
idx = {x["pair"]: x for x in json.load(open(os.path.join(LAB, "removed_tools", "index.json")))}
DISPATCH = {"command", "commands", "action", "operation", "method", "subcommand"}


def load_codes(paths):
    out = collections.defaultdict(dict)
    for p in paths:
        for r in jl(p):
            if "code" in r:
                out[r["pair"]][r["tool"]] = r
    return out


def classify(pair, codes):
    """Drift category of each removed tool of one update from a set of target labels (rq1_finalize.py)."""
    p = idx[pair]
    A, B = tools_of(p["server"], p["from"]), tools_of(p["server"], p["to"])
    targets, unclear = {}, set()
    for tool, c in codes.items():
        targets[tool] = [x for x in c["targets"] if x in B]
        if c["code"] == "unclear":
            unclear.add(tool)
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for tool, ts in targets.items():
        for t in ts:
            parent[find(("old", tool))] = find(("new", t))
            if t in A:                                    # a surviving tool counts as one more old tool
                parent[find(("old", t))] = find(("new", t))
    groups = collections.defaultdict(set)
    for node in list(parent):
        groups[find(node)].add(node)
    out = {}
    for tool, ts in targets.items():
        if tool in unclear:
            out[tool] = ("unclear", ts)
        elif not ts:
            out[tool] = ("1→0", ts)
        else:
            g = groups[find(("old", tool))]
            a, b = sum(k == "old" for k, _ in g), sum(k == "new" for k, _ in g)
            out[tool] = ("1→1" if a == 1 and b == 1 else "n→1" if b == 1 else "1→n" if a == 1 else "n→m", ts)
    return out


RT = os.path.join(LAB, "removed_tools")
first = load_codes(sorted(glob.glob(os.path.join(RT, "codes_*.jsonl"))))
second = load_codes([os.path.join(RT, "second.jsonl")] + sorted(glob.glob(os.path.join(RT, "second_more_*.jsonl"))))
adj = {(r["pair"], r["tool"]): r for r in jl(os.path.join(RT, "adjudicated_tools.jsonl"))}
fa, fb, same_t = [], [], 0
final_targets = {}
for pair in sorted(first):
    c1, c2 = classify(pair, first[pair]), classify(pair, second[pair])
    for tool in sorted(first[pair]):
        fa.append(c1[tool][0])
        fb.append(c2[tool][0])
        same_t += set(c1[tool][1]) == set(c2[tool][1])
        p = idx[pair]
        if (pair, tool) in adj:
            final_targets[(p["server"], p["to"], tool)] = set(adj[(pair, tool)]["targets"])
        else:
            final_targets[(p["server"], p["to"], tool)] = set(first[pair][tool]["targets"])
report("4.1.2, labeled updates and removed tools (per package)", f"{len(first)} updates, {len(fa)} tools", None)
report("4.1.2, Cohen's kappa of the two labelers (drift category derived from the replacement labels)",
       f"{kappa(fa, fb)[1]:.2f}", "0.98")
report("4.1.2, extra: kappa to three decimals; observed agreement",
       f"{kappa(fa, fb)[1]}; {kappa(fa, fb)[0]}", None)
report("4.1.2, extra: tools with the same replacement set from both labelers", f"{same_t} of {len(fa)}", None)
report("4.1.2, extra: tools sent to adjudication", len(adj), None)
pub = {(r["server"], r["to"], r["tool"]): set(r["targets"]) for r in jl(os.path.join(DS, "removed_tools.jsonl"))}
new_names = {(p["server"], p["to"]): set(tools_of(p["server"], p["to"])) for p in idx.values()}
check("4.1.2, dataset/removed_tools.jsonl targets = agreed or adjudicated labels (restricted to tools of the new release)",
      set(pub) == set(final_targets) and all(pub[k] == final_targets[k] & new_names[(k[0], k[1])] for k in pub))

# ================================================================ Table drift categories
section("Section 4.1.2, Table 2 'Drift Categories of the 692 Changes in Sample B'")
cat = collections.Counter(v[0]["class"] for v in change_groups.values())
n_ch = len(change_groups)
deleted = [r for r in removed if r["class"] == "1→0"]
dis = sum(in_source[(r["package"], r["to"], r["tool"])] for r in deleted)
gone = len(deleted) - dis
for label, key, paper in (("Rename", "1→1", "237 (34.2%)"), ("Merge", "n→1", "92 (13.3%)"),
                          ("Split", "1→n", "18 (2.6%)"), ("Regroup", "n→m", "5 (0.7%)"),
                          ("Deletion", "1→0", "340 (49.1%)")):
    report(f"Table 2, row {label}, Changes", f"{cat[key]} ({pct(cat[key], n_ch)}%)", paper)
check("Table 2, every deletion change has exactly one removed tool",
      all(len(v) == 1 for v in change_groups.values() if v[0]["class"] == "1→0"))
report("Table 2, row Disabled by default, Changes", f"{dis} ({pct(dis, n_ch)}%)", "248 (35.8%)")
report("Table 2, row Deleted from the source code, Changes", f"{gone} ({pct(gone, n_ch)}%)", "92 (13.3%)")
report("4.1.2 text, deletion share of the changes (%)", pct(cat["1→0"], n_ch), "49.1")
report("4.1.2 text, rename share (%)", pct(cat["1→1"], n_ch), "34.2")
report("4.1.2 text, merge share (%)", pct(cat["n→1"], n_ch), "13.3")
report("4.1.2 text, deleted tools still in the source code of the new release (%)", pct(dis, len(deleted)), "72.9")
report("4.1.2, extra: removed tools by drift category (tools, not changes)",
       ", ".join(f"{k} {v}" for k, v in collections.Counter(r["class"] for r in removed).most_common()), None)
tm = [r for r in removed if r["package"] == "npm:task-master-ai" and r["tool"] == "add_task"]
check("4.1.2 text, example: task-master-ai add_task is deleted and still in the source code",
      bool(tm) and all(r["class"] == "1→0" and in_source[(r["package"], r["to"], r["tool"])] for r in tm))

# ================================================================ Section 4.1.3
section("Section 4.1.3 Disclosure of Removals")
RN = os.path.join(LAB, "release_notes")
FIELDS = ("notice", "migration", "breaking_label")
n1 = {r["file"]: r for p in sorted(glob.glob(os.path.join(RN, "notes_codes_*.jsonl"))) for r in jl(p)}
n2 = {r["file"]: r for p in [os.path.join(RN, "notes_second.jsonl")] + sorted(glob.glob(os.path.join(RN, "notes_second_more_*.jsonl")))
      for r in jl(p)}
nadj = {r["file"]: r for r in jl(os.path.join(RN, "adjudicated_notes.jsonl"))}
ks = sorted(n1)
check("4.1.3, both labelers labeled the same updates", set(ks) == set(n2), f"({len(ks)} updates, per package)")
kap = {f: kappa([n1[k][f] for k in ks], [n2[k][f] for k in ks])[1] for f in FIELDS}
report("4.1.3, Cohen's kappa, notice (how the notes mention the removed tools)", f"{kap['notice']:.2f}", "0.96")
report("4.1.3, extra: kappa, replacement named (migration) and marked breaking",
       f"{kap['migration']}, {kap['breaking_label']}", None)
report("4.1.3, extra: updates sent to adjudication", len(nadj), None)


def note_file(pkg, a, b):
    return re.sub(r"[^\w.-]+", "_", f"{pkg}_{a}_{b}") + ".md"


ok = True
for r in notes:
    k = note_file(package_of.get(r["server"], r["server"]), r["from"], r["to"])
    want = nadj[k] if k in nadj else n1[k]
    ok &= all(r[f] == want[f] for f in FIELDS) and (k in nadj or all(n1[k][f] == n2[k][f] for f in FIELDS))
check("4.1.3, dataset/release_notes.jsonl labels = agreed or adjudicated labels", ok)
m = len(notes)
report("4.1.3, updates examined", m, 118)
check("4.1.3, the release-note updates are exactly sample B",
      {(r["server"], r["from"], r["to"]) for r in notes} == b_updates)
nc = collections.Counter(r["notice"] for r in notes)
report("4.1.3, no release notes or notes that do not mention the removed tools (%)", pct(nc["none"] + nc["silent"], m), "52.5")
report("4.1.3, notes list every removed tool (%)", pct(nc["named"], m), "28.0")
report("4.1.3, extra: notice counts", ", ".join(f"{k} {v}" for k, v in nc.most_common()), None)
report("4.1.3, notes name a replacement (%)", pct(sum(r["migration"] == "yes" for r in notes), m), "28.8")
report("4.1.3, notes mark the update as breaking (%)", pct(sum(r["breaking_label"] == "yes" for r in notes), m), "12.7")
bump = collections.Counter(r["bump"] for r in notes)
report("4.1.3, updates that increment the major version (%)", pct(bump["major"], m), "11.0")
report("4.1.3, updates that increment only a minor or patch number (%)", pct(bump["minor"] + bump["patch"], m), "41.5")
report("4.1.3, 0.x releases (%)", pct(bump["0.x-minor"] + bump["0.x-patch"], m), "46.6")
report("4.1.3, extra: date-based version numbers (calver), not mentioned in the paper",
       f"{bump['calver']} ({pct(bump['calver'], m)}%)", None)

# ================================================================ Section 4.2.1
section("Section 4.2.1 Pinning and Affected Projects")
pins = collections.Counter(p["pin"] for p in projects)
report("4.2.1, projects that specify an exact version (%)", pct(pins["exact"], len(projects)), "6.1")
report("4.2.1, projects that do not pin an exact version (%)", pct(len(projects) - pins["exact"], len(projects)), "93.9")
report("4.2.1, extra: pins of the 4,900 projects", ", ".join(f"{k} {v}" for k, v in pins.most_common()), None)

# check that dataset/stale_tool_names.jsonl follows from the unfiltered stale names (step6_loaded.py)
AGENTS = ["claude", "cursor", "vscode", "codex", "opencode"]
cfg = {(p["server"], p["repo"]): set(p["agents"]) for p in projects}
drop = {(x["server"], x["repo"]) for x in jl(os.path.join(HERE, "default_off_check.jsonl")) if x["status"] != "off"}
on = {(x["server"], x["repo"], x["agent"], x["tool"]) for x in jl(os.path.join(HERE, "enabled_tools.jsonl"))}


def readers(r):
    if r["agent"] != "shared":
        return {r["agent"]}
    return set(AGENTS) if os.path.basename(r["path"]) == "AGENTS.md" else set()


unfiltered = jl(os.path.join(HERE, "stale_tool_names_unfiltered.jsonl"))
kept = []
for r in unfiltered:
    pair = (r["server"], r["repo"])
    if r["pin"] == "exact" or pair in drop or not (readers(r) & cfg[pair]):
        continue
    if all((r["server"], r["repo"], a, r["tool"]) in on or (r["server"], r["repo"], a, "*") in on for a in readers(r) & cfg[pair]):
        continue
    kept.append(r)
check("4.2.1, dataset/stale_tool_names.jsonl = unfiltered stale names minus pinned projects, enabled tools, "
      "and files no configured agent reads", kept == stale, f"({len(unfiltered)} -> {len(kept)} rows)")
check("4.2.1, no project in E pins an exact version", all(r["pin"] != "exact" for r in stale))
named = {(r["server"], r["repo"]) for r in map(json.loads, open(os.path.join(DS, "projects_with_tool_names.jsonl")))}
report("4.2.1, projects that contain hard-coded tool names", f"{len(named):,}", "1,035")
check("4.2.1, every project with stale tool names is one of them", set(e_projects) <= named)
report("4.2.1, projects with at least one stale tool name", len(e_projects), 218)
report("4.2.1, share of the projects with hard-coded tool names (%)", pct(len(e_projects), len(named)), "21.1")
report("4.2.1, share of all 4,900 projects (%)", pct(len(e_projects), len(projects)), "4.4")
report("4.2.1, servers of these projects", f"{len({s for s, _ in e_projects})} of {len(SERVERS)}", "26 of 49")

# ================================================================ Section 4.2.2
section("Section 4.2.2 Locations")
pos = collections.defaultdict(set)
for r in stale:
    pos[r["position"]].add((r["server"], r["repo"]))
n_e = len(e_projects)
report("4.2.2, natural-language instructions (position text), share of the 218 projects (%)", pct(len(pos["text"]), n_e), "72.0")
report("4.2.2, tools listed in subagent definitions (position tool_list), share (%)", pct(len(pos["tool_list"]), n_e), "19.7")
report("4.2.2, allow rules (position allow), share (%)", pct(len(pos["allow"]), n_e), "14.7")
report("4.2.2, extra: projects per position",
       ", ".join(f"{k} {len(v)}" for k, v in sorted(pos.items(), key=lambda kv: -len(kv[1]))), None)
check("4.2.2, tool_list and allow are the two most frequent configuration fields",
      sorted((p for p in pos if p != "text"), key=lambda p: -len(pos[p]))[:2] == ["tool_list", "allow"])
latest = {}
for r in jl(os.path.join(DS, "removed_tools.jsonl")):      # per package: the latest change that removed the name
    k = (r["server"], r["tool"])
    if k not in latest or r["to_date"] > latest[k]["to_date"]:
        latest[k] = r
cls_of_name = collections.Counter(latest[(package_of.get(r["server"], r["server"]), r["tool"])]["class"] for r in stale)
report("4.2.2, stale tool names that come from a split", cls_of_name["1→n"], 0)
report("4.2.2, drift categories that the stale tool names belong to", f"{len(cls_of_name)} of 5", "4 of 5")

# ================================================================ Finding 1
section("Finding 1 (and the same numbers in the Introduction)")
report("Finding 1, bullet 1, servers that remove tools at least once (%)", pct(len(srv_rem), len(SERVERS)), "69.4")
report("Finding 1, bullet 1, updates that remove tools and list the removed tools (%)", pct(nc["named"], m), "28.0")
report("Finding 1, bullet 2, deleted tools only disabled by default (%)", pct(dis, len(deleted)), "72.9")
report("Finding 1, bullet 3, projects with stale tool names among those with hard-coded tool names (%)", pct(len(e_projects), len(named)), "21.1")
check("Finding 1, bullet 3, natural-language instructions are the most frequent location",
      max(pos, key=lambda p: len(pos[p])) == "text")

# ================================================================ extra kappa
section("Extra: labeling of tool names in text (codebook dataset/codebooks/tool_names_in_text.md; not reported in the paper)")
TN = os.path.join(LAB, "tool_names_in_text")


def by_id(pattern):
    return {r["id"]: r for p in sorted(glob.glob(os.path.join(TN, pattern))) for r in jl(p)}


for name, pa, pb in (("bare names at a location (Part A)", "a_batch_*.jsonl", "b_batch_*.jsonl"),
                     ("projects whose only stale names are bare names (Part C)", "a_stale*.jsonl", "b_stale*.jsonl")):
    a, b = by_id(pa), by_id(pb)
    ids = sorted(a)
    assert set(ids) == set(b)
    po, k = kappa([a[i]["code"] for i in ids], [b[i]["code"] for i in ids])
    report(f"extra, {name}: items, agreement, Cohen's kappa", f"{len(ids)}, {po}, {k}", None)

# ================================================================ summary
print()
c = collections.Counter(results)
print("summary:", ", ".join(f"{k} {v}" for k, v in sorted(c.items())))
sys.exit(1 if c["MISMATCH"] or c["check-FAIL"] else 0)
