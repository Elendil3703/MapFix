"""Print the paper's numbers on the accuracy of the tool mapping table (Section 8.1, the RQ4 Finding box) and the
thresholds of MapFix Stage 1 (Section 7, Step 2), computed from case-level data, and compare them with the paper.

Python standard library only. Run from the repo root:
  python3 study/rq4/table_accuracy/reproduce_tables.py

Reads (public layout):
  dataset/removed_tools.jsonl                                the labels of sample B (drift category per removed tool)
  dataset/servers.json                                       which package history each of the 49 servers uses
  dataset/stale_tool_names.jsonl                             the stale tool names in the projects (sample H)
  dataset/releases.json, dataset/tool_lists/*.jsonl.gz       release order and newest tool lists (for chaining)
  study/rq4/table_accuracy/data/variant_mappings.jsonl       leave-one-server-out category per variant and removed tool
  study/rq4/table_accuracy/data/loso_mappings.jsonl          leave-one-server-out mappings of MapFix with the labels
  study/rq4/table_accuracy/data/loso_thresholds.json         thresholds chosen for each held-out server
  mapfix/stage1/2_chain_mappings.py                          the chaining of Step 4 (standard library only)
  mapfix/stage1/data/option_probing/servers/*.json           recorded option probing (run time per server)
  mapfix/tables/tool_mapping_table.jsonl                     the table (row counts, for orientation only)

The data files in study/rq4/table_accuracy/data/ are written by evaluate_matching.py and evaluate_chaining.py.

Counting rule (from the summary scripts): removed tools are counted per server (49 servers), not per package (45).
A package whose history also stands in for a remote server counts twice, so 851 labeled rows give 930 removed tools.
Sample H counts each stale tool name of stale_tool_names.jsonl once per package: a name held under a remote server is
looked up under the package whose history the remote server uses (260 distinct (package, name) pairs).
"""
import collections, glob, importlib.util, json, os, statistics

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
D = lambda *p: os.path.join(ROOT, *p)
HERE = D("study", "rq4", "table_accuracy", "data")

results = []  # (where, computed text, paper text)


def report(where, value, paper):
    results.append((where, value, paper))
    print(f"{where}: {value}" + ("" if paper is None else f"   [paper: {paper}]"))


def pct(a, b):
    return f"{100 * a / b:.1f}%"


# ---------- labels and per-server weights ----------
labels = {(r["server"], r["from"], r["to"], r["tool"]): r for r in map(json.loads, open(D("dataset", "removed_tools.jsonl")))}
sel = json.load(open(D("dataset", "servers.json")))
hist = {x["server"]: x["server"] for x in sel["local"]} | {x["server"]: x["package"] for x in sel["remote"]}
WEIGHT = collections.Counter(hist.values())
n_servers = len(hist)
n_b = sum(WEIGHT[k[0]] for k in labels)
print(f"(labeled rows {len(labels)} over {len({k[0] for k in labels})} packages; {n_servers} servers; "
      f"packages counted twice: {sorted(s for s, w in WEIGHT.items() if w > 1)})")
report("Section 8.1 (and Section 4.1): removed tools of sample B", n_b, "930")

# ---------- Steps 1 to 3, leave-one-server-out, one update at a time ----------
by_var = collections.defaultdict(dict)
for r in map(json.loads, open(os.path.join(HERE, "variant_mappings.jsonl"))):
    by_var[r["variant"]][(r["server"], r["from"], r["to"], r["tool"])] = r
acc = {}
for v, rows in by_var.items():
    assert set(rows) == set(labels), v
    ok = sum(WEIGHT[k[0]] for k, r in rows.items() if r["pred"] == labels[k]["class"])
    acc[v] = (ok, n_b)
report("Section 8.1: table assigns the labeled drift category (930 removed tools)", f"{acc['full'][0]} of {n_b} = {pct(*acc['full'])}", "90.0%")
tgt = sum(WEIGHT[k[0]] for k, r in by_var["full"].items()
          if r["pred"] == labels[k]["class"] and set(r["targets"]) == set(labels[k]["targets"] or []))
report("Section 8.1: table also has the labeled replacement tools", f"{tgt} of {n_b} = {pct(tgt, n_b)}", "88.0%")
report("Section 8.1: rule-based matching alone", f"{acc['rules_only'][0]} of {n_b} = {pct(*acc['rules_only'])}", "78.5%")
report("Section 8.1: description matching alone", f"{acc['no_rules'][0]} of {n_b} = {pct(*acc['no_rules'])}", "86.5%")
for v in sorted(acc):
    if v not in ("full", "rules_only", "no_rules"):
        report(f"(not in the paper) variant {v}", f"{acc[v][0]} of {n_b} = {pct(*acc[v])}", None)

