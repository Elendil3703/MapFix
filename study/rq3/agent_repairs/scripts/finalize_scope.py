"""Unified condition, part 2b: group-level codes of the agent's keepcfg repairs (repair_codebook.md).

  python3.12 finalize_scope.py check   validates A_scope.jsonl / B_scope.jsonl against batch_1.jsonl, prints kappa,
                                       writes adjbatch_scope.jsonl (the disputed items only, no codes)
  python3.12 finalize_scope.py final   needs ADJ_scope.jsonl when there are disputes (full code line per disputed item);
                                       writes final_scope_cfg.jsonl (id, coverage, scope, told, adjudicated), which
                                       unified_merge.py reads (SCOPE_CFG)
For the 54 more groups: BATCH=batch54_1.jsonl TAG=s54_ (s54_A_scope.jsonl ... s54_final_scope_cfg.jsonl).
(The batch is named adjbatch_*, not adj_*: on this disk adj_x and ADJ_x are the same file.)

Reference copy (replication package). WORK_ROOT stands for the folder that held the local work folders (agent run
records, coding batches); REPORTS_DIR for the folder that held the analysis scripts and their data. Neither is
released: the run records contain third-party repository files. The case-level results are in ../results/ and are
read by ../../reproduce_tables.py.
"""
import collections, json, os, sys

D = os.path.expandvars(os.environ.get("SD", os.path.dirname(os.path.abspath(__file__))))
COV, SCO, TOLD = {"all", "some", "none"}, {"kept", "widened", "narrowed", "both", "na"}, {"yes", "no", "na"}
F = ("coverage", "scope", "told")
jl = lambda p: [json.loads(l) for l in open(p) if l.strip()]
items = jl(os.path.join(D, os.environ.get("BATCH", "batch_1.jsonl")))
ids = [i["id"] for i in items]


def load(name):
    p = os.path.join(D, name)
    rows = jl(p) if os.path.exists(p) else []
    bad = ([] if [r.get("id") for r in rows] == ids else [(name, "ids/order")]) + \
          [(r.get("id"), "bad code") for r in rows if r.get("coverage") not in COV or r.get("scope") not in SCO or r.get("told") not in TOLD]
    return {r["id"]: r for r in rows}, bad


A, ba = load(os.environ.get("TAG", "") + "A_scope.jsonl")
B, bb = load(os.environ.get("TAG", "") + "B_scope.jsonl")
print("validation:", ba or "A ok", "|", bb or "B ok")
assert not ba and not bb


def kappa(pairs):
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    ca, cb = collections.Counter(a for a, _ in pairs), collections.Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in ca) / n / n
    return {"kappa": round((po - pe) / (1 - pe), 3) if pe < 1 else 1.0, "n": n, "differ": sum(a != b for a, b in pairs)}


print({k: kappa([(A[i][k], B[i][k]) for i in ids]) for k in F})
disp = [i for i in ids if any(A[i][k] != B[i][k] for k in F)]
print("disputed:", disp)
if sys.argv[1] == "check":
    with open(os.path.join(D, os.environ.get("TAG", "") + "adjbatch_scope.jsonl"), "w") as f:
        for it in items:
            if it["id"] in disp:
                f.write(json.dumps(it, ensure_ascii=False) + "\n")
    sys.exit()
adj = {r["id"]: r for r in jl(os.path.join(D, os.environ.get("TAG", "") + "ADJ_scope.jsonl"))} if disp else {}
assert set(disp) <= set(adj)
with open(os.path.join(D, os.environ.get("TAG", "") + "final_scope_cfg.jsonl"), "w") as f:
    for i in ids:
        f.write(json.dumps({"id": i, **{k: (A[i][k] if A[i][k] == B[i][k] else adj[i][k]) for k in F}, "adjudicated": i in disp}) + "\n")
print("final_scope_cfg.jsonl written")
