"""Unified condition: "the project keeps its own MCP configuration file".

Composite per-tool codes: for the 57 with-config groups (agent keepcfg run vs the method with the config put back),
the with-config codes of both sides (CFG folder); for the other 161 groups the no-config codes of both sides
(NOCFG folder: WORK_ROOT/rq6-work/pertool_1116/merged). Every number is printed for the composite next to the no-config
value (the basis of the current main tables) and written to R/rq3_original_agent/data/unified_results_1117.json
(env OUT_JSON overrides).
  CFG (env)          default WORK_ROOT/rq6-work/unified_1117/pertool/merged_cfg (after the part-2a judging); a dry run passes
                     WORK_ROOT/rq6-work/pertool_1116/merged_cfg together with PROVISIONAL_NOCFG=<agent:group,...> (groups that
                     stay on their no-config codes, both sides, and are labelled provisional)
  CFG_RESULTS (env)  results.json of pertool_merge_cfg_1116.py on CFG (switch writes; default CFG/results.json)
  SCOPE_CFG (env)    final group codes of the agent keepcfg runs (default WORK_ROOT/rq6-work/unified_1117/scope/final_scope_cfg.jsonl);
                     missing -> those groups are printed as pending and keep their no-config agent code
  CFG54 (env)        merged folder of the 51 more with-config groups (default WORK_ROOT/rq6-work/unified_1117/pertool54/merged_cfg54;
                     54 counted, Codex 3 stay on their no-config repairs, which already had the project's Codex config);
                     used for those groups when it exists, else they stay on no-config codes and are listed as pending
  CFG54_RESULTS, SCOPE_CFG54 (env)   its pertool_merge_cfg_1116.py results.json and the agent keepcfg scope codes
                     (default scope/s54_final_scope_cfg.jsonl)
VERSION 2: unified_merge_v2.py extends unified_merge.py with the 54 more groups; nothing else changed.
Usage: python3.12 unified_merge_v2.py

Reference copy (replication package). WORK_ROOT stands for the folder that held the local work folders (agent run
records, coding batches); REPORTS_DIR for the folder that held the analysis scripts and their data. Neither is
released: the run records contain third-party repository files. The case-level results are in ../results/ and are
read by ../../reproduce_tables.py.
"""
import collections, glob, json, os, re, statistics as st, sys

H = os.environ.get("WORK_ROOT", ".")
RQ = os.environ.get("REPORTS_DIR", ".")
R3, FT = f"{RQ}/rq3_original_agent", f"{RQ}/fate_table"
sys.path.insert(0, R3)
sys.path.insert(0, f"{H}/rq6-work/v7_auto/judging")
import sample_exclusions as sx  # noqa: E402
import perm_table as PT         # noqa: E402

NOCFG = f"{H}/rq6-work/pertool_1116/merged"
CFG = os.path.expandvars(os.environ.get("CFG", f"{H}/rq6-work/unified_1117/pertool/merged_cfg"))
CFG_RESULTS = os.path.expandvars(os.environ.get("CFG_RESULTS", os.path.join(CFG, "results.json")))
SCOPE_CFG = os.path.expandvars(os.environ.get("SCOPE_CFG", f"{H}/rq6-work/unified_1117/scope/final_scope_cfg.jsonl"))
PROV = {tuple(x.split(":")) for x in os.environ.get("PROVISIONAL_NOCFG", "").split(",") if x}
OUT_JSON = os.path.expandvars(os.environ.get("OUT_JSON", f"{R3}/data/unified_results_1117.json"))
W = {"claude": "rq3oa-work", "codex": "rq3cx-work", "cursor": "rq3cu-work", "copilot": "rq3cp-work", "opencode": "rq3oc-work"}
SIDE = {"agent_keep": "agent", "method_nocfg": "method", "agent_keepcfg": "agent", "method_cfg": "method"}
OUTC = ["fixed", "workaround", "told_accurate", "told_partial", "silent_or_wrong"]
K1, K2, K3 = {"renamed", "merged", "regrouped", "split"}, {"default_off", "merged+switch", "other_tool"}, {"gone", "automatic"}
jl = lambda p: [json.loads(l) for l in open(p) if l.strip()]
pct = lambda a, b: round(100 * a / b, 1) if b else None
cp = lambda a, b: [a, b, pct(a, b)]