# ---------- thresholds of Step 2 ----------
th = json.load(open(os.path.join(HERE, "loso_thresholds.json")))["full"]
for key, paper in (("tau", "0.78"), ("tau_unch", "0.96")):
    c = collections.Counter(round(x[key], 2) for x in th.values())
    val, cnt = c.most_common(1)[0]
    report(f"Section 7, Step 2: threshold {key} chosen by leave-one-server-out (most often)",
           f"{val} (in {cnt} of {len(th)} folds)", paper)

# ---------- Step 4: chained mappings vs chained labels on sample H ----------
spec = importlib.util.spec_from_file_location("chain_mappings", D("mapfix", "stage1", "2_chain_mappings.py"))
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)
rows = [json.loads(l) for l in open(os.path.join(HERE, "loso_mappings.jsonl"))]
for r in rows:  # the labels in loso_mappings.jsonl are those of removed_tools.jsonl
    k = (r["server"], r["from"], r["to"], r["tool"])
    assert r["coded"] == labels[k]["class"] and r["coded_targets"] == labels[k]["targets"], k
events, latest, final = C.make_chainer(D("dataset"), rows)
stale = {(r["server"], r["tool"]) for r in map(json.loads, open(D("dataset", "stale_tool_names.jsonl")))}
# A remote server uses the release history of its package, so a name held under a remote server is looked up under
# the package, and a name of the same package is counted once.
in_h = sorted({(hist[s], t) for s, t in stale})
assert all(k in events for k in in_h), "a stale tool name has no labeled removal"
ok = sum(final(*k, "pred")[0] == final(*k, "coded")[0] for k in in_h)
report("Section 3 (Table of samples, row H) and Section 8.1: stale tool names of sample H", len(in_h), "260")
report("Section 8.1: table gives the labeled drift category in the newest release (260 names)",
       f"{ok} of {len(in_h)} = {pct(ok, len(in_h))}", "91.9%")
print(f"  (distinct (server, name) pairs in stale_tool_names.jsonl: {len(stale)}; distinct (package, name) pairs: {len(in_h)})")
alln = sorted(events)
oka = sum(final(*k, "pred")[0] == final(*k, "coded")[0] for k in alln)
report("(not in the paper) all labeled removed names, chained", f"{oka} of {len(alln)} = {pct(oka, len(alln))}", None)

# ---------- Finding box ----------
report("Section 8, Finding box: labeled drift category for the removed tools", pct(*acc["full"]), "90.0%")
report("Section 8, Finding box: labeled drift category for the stale tool names", pct(ok, len(in_h)), "91.9%")

# ---------- one-time cost of option probing (candidate derivation, see the manifest) ----------
secs = {}
for p in glob.glob(D("mapfix", "stage1", "data", "option_probing", "servers", "*.json")):
    d = json.load(open(p))
    if "seconds" in d:
        secs[d["server"]] = (d["seconds"], d.get("stage"))
held = [s for s, st in secs.values() if st == "stage2"]
report("Section 8.2, First: option probing run time per server, median (servers probed from a cold start, "
       "candidate derivation)", f"{statistics.median(held) / 60:.1f} minutes over {len(held)} servers", "about four minutes")
print(f"  (median over all {len(secs)} servers including the six re-run from the start cache: "
      f"{statistics.median(s for s, _ in secs.values()) / 60:.1f} minutes)")

# ---------- the table itself (orientation, not a paper number) ----------
tab = [json.loads(l) for l in open(D("mapfix", "tables", "tool_mapping_table.jsonl"))]
print(f"(tool mapping table: {len(tab)} rows over {len({r['server'] for r in tab})} packages; fates "
      f"{dict(collections.Counter(r['fate'] for r in tab))})")

# ---------- comparison with the paper ----------
print("\nComparison with the paper:")
bad = 0
for where, value, paper in results:
    if paper is None:
        continue
    got = str(value)
    if paper.startswith("about"):
        same = 3.5 <= float(got.split()[0]) < 4.5   # "about four minutes"
    elif paper.endswith("%"):
        same = got.endswith(paper) or got == paper
    else:
        same = got.split(" ")[0] == paper
    bad += not same
    print(f"  {'MATCH   ' if same else 'MISMATCH'} {where}: computed {got}, paper {paper}")
print(f"{sum(p is not None for _, _, p in results) - bad} match, {bad} mismatch")
