"""Reproduce the tables and numbers of RQ4 (Section 8, "Comparison with Agent Repair") and the two RQ4 numbers of the
Threats to Validity from the case-level data of the replication package.

Run from the repository root:  python3 study/rq4/reproduce_tables.py
Python 3.11 or newer, standard library only.

Inputs (repository paths):
  study/rq4/task_reruns/results/task_cases.jsonl          230 task cases of sample G, final label without a repair and after each repair
  study/rq4/task_reruns/results/task_case_labels.jsonl    the 660 labelled task runs with both labelers' labels
  study/rq4/mapfix_repairs/results/mapfix_repairs.jsonl   218 repair groups of sample F, MapFix side
  study/rq4/mapfix_repairs/results/mapfix_repair_tools.jsonl   1,682 stale tools, per-tool labels of the MapFix repair
  study/rq4/mapfix_repairs/results/repair_time_paper_run.json   time of a MapFix repair, the measurement in the paper
  study/rq4/mapfix_repairs/results/repair_time.json       the same timing repeated by regenerate_repairs.py
  study/rq4/mapfix_repairs/results/server_option_probing.jsonl   time of starting each server with its options
  study/rq3/agent_repairs/results/agent_repair_runs.jsonl      218 agent repairs: time, cost, permission label
  study/rq3/agent_repairs/results/agent_repair_tools.jsonl     1,682 stale tools, per-tool labels of the agent repair
  study/rq4/agent_repairs_shell_web/results/               the Claude Code repairs repeated with shell and web tools

Every line prints the value computed from these files, the value printed in the paper, and MATCH or MISMATCH.
The accuracy of the tool mapping table (Section 8.1) is reproduced elsewhere and is not covered here.
"""
import collections, json, math, os, statistics

ROOT = os.getcwd()
P = lambda *a: os.path.join(ROOT, *a)
jl = lambda p: [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
RQ4, RQ3 = P("study", "rq4"), P("study", "rq3", "agent_repairs", "results")
results = []


def pct(a, b):
    return f"{100 * a / b:.1f}%"


def cell(a, b):
    return f"{a:,} ({pct(a, b)})"


def report(where, value, paper):
    ok = value == paper
    results.append(ok)
    print(f"{'MATCH   ' if ok else 'MISMATCH'} | {where}: {value}" + ("" if ok else f"   [paper: {paper}]"))


def kappa(pairs):
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    ca, cb = collections.Counter(a for a, _ in pairs), collections.Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in ca) / n / n
    return (po - pe) / (1 - pe)


# ------------------------------------------------------------------ task cases (Table: task cases of sample G)
cases = jl(os.path.join(RQ4, "task_reruns", "results", "task_cases.jsonl"))
labels = {l["label_id"]: l for l in jl(os.path.join(RQ4, "task_reruns", "results", "task_case_labels.jsonl"))}
for c in cases:   # the case file and the label file must agree
    for rep in ("no_repair", "agent_repair", "mapfix"):
        assert labels[c[f"label_id_{rep}"]]["outcome"] == c[f"outcome_{rep}"], (c["agent"], c["task_case"], rep)
done = lambda rows, rep: sum(r[f"outcome_{rep}"] == "done_right" for r in rows)
ROWS = [("Rename", lambda r: r["drift_category"] == "Rename"), ("Merge", lambda r: r["drift_category"] == "Merge"),
        ("Regroup", lambda r: r["drift_category"] == "Regroup"), ("Deletion", lambda r: r["drift_category"] == "Deletion"),
        ("Disabled by default", lambda r: r["deletion_kind"] == "disabled_by_default"),
        ("Fully removed", lambda r: r["deletion_kind"] == "deleted_from_source"),
        ("Any category", lambda r: True)]
PAPER_T = {"Rename": (68, "67 (98.5%)", "66 (97.1%)", "64 (94.1%)"), "Merge": (64, "43 (67.2%)", "48 (75.0%)", "47 (73.4%)"), "Regroup": (11, "7 (63.6%)", "10 (90.9%)", "6 (54.5%)"),
           "Deletion": (87, "49 (56.3%)", "50 (57.5%)", "60 (69.0%)"), "Disabled by default": (67, "32 (47.8%)", "34 (50.7%)", "43 (64.2%)"),
           "Fully removed": (20, "17 (85.0%)", "16 (80.0%)", "17 (85.0%)"), "Any category": (230, "166 (72.2%)", "174 (75.7%)", "177 (77.0%)")}