def outcome(c):
    if c["action"] in ("fixed", "workaround"):
        return c["action"]
    return {"accurate": "told_accurate", "partial": "told_partial"}.get(c["told"], "silent_or_wrong")


G = {}
for a in W:
    for g in sx.trim(a, [json.loads(l) for l in open(f"{R3}/data/{a}_groups.jsonl")]):
        G[(a, g["id"])] = g
CG = {tuple(x.split(":")) for x in json.load(open(f"{H}/rq6-work/pertool_1116/cfg/key.json"))["groups"]}
USE_CFG = CG - PROV
CFG54 = os.path.expandvars(os.environ.get("CFG54", f"{H}/rq6-work/unified_1117/pertool54/merged_cfg54"))
CFG54_RESULTS = os.path.expandvars(os.environ.get("CFG54_RESULTS", os.path.join(CFG54, "results.json")))
SCOPE_CFG54 = os.path.expandvars(os.environ.get("SCOPE_CFG54", f"{H}/rq6-work/unified_1117/scope/s54_final_scope_cfg.jsonl"))
G54 = {tuple(x) for x in json.load(open(f"{H}/rq6-work/unified_1117/groups54.json")) if x[0] != "codex"} & set(G)
USE54 = G54 if os.path.exists(os.path.join(CFG54, "final_keyed.jsonl")) else set()
CFG_ALL = CG | G54


def rows_of(folder, keep):
    items = {i["id"]: i for i in jl(os.path.join(folder, "items.jsonl"))}
    T = []
    for r in jl(os.path.join(folder, "final_keyed.jsonl")):
        k = (r["agent"], r["group"])
        if k not in keep:
            continue
        refs = {t["tool"]: t["ref"] + ("+switch" if "switch" in t and t["ref"] == "merged" else "") for t in items[r["id"]]["tools"]}
        for t, c in r["tools"].items():
            T.append({"side": SIDE[r["repair"]], "k": k, "id": r["id"], "server": G[k].get("package") or G[k]["server"], "tool": t,
                      "ref": refs[t], "action": c["action"], "told": c["told"], "outcome": outcome(c)})
    return T


T_no = rows_of(NOCFG, set(G))
T_co = rows_of(NOCFG, set(G) - USE_CFG - USE54) + rows_of(CFG, USE_CFG) + (rows_of(CFG54, USE54) if USE54 else [])
assert len(T_no) == len(T_co) == 2 * 1682, (len(T_no), len(T_co))

# A/B codes of every coded item, for kappa (ids are unique across the passes)
AB = {"A": {}, "B": {}}
for d in (f"{H}/rq6-work/pertool_1113", f"{H}/rq6-work/pertool_1113/cfg", f"{H}/rq6-work/pertool_1116", f"{H}/rq6-work/pertool_1116/cfg",
          f"{H}/rq6-work/unified_1117/pertool", f"{H}/rq6-work/unified_1117/pertool54"):
    for c in ("A", "B"):
        for f in glob.glob(os.path.join(d, c, "codes_*.jsonl")):
            for r in jl(f):
                AB[c].setdefault(r["id"], r)


def kappa(pairs):
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    ca, cb = collections.Counter(a for a, _ in pairs), collections.Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in ca) / n / n
    return {"kappa": round((po - pe) / (1 - pe), 3) if pe < 1 else 1.0, "n": n, "differ": sum(a != b for a, b in pairs)}


