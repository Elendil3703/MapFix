"""Task-need check: compare the two coders, write the disagreements for the adjudicator, or (with ADJ) the final codes.
kappa is Cohen's, over tools for fate and job_needed, over tasks for the per-task answer.
Usage: python3 task_need_merge.py WORK_DIR [ADJ_JSONL]
Writes WORK_DIR/disputes.jsonl, or data/task_need_final.json when ADJ_JSONL is given (or nothing is disputed).
"""
import collections, glob, json, os, sys
work = sys.argv[1]
here = os.path.dirname(os.path.abspath(__file__))
items = {}
for f in sorted(glob.glob(os.path.join(work, "items_*.jsonl"))):
    for r in map(json.loads, open(f)):
        items[r["item"]] = r
def load(c):
    d = {}
    for f in glob.glob(os.path.join(work, f"{c}_*.jsonl")):
        for l in open(f):
            if l.strip():
                r = json.loads(l)
                d[r["item"]] = r
    return d
A, B = load("A"), load("B")
assert set(A) == set(B) == set(items), (len(A), len(B), len(items))
def kappa(pairs):
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    ca, cb = collections.Counter(a for a, _ in pairs), collections.Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in ca) / n / n
    return round((po - pe) / (1 - pe), 3) if pe < 1 else 1.0, sum(a != b for a, b in pairs), n
tp = [(A[i]["tasks"][t], B[i]["tasks"][t]) for i in items for t in items[i]["tasks"]]
print("fate", kappa([(A[i]["fate"], B[i]["fate"]) for i in items]))
print("job_needed", kappa([(A[i]["job_needed"], B[i]["job_needed"]) for i in items]))
print("task", kappa(tp))
disp = [i for i in sorted(items) if A[i]["fate"] != B[i]["fate"] or A[i]["job_needed"] != B[i]["job_needed"] or A[i]["tasks"] != B[i]["tasks"]]
print("disputed items", len(disp))
if len(sys.argv) < 3 and disp:
    import random
    rng = random.Random(6)
    with open(os.path.join(work, "disputes.jsonl"), "w") as f:
        for i in disp:
            x, y = (A[i], B[i]) if rng.random() < .5 else (B[i], A[i])  # the adjudicator does not know who is who
            strip = lambda r: {k: r[k] for k in ("fate", "how", "job_needed", "tasks", "evidence")}
            f.write(json.dumps({**items[i], "coder_1": strip(x), "coder_2": strip(y)}, ensure_ascii=False) + "\n")
    sys.exit()
adj = {json.loads(l)["item"]: json.loads(l) for l in open(sys.argv[2]) if l.strip()} if len(sys.argv) > 2 else {}
assert set(adj) == set(disp), set(disp) ^ set(adj)
final = []
for i in sorted(items):
    r = adj.get(i, A[i])
    final.append({"item": i, "server": items[i]["server"], "tool": items[i]["tool"], "fate": r["fate"], "how": r.get("how", ""),
                  "job_needed": r["job_needed"], "tasks": r["tasks"], "adjudicated": i in adj, "evidence": r.get("evidence", "")})
json.dump(final, open(os.path.join(here, "data", "task_need_final.json"), "w"), ensure_ascii=False, indent=1)
C = collections.Counter
print("final fate", C(r["fate"] for r in final), "job_needed", C(r["job_needed"] for r in final), "tasks", C(v for r in final for v in r["tasks"].values()))