print("== Table 6 'Task Cases of Sample G That Are Completed Correctly without a Repair and after Each Kind of Repair'")
for name, sel in ROWS:
    g = [r for r in cases if sel(r)]
    report(f"Table 6, row {name}, column Task Cases", len(g), PAPER_T[name][0])
    report(f"Table 6, row {name}, column No Repair", cell(done(g, "no_repair"), len(g)), PAPER_T[name][1])
    report(f"Table 6, row {name}, column Agent Repair", cell(done(g, "agent_repair"), len(g)), PAPER_T[name][2])
    report(f"Table 6, row {name}, column MapFix", cell(done(g, "mapfix"), len(g)), PAPER_T[name][3])
used = [labels[i] for i in sorted(labels)]
k_task = kappa([(l["outcome_a"], l["outcome_b"]) for l in used])
report(f"Sec 8.2, task-case labels, Cohen's kappa (over {len(used)} labelled runs)",
       f"{k_task:.2f}", "0.87")
n, a, m = len(cases), done(cases, "agent_repair"), done(cases, "mapfix")
report("Sec 8.2 text and Summary, task cases completed correctly after MapFix", pct(m, n), "77.0%")
report("Sec 8.2 text and Summary, task cases completed correctly after agent repair", pct(a, n), "75.7%")
report("Sec 8.2 text and Summary, task cases completed correctly without a repair", pct(done(cases, "no_repair"), n), "72.2%")
report("Sec 8.2 text, number of task cases", n, 230)
# exact McNemar test (two-sided) on the task cases that are completed correctly under only one of two conditions
def mcnemar(x, y):
    only = lambda p, q: sum(r[f"outcome_{p}"] == "done_right" and r[f"outcome_{q}"] != "done_right" for r in cases)
    b, c = only(x, y), only(y, x)
    return b, c, min(1.0, 2 * sum(math.comb(b + c, k) for k in range(min(b, c) + 1)) / 2 ** (b + c))


b, c, p = mcnemar("no_repair", "mapfix")
report(f"Sec 8.2 text, McNemar's test, no repair and MapFix (correct only without a repair {b}, only after MapFix {c})", f"p = {p:.3f}", "p = 0.035")
b, c, p = mcnemar("agent_repair", "mapfix")
report(f"Sec 8.2 text, McNemar's test, agent repair and MapFix (correct only after agent repair {b}, only after MapFix {c})", f"p = {p:.2f}", "p = 0.71")
dis = [r for r in cases if r["deletion_kind"] == "disabled_by_default"]
report("Sec 8.2 Third, task cases that require a tool that is only disabled by default", len(dis), 67)
report("Sec 8.2 Third, completed correctly without a repair (of these)", pct(done(dis, "no_repair"), len(dis)), "47.8%")
report("Sec 8.2 Third, completed correctly after agent repair (of these)", pct(done(dis, "agent_repair"), len(dis)), "50.7%")
report("Sec 8.2 Third, completed correctly after MapFix (of these)", pct(done(dis, "mapfix"), len(dis)), "64.2%")

# ------------------------------------------------------------------ repair groups, permissions, time, cost
mf = {g["group"]: g for g in jl(os.path.join(RQ4, "mapfix_repairs", "results", "mapfix_repairs.jsonl"))}
ag = {g["group"]: g for g in jl(os.path.join(RQ3, "agent_repair_runs.jsonl"))}
assert set(mf) == set(ag) and len(mf) == 218
report("Sec 8.2 text, repair groups of sample F", len(mf), 218)
perm = sorted(k for k, g in mf.items() if g["permission_related"])
report("Sec 8.2 Second and table caption, permission-related groups", len(perm), 72)
print("== Table 7 'Permissions after Each Kind of Repair in 72 Groups of Sample F'")
PAPER_P = {"same": ("Unchanged", "48 (66.7%)", "52 (72.2%)"), "expanded": ("Expanded", "19 (26.4%)", "0 (0.0%)"),
           "narrowed": ("Narrowed", "3 (4.2%)", "11 (15.3%)"), "untouched": ("No field edited", "2 (2.8%)", "9 (12.5%)")}
for lab, (row, pa, pm) in PAPER_P.items():
    report(f"Table 7, row {row}, column Agent Repair", cell(sum(ag[k]["permission"] == lab for k in perm), len(perm)), pa)
    report(f"Table 7, row {row}, column MapFix", cell(sum(mf[k]["permission"] == lab for k in perm), len(perm)), pm)