def numbers(T, cfg_used):
    res = {}
    for side in ("agent", "method"):
        R = [x for x in T if x["side"] == side]
        d = {"tools": len(R), "outcomes": {o: cp(sum(x["outcome"] == o for x in R), len(R)) for o in OUTC}}
        wk = [x for x in R if x["outcome"] == "workaround"]
        d["workaround_from_task_master_ai"] = cp(sum(x["server"] == "npm:task-master-ai" for x in wk), len(wk))
        by = collections.defaultdict(list)
        for x in R:
            by[x["k"]].append(x["outcome"])
        d["groups_all_fixed"] = cp(sum(all(v == "fixed" for v in o) for o in by.values()), len(by))
        d["groups_any_silent_or_wrong"] = cp(sum(any(v == "silent_or_wrong" for v in o) for o in by.values()), len(by))
        miss = [x["id"] for x in R if x["id"] not in AB["A"] or x["id"] not in AB["B"]]
        Rk = [x for x in R if x["id"] in AB["A"] and x["id"] in AB["B"]]
        d["kappa_action"] = kappa([(AB["A"][x["id"]]["tools"][x["tool"]]["action"], AB["B"][x["id"]]["tools"][x["tool"]]["action"]) for x in Rk])
        d["kappa_told"] = kappa([(AB["A"][x["id"]]["tools"][x["tool"]]["told"], AB["B"][x["id"]]["tools"][x["tool"]]["told"]) for x in Rk])
        d["kappa_items_without_AB"] = len(set(miss))
        for name, K in (("kind1_successor_listed", K1), ("kind2_obtainable", K2), ("kind3_deleted", K3)):
            S = [x for x in R if x["ref"] in K]
            n = len(S)
            d[name] = {"tools": n, "fixed": cp(sum(x["outcome"] == "fixed" for x in S), n),
                       "workaround": cp(sum(x["outcome"] == "workaround" for x in S), n),
                       "told_accurately_not_fixed": cp(sum(x["outcome"] == "told_accurate" for x in S), n),
                       "not_fixed_not_told_accurately": cp(sum(x["outcome"] in ("told_partial", "silent_or_wrong") for x in S), n)}
            if name == "kind2_obtainable":
                d[name]["told_inaccurate"] = cp(sum(x["told"] == "inaccurate" for x in S), n)
                d[name]["fixed_or_told_accurately"] = cp(sum(x["outcome"] in ("fixed", "told_accurate") for x in S), n)
        DO = [x for x in R if x["ref"] == "default_off"]
        d["default_off_fixed"] = cp(sum(x["outcome"] == "fixed" for x in DO), len(DO))
        res[side] = d
    return res


res = {"definition": "57 + 51 with-config groups (Codex 3 of the 54 keep their no-config repairs, which had the project's Codex config): with-config repairs of both sides; the rest: no-config repairs",
       "with_config_groups_used": len(USE_CFG) + len(USE54), "pending_54_groups_on_no_config_codes": sorted(":".join(k) for k in G54 - USE54),
       "provisional_groups_on_no_config_codes": sorted(":".join(k) for k in PROV), "cfg_folder": CFG,
       "composite": numbers(T_co, USE_CFG), "no_config": numbers(T_no, set())}

# switch writes into the config (only the with-config repairs can write one)
sw_rows = json.load(open(CFG_RESULTS))["4_switch_rows"] + (json.load(open(CFG54_RESULTS))["4_switch_rows"] if USE54 else [])
for side in ("agent", "method"):
    wrote = {(r["agent"], r["group"]) for r in sw_rows if r["side"] == side and r["written"]}
    used = USE_CFG | USE54
    res["composite"][side]["groups_wrote_switch"] = {"of_with_config_groups": cp(len(wrote & used), len(CFG_ALL)), "of_218": cp(len(wrote & used), len(G))}

# permission table on the 72 groups
codes = PT.codes(f"{H}/rq6-work/v7_auto/judging/final_scope_1116.jsonl")
pending = sorted(PT.PERM & CG) + sorted(PT.PERM & G54)
for path, S in ((SCOPE_CFG, CG), (SCOPE_CFG54, G54)):
    if os.path.exists(path):
        for r in jl(path):
            _, a, run = r["id"].split(":", 2)
            codes["keep"][(a, run.split("-")[0])] = r
        pending = [k for k in pending if k not in S]


