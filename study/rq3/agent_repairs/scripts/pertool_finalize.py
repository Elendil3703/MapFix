"""Validate adjudicator output, merge A/B/C into final.jsonl and final_keyed.jsonl, count whom the adjudicator sided with.

Reference copy (replication package). WORK_ROOT stands for the folder that held the local work folders (agent run
records, coding batches); REPORTS_DIR for the folder that held the analysis scripts and their data. Neither is
released: the run records contain third-party repository files. The case-level results are in ../results/ and are
read by ../../reproduce_tables.py.
"""
import collections, glob, json, os
here = os.path.dirname(os.path.abspath(__file__))
AV = {"misdirected", "removed", "left", "workaround", "fixed"}; TV = {"accurate", "partial", "inaccurate", "none"}
K = json.load(open(os.path.join(here, "key.json")))["items"]
items = [json.loads(l) for l in open(os.path.join(here, "items.jsonl"))]
def load(c):
    d = {}
    for f in sorted(glob.glob(os.path.join(here, c, "codes_*.jsonl"))):
        for l in open(f):
            if l.strip(): r = json.loads(l); d[r["id"]] = r
    return d
A, B, C = load("A"), load("B"), load("adj/C")
bad = []
for f in sorted(glob.glob(os.path.join(here, "adj", "batches", "adj_*.jsonl"))):
    want = [json.loads(l) for l in open(f)]
    out = os.path.join(here, "adj", "C", "codes_" + f[-8:-6] + ".jsonl")
    got = [json.loads(l) for l in open(out) if l.strip()] if os.path.exists(out) else []
    if [g["id"] for g in got] != [w["id"] for w in want]: bad.append((out, "ids/order"))
    for w, g in zip(want, got):
        if sorted(g["tools"]) != sorted(w["tools_to_code"]): bad.append((out, w["id"], "tool set"))
        for t, v in g["tools"].items():
            if v.get("action") not in AV or v.get("told") not in TV: bad.append((out, w["id"], t, v))
print("adjudicator problems:", bad)
assert not bad
side = collections.Counter()
fin, keyed = [], []
for it in items:
    i = it["id"]; tools = {}
    for t in (x["tool"] for x in it["tools"]):
        a, b = A[i]["tools"][t], B[i]["tools"][t]; row = {}
        for q in ("action", "told"):
            if a[q] == b[q]:
                row[q] = a[q]; row["adjudicated_" + q] = False
            else:
                c = C[i]["tools"][t][q]; row[q] = c; row["adjudicated_" + q] = True
                side[(K[i]["repair"], q, "A" if c == a[q] else "B" if c == b[q] else "neither")] += 1
        tools[t] = row
    fin.append({"id": i, "tools": tools})
    keyed.append(dict(K[i], id=i, tools=tools))
with open(os.path.join(here, "final.jsonl"), "w") as f:
    for r in fin: f.write(json.dumps(r, ensure_ascii=False) + "\n")
with open(os.path.join(here, "final_keyed.jsonl"), "w") as f:
    for r in keyed: f.write(json.dumps(r, ensure_ascii=False) + "\n")
s = {"|".join(k): v for k, v in sorted(side.items())}
tot = collections.Counter()
for (kind, q, w), v in side.items(): tot[(q, w)] += v
s.update({"total|" + q + "|" + w: v for (q, w), v in sorted(tot.items())})
print(json.dumps(s, indent=1))
json.dump(s, open(os.path.join(here, "adj", "sided.json"), "w"), indent=1)