pairs = [(ag[k]["scope_a"], ag[k]["scope_b"]) for k in perm] + [(mf[k]["scope_a"], mf[k]["scope_b"]) for k in perm]
report(f"Sec 8.2 Second, permission labels, Cohen's kappa ({len(pairs)} repairs: 72 agent repairs and 72 MapFix repairs)",
       f"{kappa(pairs):.2f}", "0.80")
report("Sec 8.2 Second, agent repair expands permissions in", pct(sum(ag[k]["permission"] == "expanded" for k in perm), len(perm)), "26.4%")
report("Sec 8.2 Second and Summary, MapFix repairs that expand permissions", sum(mf[k]["permission"] == "expanded" for k in perm), 0)

t = [float(g["time_s"]) for g in ag.values() if g["time_s"] is not None]
c = [float(g["cost_usd"]) for g in ag.values() if g["cost_usd"] is not None]
report(f"Sec 8.2 First and Summary, mean time of an agent repair in seconds ({len(t)} repairs with a recorded time)", f"{statistics.mean(t):.0f}", "190")
report(f"Sec 8.2 First and Summary, mean cost of an agent repair in US$ ({len(c)} repairs with a usage record)", f"{statistics.mean(c):.2f}", "0.55")
rt = json.load(open(os.path.join(RQ4, "mapfix_repairs", "results", "repair_time_paper_run.json")))
report(f"Sec 8.2 First and Summary, mean time of a MapFix repair in seconds (measurement of the paper, {rt['repairs_timed']} repairs: "
       f"{rt['mean_s']:.3f} s, max {rt['max_s']:.1f} s)", f"{rt['mean_s']:.1f}", "0.3")
rg = json.load(open(os.path.join(RQ4, "mapfix_repairs", "results", "repair_time.json")))
print(f"info     | the same timing repeated by regenerate_repairs.py: mean {rg['mean_s']:.3f} s, max {rg['max_s']:.1f} s "
      f"over {rg['repairs_timed']} repairs (machine-dependent; not compared)")
probe = [r["seconds"] for r in jl(os.path.join(RQ4, "mapfix_repairs", "results", "server_option_probing.jsonl")) if r["run"] == "held_out_run"]
med = statistics.median(probe) / 60
report(f"Sec 8.2 First, median time of starting a server with each of its options (held-out run, {len(probe)} servers: "
       f"{statistics.median(probe):.0f} s = {med:.1f} min), rounded to whole minutes", f"about {round(med)} minutes", "about 4 minutes")
report("Sec 8.2 Third, repair groups in which MapFix adds a server option to the MCP configuration file",
       sum(g["wrote_server_option"] for g in mf.values()), 67)
report("Sec 8.2 Third, agent repairs that add a server option", sum(str(g["wrote_server_option"]) == "True" for g in ag.values()), 0)

# ------------------------------------------------------------------ stale tools (per-tool labels of both kinds of repair)
at = jl(os.path.join(RQ3, "agent_repair_tools.jsonl"))
mt = jl(os.path.join(RQ4, "mapfix_repairs", "results", "mapfix_repair_tools.jsonl"))
assert sorted((r["group"], r["tool"]) for r in at) == sorted((r["group"], r["tool"]) for r in mt)
ok = lambda rows: sum(r["outcome"] == "correctly_modified" for r in rows)
report(f"Sec 8.2, per-tool labels of the MapFix repairs, Cohen's kappa ({len(mt):,} stale tools)",
       f"{kappa([(r['action_a'], r['action_b']) for r in mt]):.2f}", "0.99")
report("Sec 8.2, labels of what the report of MapFix states, Cohen's kappa at least 0.99",
       kappa([(r["told_a"], r["told_b"]) for r in mt]) >= 0.99, True)
report("Sec 8.2 text, stale tools", f"{len(mt):,}", "1,682")
dis_m = [r for r in mt if r["deletion_kind"] == "disabled_by_default"]
dis_a = [r for r in at if r["deletion_kind"] == "disabled_by_default"]
report("Sec 8.2 Third, disabled tools", f"{len(dis_m):,}", "1,197")
report("Sec 8.2 Third, disabled tools that MapFix correctly modifies", pct(ok(dis_m), len(dis_m)), "81.2%")
report("Sec 8.2 Third, disabled tools that agent repair correctly modifies", pct(ok(dis_a), len(dis_a)), "2.1%")

