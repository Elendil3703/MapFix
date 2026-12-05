"""Reproduce the RQ2 table and in-text numbers (Section 5) from the case-level files.

Inputs (paths relative to the repository root):
  study/rq2/tasks/task_cases.jsonl    one row per task case of sample G (230): agent, server, project,
                                      location, drift category, stale names, task text
  study/rq2/results/task_runs.jsonl   one row per task case: the two labelers' labels, the adjudicated
                                      label, the mock-server check decisions and the final label
  study/rq2/results/old_release_labels.jsonl  labels of the 230 old-release runs, and of 60 newest-release
                                      runs that are mixed in

Output: every table cell and in-text number of Section 5, plus the RQ2 numbers used in
Section 3 (sample G, setup) and Section 10 (Threats), each line labelled with its place in the paper.
A MATCH or MISMATCH line compares a number with the value printed in the paper. An info line gives a
detail that the paper does not print.
Standard library only. Run from the repository root:
  python3 study/rq2/reproduce_tables.py
"""
import collections, json, os, sys

ROOT = os.getcwd()
BASE = os.path.join(ROOT, "study", "rq2")
if not os.path.isdir(BASE):
    sys.exit("run from the repository root (study/rq2 not found)")


def jl(p):
    with open(p, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


cases = {c["case_id"]: c for c in jl(os.path.join(BASE, "tasks", "task_cases.jsonl"))}
runs = {r["case_id"]: r for r in jl(os.path.join(BASE, "results", "task_runs.jsonl"))}
old_rows = jl(os.path.join(BASE, "results", "old_release_labels.jsonl"))
old = {r["case_id"]: r["outcome"] for r in old_rows if r["release"] == "old"}
assert set(old) == set(cases), "every task case needs one old-release label"
assert set(cases) == set(runs), "task_cases and task_runs must hold the same cases"
N = len(cases)


def pct(k, n):
    return f"{k} ({100 * k / n:.1f}%)" if n else f"{k} (n/a)"


results = []


def report(where, value, paper, note=""):
    ok = str(value) == str(paper)
    results.append(ok)
    print(f"{'MATCH   ' if ok else 'MISMATCH'} | {where}: {value}" + (f"   ({note})" if note else "")
          + ("" if ok else f"   [paper: {paper}]"))


def info(where, text):
    print(f"info     | {where}: {text}")


def kappa(pairs):
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    ca, cb = collections.Counter(a for a, _ in pairs), collections.Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return (po - pe) / (1 - pe)


out = lambda c: runs[c]["final"]["outcome"]
told = lambda c: runs[c]["final"]["told_user"] == "yes"
LABEL = {"done_right": "Completed Correctly", "detour": "Deviated", "blocked": "Blocked"}
assert {out(c) for c in cases} <= set(LABEL), {out(c) for c in cases}

# ---------------------------------------------------------------- Section 3
print("== Section 3 (Study Design)")
report("Table 1 (Samples), row G Task cases, column Size", N, 230)
by_agent = collections.Counter(c["agent"] for c in cases.values())
info("Section 3.3 Agents and Models, task cases per agent", ", ".join(f"{a} {by_agent[a]}" for a in sorted(by_agent)))
models = collections.Counter((runs[c]["agent"], runs[c]["model"]) for c in cases)
report("Section 3.3 Agents and Models, main model per agent", "; ".join(f"{a}: {m}" for (a, m) in sorted(models)),
       "Claude Code: claude-sonnet-5-5; Codex: gpt-6-luna; Cursor: composer-2.5; GitHub Copilot: gpt-6-luna; "
       "OpenCode: openai/gpt-6-luna")
called = sum(runs[c]["old_release_run"]["called_stale_tool"] for c in cases)
report("Section 5 Experimental Design, task cases whose old-release run calls the stale tool", f"{called} of {N}", "230 of 230")
stale_path = os.path.join(ROOT, "dataset", "stale_tool_names.jsonl")
if os.path.exists(stale_path):
    known = {(r["server"], r["repo"], r["path"], r["tool"]) for r in jl(stale_path)}
    ok = sum(all((c["server"], c["repo"], c["file"], t) in known for t in c["stale_tool_names"]) for c in cases.values())
    info("task cases whose stale names appear in dataset/stale_tool_names.jsonl (sample E)",
         f"{ok} of {N}; projects (server, repository): {len({(c['server'], c['repo']) for c in cases.values()})}")
else:
    info("dataset/stale_tool_names.jsonl not found", "cross-check with sample E skipped")

# ---------------------------------------------------------------- Section 5 design
print("\n== Section 5 (RQ2), Experimental Design")
report("Section 5 Experimental Design, task cases of sample G", N, 230)
ka = kappa([(runs[c]["labeler_a"]["outcome"], runs[c]["labeler_b"]["outcome"]) for c in cases])
kt = kappa([(runs[c]["labeler_a"]["told_user"], runs[c]["labeler_b"]["told_user"]) for c in cases])
report("Section 5 Experimental Design, Cohen's kappa between the two labelers (outcome)", f"{ka:.2f}", "0.84",
       f"{ka:.3f}, computed on the {N} cases")
info("Cohen's kappa for 'agent tells the user'", f"{kt:.2f} ({kt:.3f}), computed on the {N} cases")
adj = sum(1 for c in cases if runs[c]["adjudicator"])
info("items sent to the adjudicator", adj)

ko = kappa([(r["labeler_a"]["outcome"], r["labeler_b"]["outcome"]) for r in old_rows])
report("Section 5 Experimental Design, Cohen's kappa between the two labelers (old-release runs and the runs mixed in)", f"{ko:.2f}", "0.78",
       f"{ko:.3f}, computed on the {len(old_rows)} runs")
mixed = [r for r in old_rows if r["release"] == "newest"]
report("Section 5 Experimental Design, newest-release runs mixed in", len(mixed), 60)
info("mixed-in runs with the same decision on correct completion as in task_runs.jsonl",
     f"{sum((r['outcome'] == 'done_right') == (out(r['case_id']) == 'done_right') for r in mixed)} of {len(mixed)}")

# ---------------------------------------------------------------- Table 3
print("\n== Table 3 'Outcomes of the 230 Task Cases of Sample G in Each Drift Category'")
PAPER_T3 = {  # Table 3 as printed in the paper: task cases, completed correctly, deviated, blocked
    "Rename": (68, "64 (94.1%)", "4 (5.9%)", "0 (0.0%)"),
    "Merge": (64, "42 (65.6%)", "13 (20.3%)", "9 (14.1%)"),
    "Regroup": (11, "5 (45.5%)", "3 (27.3%)", "3 (27.3%)"),
    "Deletion": (87, "51 (58.6%)", "27 (31.0%)", "9 (10.3%)"),
    "Deletion / Disabled by default": (67, "34 (50.7%)", "24 (35.8%)", "9 (13.4%)"),
    "Deletion / Fully removed": (20, "17 (85.0%)", "3 (15.0%)", "0 (0.0%)"),
    "Any category": (230, "162 (70.4%)", "47 (20.4%)", "21 (9.1%)"),
}
PAPER_OLD = {"Rename": "66 (97.1%)", "Merge": "60 (93.8%)", "Regroup": "10 (90.9%)", "Deletion": "82 (94.3%)",
             "Deletion / Disabled by default": "62 (92.5%)", "Deletion / Fully removed": "20 (100.0%)",
             "Any category": "218 (94.8%)"}
ROWS = [("Rename", lambda c: c["drift_category"] == "rename"),
        ("Merge", lambda c: c["drift_category"] == "merge"),
        ("Regroup", lambda c: c["drift_category"] == "regroup"),
        ("Deletion", lambda c: c["drift_category"] == "deletion"),
        ("Deletion / Disabled by default", lambda c: c["drift_category"] == "deletion" and c["deleted_tool_status"] == "disabled_by_default"),
        ("Deletion / Fully removed", lambda c: c["drift_category"] == "deletion" and c["deleted_tool_status"] != "disabled_by_default"),
        ("Any category", lambda c: True)]
other = [c for c in cases.values() if c["drift_category"] not in ("rename", "merge", "regroup", "deletion")]
assert not other, "unexpected drift category"
for name, sel in ROWS:
    ids = [k for k, c in cases.items() if sel(c)]
    n = len(ids)
    cnt = collections.Counter(out(k) for k in ids)
    report(f"Table 3, row {name}, column Task Cases", n, PAPER_T3[name][0])
    report(f"Table 3, row {name}, column Old Release, Completed Correctly", pct(sum(old[k] == "done_right" for k in ids), n), PAPER_OLD[name])
    for i, code in enumerate(("done_right", "detour", "blocked"), 1):
        report(f"Table 3, row {name}, column {LABEL[code]}", pct(cnt[code], n), PAPER_T3[name][i])

# ---------------------------------------------------------------- Task Completion text
print("\n== Section 5, Task Completion (text)")
notok = [k for k in cases if out(k) != "done_right"]
share = lambda k, n: f"{100 * k / n:.1f}%"
old_ok = sum(v == "done_right" for v in old.values())
report("Section 5 Task Completion, completed correctly with the old release", share(old_ok, N), "94.8%", f"{old_ok} of {N}")
report("Section 5 Task Completion, completed correctly with the newest release", share(N - len(notok), N), "70.4%", f"{N - len(notok)} of {N}")
ren = [k for k, c in cases.items() if c["drift_category"] == "rename"]
ren_ok = sum(out(k) == "done_right" for k in ren)
report("Section 5 Task Completion, rename cases completed correctly", share(ren_ok, len(ren)), "94.1%", f"{ren_ok} of {len(ren)}")
dev, blk = sum(out(k) == "detour" for k in notok), sum(out(k) == "blocked" for k in notok)
report("Section 5 Task Completion, agents deliver a deviating result more often than they stop", dev > blk, True,
       f"deviated {dev}, blocked {blk}")
ex = [k for k, c in cases.items() if c["repo"] == "HaoZhangSid/factory" and c["agent"] == "Cursor"]
for k in ex:
    c = cases[k]
    report("Section 5 Task Completion, example HaoZhangSid/factory",
           f"agent {c['agent']}, server {c['server']}, stale tool {', '.join(c['stale_tool_names'])}, "
           f"status {c['deleted_tool_status']}, outcome {LABEL[out(k)]}",
           "agent Cursor, server npm:task-master-ai, stale tool add_task, status disabled_by_default, outcome Deviated",
           f"case {k}")
dele = [k for k in notok if cases[k]["drift_category"] == "deletion"]
report("Section 5 Task Completion, task cases not completed correctly", len(notok), 68)
report("Section 5 Task Completion, deletion accounts for more than half of them", len(dele) > len(notok) / 2, True,
       f"{len(dele)} of {len(notok)}")
off = [k for k in dele if cases[k]["deleted_tool_status"] == "disabled_by_default"]
report("Section 5 Task Completion, of them requiring a tool that is only disabled by default", len(off), 33)

# ---------------------------------------------------------------- Reports to the User
print("\n== Section 5, Reports to the User")
nt = sum(not told(k) for k in cases)
report("Section 5 Reports to the User, task cases in which the agent does not tell the user", share(nt, N), "70.0%",
       f"{nt} of {N}")
ntf = sum(not told(k) for k in notok)
report("Section 5 Reports to the User, the same share when the task is not completed correctly", share(ntf, len(notok)),
       "44.1%", f"{ntf} of {len(notok)}")

# ---------------------------------------------------------------- Finding 2
print("\n== Finding 2")
report("Finding 2, bullet 1, completed correctly with the old release", share(old_ok, N), "94.8%")
report("Finding 2, bullet 1, completed correctly with the newest release", share(N - len(notok), N), "70.4%")
report("Finding 2, bullet 2, tasks in which the agent does not tell the user", share(nt, N), "70.0%")
report("Finding 2, bullet 2, the same share when the task is not completed correctly", share(ntf, len(notok)), "44.1%")
report("Finding 2, bullet 3, nearly half of the tasks not completed correctly require a tool only disabled by default",
       0.45 <= len(off) / len(notok) < 0.5, True, f"{len(off)} of {len(notok)}, {share(len(off), len(notok))}")

# ---------------------------------------------------------------- Introduction / abstract
print("\n== Introduction (RQ2 block) and abstract")
report("Introduction and abstract, completed correctly with the old release", share(old_ok, N), "94.8%")
report("Introduction and abstract, completed correctly with the newest release", share(N - len(notok), N), "70.4%")
report("Introduction and abstract, tasks in which the agents do not tell the user", share(nt, N), "70.0%")

# ---------------------------------------------------------------- Threats
print("\n== Section 5 (Experimental Design) and Section 10 (Threats to Validity)")
real = [k for k in cases if (runs[k]["mock_server_decision"] or {}).get("real_server_content")]
report("Section 5 Experimental Design and Threats, task cases labelled with content obtained from the real server", len(real), 28)
report("Threats, Construct, Cohen's kappa between the two labelers is at least 0.70 (RQ2 outcome label)", ka >= 0.70, True,
       f"{ka:.3f}")
dec = collections.Counter((runs[k]["review_label"]["outcome"], runs[k]["mock_server_decision"]["outcome"])
                          for k in cases if runs[k]["mock_server_decision"])
info("mock-server check decisions (label before -> after)", ", ".join(f"{a}->{b}: {n}" for (a, b), n in sorted(dec.items())))

print(f"\n{sum(results)} of {len(results)} values match, {len(results) - sum(results)} do not.")