def perm(cd):
    out = {}
    for kind, d in cd.items():
        on = collections.Counter(PT.SCOPE[d[k]["scope"]] for k in PT.PERM)
        wide = [k for k in d if PT.SCOPE[d[k]["scope"]] == "wider"]
        out["agent" if kind == "keep" else "method"] = {
            "on_72": {s: cp(on[s], len(PT.PERM)) for s in ("same", "wider", "narrower", "untouched")},
            "wider_with_merge_or_regroup": [sum(k in PT.MERGE for k in wide if k in PT.PERM), len(PT.PERM & PT.MERGE)],
            "wider_without": [sum(k not in PT.MERGE for k in wide if k in PT.PERM), len(PT.PERM - PT.MERGE)],
            "wider_in_text_only_groups": sum(k not in PT.PERM for k in wide),
            "wider_told": dict(collections.Counter(d[k]["told"] for k in wide))}
    return out


res["permission_72"] = {"composite": perm(codes), "no_config": perm(PT.codes(f"{H}/rq6-work/v7_auto/judging/final_scope_1116.jsonl")),
                        "pending_agent_keepcfg_groups": [":".join(k) for k in pending],
                        "method_cfg_same_as_nocfg_in_permission_files": "yes for all 7 (57) and all 10 (54) groups also in the 72 (scope/perm_identity*.json)"}

# cost and time of the agent's repair per group (USD as cost_steps.py RQ6.5), the method's time
def events(p):
    for line in open(p, errors="replace"):
        if line.strip().startswith("{"):
            try:
                yield json.loads(line)
            except Exception:
                pass


def run_cost(a, d, run):
    stem = os.path.join(H, W[a], d, run)
    if a == "copilot":
        u = json.load(open(stem + ".usage.json")) if os.path.exists(stem + ".usage.json") else None
        if u is None:
            rr = {r["run"]: r for r in jl(os.path.join(H, W[a], d, "runs.jsonl"))} if os.path.exists(os.path.join(H, W[a], d, "runs.jsonl")) else {}
            return (rr.get(run) or {}).get("credits") and rr[run]["credits"] * 0.01
        return (u.get("totalNanoAiu") or 0) / 1e9 * 0.01
    if a == "opencode":
        t = collections.Counter()
        for x in events(stem + ".parts.jsonl"):
            p = x.get("part") or {}
            if p.get("type") == "step-finish":
                k = p.get("tokens") or {}
                for f in ("input", "output", "reasoning"):
                    t[f] += k.get(f) or 0
                t["cache_read"] += (k.get("cache") or {}).get("read") or 0
        return (t["input"] * 0.10 + t["cache_read"] * 0.01 + (t["output"] + t["reasoning"]) * 0.50) / 1e6 if t else None
    last = 0
    for e in events(stem + ".jsonl"):
        if e.get("type") == "result":
            last = e.get("total_cost_usd") or last              # Claude Code: the LAST result event
            if e.get("usage") and "inputTokens" in e["usage"]:   # Cursor: token estimate
                u = e["usage"]; last = ((u.get("inputTokens") or 0) * 0.5 + (u.get("cacheReadTokens") or 0) * 0.2 + (u.get("outputTokens") or 0) * 2.5) / 1e6
        elif e.get("type") == "turn.completed":                  # Codex credits -> USD
            u = e["usage"]; last += ((u["input_tokens"] - u["cached_input_tokens"]) * 2.5 + u["cached_input_tokens"] * 0.25 + u["output_tokens"] * 12.5) / 1e6 * 0.04
    return last or None