# ------------------------------------------------------------------ Sec 8.2, remaining numbers
dtools = [r for r in at if r["deletion_kind"] == "disabled_by_default"]
report("Sec 8.2 text, stale tools that are only disabled by default", f"{len(dtools):,}", "1,197")
report("Sec 8.2 text, of these from task-master-ai", f"{sum(r['server'] == 'npm:task-master-ai' for r in dtools):,}", "1,058")
other_m = [r for r in mt if r["deletion_kind"] != "disabled_by_default"]
other_a = [r for r in at if r["deletion_kind"] != "disabled_by_default"]
report("Sec 8.2 text, stale tools that are not only disabled by default", len(other_m), 485)
right = lambda rows: pct(sum(r["told"] == "accurate" for r in rows), len(rows))
report("Sec 8.2 text and Summary, correct statements in the report of MapFix, all stale tools", right(mt), "93.6%")
report("Sec 8.2 text, correct statements in the report of MapFix, the 485 stale tools", right(other_m), "81.0%")
report("Sec 8.2 text, correct statements in the final answers of the agents, all stale tools", right(at), "17.8%")
report("Sec 8.2 text, correct statements in the final answers of the agents, the 485 stale tools", right(other_a), "60.8%")
rest = [r for r in cases if r["server"] != "npm:task-master-ai"]
report("Sec 8.2 text, task cases without task-master-ai", len(rest), 189)
report("Sec 8.2 text, completed correctly without a repair, without task-master-ai", pct(done(rest, "no_repair"), len(rest)), "76.2%")
gain = lambda rows: done(rows, "mapfix") - done(rows, "no_repair")
report(f"Sec 8.2 text, most of the increase after MapFix comes from task-master-ai ({gain(cases) - gain(rest)} of {gain(cases)} task cases)",
       2 * (gain(cases) - gain(rest)) > gain(cases), True)
report("Sec 8.2 text, completed correctly after MapFix without task-master-ai", pct(done(rest, "mapfix"), len(rest)), "77.8%")
report("Sec 8.2 text, completed correctly after agent repair without task-master-ai", pct(done(rest, "agent_repair"), len(rest)), "81.0%")

# ------------------------------------------------------------------ Sec 8.2, Claude Code repairs with shell and web tools
SW = P("study", "rq4", "agent_repairs_shell_web", "results")
st = jl(os.path.join(SW, "shell_web_repair_tools.jsonl"))
sr = jl(os.path.join(SW, "shell_web_repair_runs.jsonl"))
done_runs = [r for r in sr if r["completed"]]
report("Sec 8.2 text, Claude Code repairs repeated", len(sr), 105)
report("Sec 8.2 text, of these, repairs that complete", len(done_runs), 104)
kap = min(kappa([(r["action_a"], r["action_b"]) for r in st]), kappa([(r["told_a"], r["told_b"]) for r in st]),
          kappa([(r["scope_a"], r["scope_b"]) for r in done_runs if r["permission_related"]]))
report("Sec 8.2 text, Cohen's kappa at least 0.72", f"{kap:.2f}" >= "0.72", True)
sd = [r for r in st if r["deletion_kind"] == "disabled_by_default"]
report("Sec 8.2 text, disabled tools in these groups", len(sd), 234)
report("Sec 8.2 text, disabled tools that Claude Code with shell and web tools correctly modifies", pct(ok(sd), len(sd)), "13.2%")
keys = {(r["group"], r["tool"]) for r in sd}
md = [r for r in mt if (r["group"], r["tool"]) in keys]
report("Sec 8.2 text, the same disabled tools that MapFix correctly modifies", pct(ok(md), len(md)), "43.2%")
pr = [r for r in done_runs if r["permission_related"]]
report("Sec 8.2 text, permission-related groups among these repairs", len(pr), 41)
report("Sec 8.2 text, of these, groups with expanded permissions", sum(r["scope_code"] in ("widened", "both") for r in pr), 6)
report("Sec 8.2 text, average cost of these repairs (US$)", f"{statistics.mean(r['cost_usd'] for r in done_runs):.2f}", "0.45")
report("Sec 8.2 text, final answers of Claude Code with shell and web tools correct for the disabled tools", right(sd), "74.8%")

print(f"\n{sum(results)} of {len(results)} values match, {len(results) - sum(results)} do not.")
