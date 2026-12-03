"""Agreement of the group-level repair codes (repair_codebook.md: coverage, scope, told), old and for the composite.

Original computations (reproduced first):
  agent repairs, 442 runs (rq3_original_agent/README.md, RQ3.2 sections): pairs = the old code
    (WORK/judging_repair/final_before_review_1103.jsonl) vs the blind review (WORK_ROOT/rq3-review-1103/repair/c_*.jsonl) for
    400 runs, + Copilot's 32 keep runs (judging_keep32 a_*/b_*) + Cursor's 10 keep runs (judging_keep10 A/B); plain and
    keep runs, all agents. Quoted: coverage 0.952, scope 0.786, told 0.575; 68 runs with a disagreement.
  method repairs (fate_table/eval_merge.py on WORK_ROOT/rq6-work/v6/judging): A_*/B_* (later files replace earlier ones by id)
    over every item of batch_*.jsonl (221 method_nocfg + 45 naive). Quoted: coverage 0.988, scope 0.941.
Composite (the condition now in use): the same pairs, with the pairs of the replaced repairs taken from the new judging:
  agent   the keep runs of the 17 with-config groups in the 72 (unified_1117/scope A/B and s54_A/s54_B) replace the
          pairs of the same group's no-config keep run; everything else as before
  method  the 18 re-judged method_nocfg items (v7_auto/judging A_1116/B_1116) replace their v6 pairs
Also the closest figure for each table: kappa over exactly the items that make up the 72-group table (both sides).
Writes kappa_scope_told.json.

Reference copy (replication package). WORK_ROOT stands for the folder that held the local work folders (agent run
records, coding batches); REPORTS_DIR for the folder that held the analysis scripts and their data. Neither is
released: the run records contain third-party repository files. The case-level results are in ../results/ and are
read by ../../reproduce_tables.py.
"""
import collections, glob, json, os, re

H = os.environ.get("WORK_ROOT", ".")
U = f"{H}/rq6-work/unified_1117"
W = {"claude": "rq3oa-work", "codex": "rq3cx-work", "cursor": "rq3cu-work", "copilot": "rq3cp-work", "opencode": "rq3oc-work"}
F = ("coverage", "scope", "told")
jl = lambda p: [json.loads(l) for l in open(p) if l.strip()]


def kappa(pairs):
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    ca, cb = collections.Counter(a for a, _ in pairs), collections.Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in ca) / n / n
    return {"kappa": round((po - pe) / (1 - pe), 3) if pe < 1 else 1.0, "n": n, "differ": sum(a != b for a, b in pairs)}


def kap(P):
    res = {f: kappa([(a[f], b[f]) for a, b in P.values()]) for f in F}
    res["runs_with_a_disagreement"] = sum(any(a[f] != b[f] for f in F) for a, b in P.values())
    return res


# ---- agent: 442 runs
old = {}
for a, w in W.items():
    for r in jl(f"{H}/{w}/judging_repair/final_before_review_1103.jsonl"):
        old[f"{a}:{r['id']}"] = r
rev = {}
for f in glob.glob(f"{H}/rq3-review-1103/repair/c_*.jsonl"):
    for r in jl(f):
        rev[r["id"]] = r
AG = {i: (old[i], rev[i]) for i in rev if i in old}                    # the 400 reviewed runs
for f in sorted(glob.glob(f"{H}/rq3cp-work/judging_keep32/a_*.jsonl")):
    b = f.replace("/a_", "/b_")
    B = {r["id"]: r for r in jl(b)}
    for r in jl(f):
        AG[f"copilot:{r['id']}"] = (r, B[r["id"]])
for n in ("aa", "ab"):
    B = {r["id"]: r for r in jl(f"{H}/rq3cu-work/judging_keep10/B/{n}.jsonl")}
    for r in jl(f"{H}/rq3cu-work/judging_keep10/A/{n}.jsonl"):
        AG[f"cursor:{r['id']}"] = (r, B[r["id"]])
res = {"agent_442": {"old": dict(kap(AG), runs=len(AG))}}
# composite: the keep run of each with-config group in the 72 takes its keepcfg pair
new = dict(AG)
repl = []
for tag in ("", "s54_"):
    A = {r["id"]: r for r in jl(f"{U}/scope/{tag}A_scope.jsonl")}
    B = {r["id"]: r for r in jl(f"{U}/scope/{tag}B_scope.jsonl")}
    for i in A:
        _, a, run = i.split(":", 2)
        k = f"{a}:{run}"
        assert k in new, k
        new[k] = (A[i], B[i])
        repl.append(k)
res["agent_442"]["composite"] = dict(kap(new), runs=len(new), replaced=len(repl))

# ---- method: v6/judging, eval_merge.py's way
def load(d, c):
    out = {}
    for f in sorted(glob.glob(os.path.join(d, f"{c}_*.jsonl"))):
        for r in jl(f):
            out[r["id"]] = r
    return out


V6 = f"{H}/rq6-work/v6/judging"
items = {}
for f in sorted(glob.glob(f"{V6}/batch_*.jsonl")):
    for r in jl(f):
        items[r["id"]] = r
A6, B6 = load(V6, "A"), load(V6, "B")
M = {i: (A6[i], B6[i]) for i in items if i in A6 and i in B6}
res["method_266"] = {"old": dict(kap(M), items=len(M))}
A7 = {r["id"]: r for r in jl(f"{H}/rq6-work/v7_auto/judging/A_1116.jsonl")}
B7 = {r["id"]: r for r in jl(f"{H}/rq6-work/v7_auto/judging/B_1116.jsonl")}
M2 = dict(M)
for i in A7:
    assert i in M2
    M2[i] = (A7[i], B7[i])
res["method_266"]["composite"] = dict(kap(M2), items=len(M2), replaced=len(A7))

# ---- closest figure: only the items that make up the 72-group table now
import sys
sys.path.insert(0, f"{H}/rq6-work/v7_auto/judging")
import perm_table as PT
cfg_groups = {(k.split(":")[0], k.split(":")[1].split("-")[0]) for k in repl}
T_agent = {}
for (a, g) in sorted(PT.PERM):
    k = f"{a}:{g}-repair_keep-new-r1"
    if (a, g) in cfg_groups:
        T_agent[k] = new[k]
    elif k in AG:
        T_agent[k] = AG[k]
T_method = {f"{a}:{g}-method_nocfg": M2[f"{a}:{g}-method_nocfg"] for (a, g) in sorted(PT.PERM) if f"{a}:{g}-method_nocfg" in M2}
res["table_72_items_only"] = {"agent": dict(kap(T_agent), items=len(T_agent), missing=len(PT.PERM) - len(T_agent)),
                              "method": dict(kap(T_method), items=len(T_method)),
                              "both": dict(kap({**{"a" + k: v for k, v in T_agent.items()}, **{"m" + k: v for k, v in T_method.items()}}))}
res["note"] = ("agent pairs are old code vs blind review for 400 runs and two coders for 42; the 72-table agent items without a "
               "pair are runs with no second code (not in the review or the two-coder passes)")
json.dump(res, open(f"{U}/kappa_scope_told.json", "w"), indent=1)
print(json.dumps(res, indent=1))