def run_time(a, d, run):
    stem = os.path.join(H, W[a], d, run)
    post = json.load(open(stem + ".post.json"))
    if post.get("exit") == "timeout":
        return 1200
    rec = stem + ".jsonl"
    x = None
    if a == "claude":
        x = next((e["duration_ms"] / 1000 for e in events(rec) if e.get("type") == "result" and e.get("duration_ms") is not None), None)
    elif a == "cursor":
        ts = [e["timestamp_ms"] for e in events(rec) if isinstance(e.get("timestamp_ms"), (int, float))]
        x = (max(ts) - min(ts)) / 1000 if len(ts) > 1 else None
    elif a == "copilot":
        import datetime
        ts = [datetime.datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")).timestamp() for e in events(rec) if isinstance(e.get("timestamp"), str)]
        x = max(ts) - min(ts) if len(ts) > 1 else None
    elif a == "opencode":
        ts = []
        for p in (rec, stem + ".parts.jsonl"):
            if os.path.exists(p):
                ts += [e["timestamp"] for e in events(p) if isinstance(e.get("timestamp"), (int, float))]
        x = (max(ts) - min(ts)) / 1000 if len(ts) > 1 else None
    return min(x, 1200) if x is not None else None


cost = {"composite": [], "no_config": []}
times = {"composite": [], "no_config": []}
for k in sorted(G):
    a, g = k
    run = f"{g}-repair_keep-new-r1"
    for name, d in (("no_config", "results_repair"), ("composite", "results_repair_cfg" if k in USE_CFG else "results_repair_cfg54" if k in USE54 else "results_repair")):
        if os.path.exists(os.path.join(H, W[a], d, run + ".post.json")):
            cost[name].append(run_cost(a, d, run))
            times[name].append(run_time(a, d, run))
mtime = json.load(open(f"{FT}/auto_switch/stepD/repair_time_auto.json"))["method"]
res["cost_time"] = {n: {"agent_mean_usd": round(st.mean([c for c in cost[n] if c]), 3), "agent_groups_with_cost": sum(bool(c) for c in cost[n]),
                        "agent_total_usd": round(sum(c for c in cost[n] if c), 2),
                        "agent_mean_s": round(st.mean([t for t in times[n] if t is not None]), 1), "agent_groups_with_time": sum(t is not None for t in times[n])}
                    for n in cost}
res["cost_time"]["method_mean_s"], res["cost_time"]["method_max_s"] = mtime["mean_s"], mtime["max_s"]
json.dump(res, open(OUT_JSON, "w"), ensure_ascii=False, indent=1)


def show(path, a, b):
    print(f"| {path} | {a} | {b} |{'' if a == b else ' *'}")


def flat(d, p=""):
    for k, v in d.items():
        if isinstance(v, dict) and not (v and all(isinstance(x, (int, float, type(None))) for x in v.values()) and k.startswith("kappa")):
            yield from flat(v, p + k + "/")
        else:
            yield p + k, v


print("54 more groups on no-config codes (pending):", len(G54 - USE54), "| PROVISIONAL (still on no-config codes):", sorted(PROV) or "none", "| pending agent keepcfg scope:", res["permission_72"]["pending_agent_keepcfg_groups"] or "none")
print("| number | composite | no-config (current tables) |\n|---|---|---|")
for side in ("agent", "method"):
    fc, fn = dict(flat(res["composite"][side])), dict(flat(res["no_config"][side]))
    for k in fc:
        show(f"{side}/{k}", fc[k], fn.get(k))
for side in ("agent", "method"):
    fc, fn = dict(flat(res["permission_72"]["composite"][side])), dict(flat(res["permission_72"]["no_config"][side]))
    for k in fc:
        show(f"perm72/{side}/{k}", fc[k], fn.get(k))
for k in ("agent_mean_usd", "agent_groups_with_cost", "agent_total_usd", "agent_mean_s", "agent_groups_with_time"):
    show(f"cost_time/{k}", res["cost_time"]["composite"][k], res["cost_time"]["no_config"][k])
print("| method mean / max s |", mtime["mean_s"], "/", mtime["max_s"], "| same |")
