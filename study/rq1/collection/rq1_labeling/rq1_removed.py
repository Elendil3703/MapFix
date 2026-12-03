"""Paper Section 4.1.2 (drift categories), preparation: where did each removed tool go?
The automatic matches are only hints shown to the labelers; the drift categories come from rq1_finalize.py.

For every comparable version pair (version_pairs.jsonl) with removed tools,
compare each removed tool with each tool added in the same pair:
  name    token overlap of the two names (split on _ - . and camelCase)
  desc    word overlap of the two descriptions
  params  overlap of the inputSchema property names
A removed tool r "goes to" an added tool a when their similarity is at
least MATCH (sim = max(desc, mean(name, params)); see sim()). Then:
  rename         r and a only match each other; "rename_params" if the
                 property names or required set differ
  merge          several removed tools go to the same added tool
  split          one removed tool goes to several added tools
  deleted        no added tool matches
Each removed tool also records whether its name comes back later on the
main line (restored_in).

Writes rq1_removed.jsonl (one row per removed tool, with its matches and
scores, for manual checking). Usage: python3 rq1_removed.py DATA_DIR
"""
import collections, json, os, re, sys

data = sys.argv[1]
MATCH = 0.5


def slug(sid):
    return re.sub(r"[^\w.-]+", "_", sid)


def words(text):
    return set(re.findall(r"[a-z0-9]+", (text or "").lower())) - STOP


STOP = {"the", "a", "an", "of", "to", "and", "or", "in", "for", "with", "on", "by", "is", "this", "that", "from",
        "be", "as", "it", "at", "use", "used", "can", "will", "if", "are", "you", "your"}


def name_tokens(n):
    n = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", n)
    return set(t for t in re.split(r"[_\-.\s/]+", n.lower()) if t)


def jac(a, b):
    return len(a & b) / len(a | b) if a | b else 0.0


def props(t):
    s = t.get("inputSchema") or {}
    return set(s.get("properties") or {}), set(s.get("required") or [])


def sim(r, a):
    n = jac(name_tokens(r["name"]), name_tokens(a["name"]))
    d = jac(words(r.get("description")), words(a.get("description")))
    (pr, _), (pa, _) = props(r), props(a)
    p = jac(pr, pa) if pr or pa else 1.0
    return {"name": round(n, 2), "desc": round(d, 2), "params": round(p, 2), "sim": round(max(d, (n + p) / 2), 2)}


tools = {}
for p in os.listdir(os.path.join(data, "tools")):
    if not p.endswith(".jsonl"):
        continue
    best = {}
    for line in open(os.path.join(data, "tools", p)):
        r = json.loads(line)
        if r["status"] == "ok" or r["version"] not in best:
            best[r["version"]] = r
    tools[p[:-6]] = {v: {t["name"]: t for t in r.get("tools") or []} for v, r in best.items() if r["status"] == "ok"}

pairs = [json.loads(l) for l in open(os.path.join(data, "version_pairs.jsonl"))]
line_of = collections.defaultdict(list)  # main-line versions in order, per server
for p in pairs:
    if not line_of[p["server"]]:
        line_of[p["server"]].append(p["from"])
    line_of[p["server"]].append(p["to"])

out = []
for p in pairs:
    if not p["comparable"]:
        continue
    T = tools[slug(p["server"])]
    A, B = T[p["from"]], T[p["to"]]
    removed, added = sorted(set(A) - set(B)), sorted(set(B) - set(A))
    if not removed:
        continue
    scores = {(r, a): sim(A[r], B[a]) for r in removed for a in added}
    goes = {r: [a for a in added if scores[(r, a)]["sim"] >= MATCH] for r in removed}
    takers = collections.defaultdict(list)
    for r, targets in goes.items():
        for a in targets:
            takers[a].append(r)
    later = line_of[p["server"]][line_of[p["server"]].index(p["to"]) + 1:]
    for r in removed:
        targets = goes[r]
        if not targets:
            kind = "deleted"
        elif len(targets) > 1:
            kind = "split"
        elif len(takers[targets[0]]) > 1:
            kind = "merge"
        else:
            a = targets[0]
            kind = "rename" if props(A[r]) == props(B[a]) else "rename_params"
        top = sorted(added, key=lambda a: -scores[(r, a)]["sim"])[:3]
        out.append({"server": p["server"], "from": p["from"], "to": p["to"], "to_date": p["to_date"], "tool": r,
                    "kind": kind, "targets": targets, "co_removed": len(takers[targets[0]]) if len(targets) == 1 else None,
                    "restored_in": next((v for v in later if r in T[v]), None),
                    "top": [[a, scores[(r, a)]] for a in top]})

with open(os.path.join(data, "rq1_removed.jsonl"), "w") as f:
    for row in out:
        f.write(json.dumps(row) + "\n")
c = collections.Counter(r["kind"] for r in out)
print(len(out), "removed tools in", len({(r["server"], r["to"]) for r in out}), "pairs:", dict(c.most_common()))
print("restored later:", sum(bool(r["restored_in"]) for r in out))
