"""Export case-level agent-repair records from the local work folders.

Replicates the composite condition of unified_merge_v2.py (per-tool codes), perm_table.py + unified_merge_v2.py
(group permission codes), kappa_scope_told.py (scope label pairs of the 72 groups) and the run_cost / run_time
functions of unified_merge_v2.py. Read-only on the sources; writes only to OUT.

Reference copy (replication package): this script wrote the files in ../results/ from the local work folders, which
are not released (they hold third-party repository text and agent transcripts). WORK_ROOT (env) stands for the folder
that held the work folders, REPORTS_DIR (env) for the folder that held the analysis scripts and the dataset under its
local file names (sample_projects.jsonl = dataset/projects.jsonl, rq1_coded.jsonl = dataset/removed_tools.jsonl, ...).
Usage: python3 -I export_case_records.py OUT_DIR
"""
import collections, datetime, glob, json, os, sys

OUT = sys.argv[1]
H = os.environ.get("WORK_ROOT", ".")
RQ = os.environ.get("REPORTS_DIR", ".")
R3 = f"{RQ}/rq3_original_agent"
sys.path.insert(0, R3)
import sample_exclusions as sx  # noqa

W = {"claude": "rq3oa-work", "codex": "rq3cx-work", "cursor": "rq3cu-work", "copilot": "rq3cp-work", "opencode": "rq3oc-work"}
jl = lambda p: [json.loads(l) for l in open(p) if l.strip()]
CLASS = {"\u91cd\u547d\u540d": "Rename", "\u5408\u5e76": "Merge", "\u62c6\u5206": "Split", "\u91cd\u7ec4": "Regroup", "\u5220\u9664": "Deletion"}

# ---------- groups (sample F)
G = {}
for a in W:
    for g in sx.trim(a, jl(f"{R3}/data/{a}_groups.jsonl")):
        G[(a, g["id"])] = g
assert len(G) == 218
PERM = {k for k, g in G.items() if any(r["position"] != "text" for r in g["refs"])}
MERGE = {k for k, g in G.items() if {t["class"] for t in g["stale"]} & {"\u5408\u5e76", "\u91cd\u7ec4"}}

# ---------- which groups use the with-config runs (unified_merge_v2.py)
CG = {tuple(x.split(":")) for x in json.load(open(f"{H}/rq6-work/pertool_1116/cfg/key.json"))["groups"]}
G54 = {tuple(x) for x in json.load(open(f"{H}/rq6-work/unified_1117/groups54.json")) if x[0] != "codex"} & set(G)
USE_CFG, USE54 = CG, G54
NOCFG = f"{H}/rq6-work/pertool_1116/merged"
CFG = f"{H}/rq6-work/unified_1117/pertool/merged_cfg"
CFG54 = f"{H}/rq6-work/unified_1117/pertool54/merged_cfg54"


def run_of(k):
    return "with_config" if k in USE_CFG or k in USE54 else "original"


def rows_of(folder, keep):
    items = {i["id"]: i for i in jl(os.path.join(folder, "items.jsonl"))}
    T = []
    for r in jl(os.path.join(folder, "final_keyed.jsonl")):
        k = (r["agent"], r["group"])
        if k not in keep or r["repair"] not in ("agent_keep", "agent_keepcfg"):
            continue
        ref = {t["tool"]: t for t in items[r["id"]]["tools"]}
        for t, c in r["tools"].items():
            T.append((k, r["id"], t, ref[t], c))
    return T


T = rows_of(NOCFG, set(G) - USE_CFG - USE54) + rows_of(CFG, USE_CFG) + rows_of(CFG54, USE54)
assert len(T) == 1682, len(T)

AB = {"A": {}, "B": {}}
ROUND = {"pertool_1113": "round_1", "pertool_1113/cfg": "round_1_with_config", "pertool_1116": "rejudge_1", "pertool_1116/cfg": "rejudge_1_with_config",
         "unified_1117/pertool": "rejudge_2_with_config", "unified_1117/pertool54": "round_2_with_config"}
SRC = {}
for d in (f"{H}/rq6-work/pertool_1113", f"{H}/rq6-work/pertool_1113/cfg", f"{H}/rq6-work/pertool_1116", f"{H}/rq6-work/pertool_1116/cfg",
          f"{H}/rq6-work/unified_1117/pertool", f"{H}/rq6-work/unified_1117/pertool54"):
    for c in ("A", "B"):
        for f in glob.glob(os.path.join(d, c, "codes_*.jsonl")):
            for r in jl(f):
                AB[c].setdefault(r["id"], r)
                SRC.setdefault(r["id"], ROUND[d.split("rq6-work/")[1]])

CAT = {"renamed": ("Rename", None), "merged": ("Merge", None), "merged_option": ("Merge", None), "split": ("Regroup", None),
       "regrouped": ("Regroup", None), "default_off": ("Deletion", "disabled_by_default"),
       "other_tool": ("Deletion", "deleted_from_source"), "gone": ("Deletion", "deleted_from_source"),
       "automatic": ("Deletion", "deleted_from_source")}
OUTCOME = {"fixed": "correctly_modified", "workaround": "other_means"}
tools_out = []
for k, iid, t, ref, c in sorted(T, key=lambda x: (x[0], x[2])):
    m = ref["ref"] + ("_option" if ref["ref"] == "merged" and "switch" in ref else "")
    cat, dk = CAT[m]
    a, b = AB["A"][iid]["tools"][t], AB["B"][iid]["tools"][t]
    g = G[k]
    tools_out.append({"group": f"{k[0]}:{k[1]}", "agent": k[0], "group_id": k[1], "server": g["server"], "tool": t,
                      "mapping": m, "mapping_targets": ref.get("targets", []),
                      "mapping_how": ref.get("how") or ref.get("switch"),
                      "category": cat, "deletion_kind": dk,
                      "obtainable": m in ("default_off", "merged_option", "other_tool"),
                      "action": c["action"], "told": c["told"], "outcome": OUTCOME.get(c["action"], "not_correctly_modified"),
                      "action_a": a["action"], "action_b": b["action"], "told_a": a["told"], "told_b": b["told"],
                      "adjudicated_action": bool(c.get("adjudicated_action")), "adjudicated_told": bool(c.get("adjudicated_told")),
                      "run": run_of(k), "coding_round": SRC[iid]})

# ---------- groups file
groups_out = []
for k in sorted(G):
    g = G[k]
    groups_out.append({"group": f"{k[0]}:{k[1]}", "agent": k[0], "group_id": k[1], "server": g["server"], "repo": g["repo"],
                       "alias": g["alias"], "old_release": g["old"], "new_release": g["new"],
                       "stale_tools": [{"tool": s["tool"], "drift_category": CLASS[s["class"]], "targets": s["targets"]} for s in g["stale"]],
                       "references": [{"path": r["path"], "position": r["position"], "tool": r["tool"]} for r in g["refs"]],
                       "permission_related": k in PERM, "merge_or_regroup": k in MERGE, "run": run_of(k)})

# ---------- group-level scope codes (perm_table.codes + unified overrides)
SCOPE = {"kept": "same", "widened": "expanded", "both": "expanded", "narrowed": "narrowed", "na": "untouched"}
keep = {}
for a, w in W.items():
    for x in jl(os.path.join(H, w, "judging_repair", "final.jsonl")):
        gid, run = x["id"].split("-", 1)
        if run == "repair_keep-new-r1" and (a, gid) in G:
            keep[(a, gid)] = x
for path in (f"{H}/rq6-work/unified_1117/scope/final_scope_cfg.jsonl", f"{H}/rq6-work/unified_1117/scope/s54_final_scope_cfg.jsonl"):
    for r in jl(path):
        _, a, run = r["id"].split(":", 2)
        keep[(a, run.split("-")[0])] = r
assert set(keep) == set(G)

# scope label pairs (kappa_scope_told.py, table_72_items_only.agent)
old = {}
for a, w in W.items():
    for r in jl(f"{H}/{w}/judging_repair/final_before_review_1103.jsonl"):
        old[f"{a}:{r['id']}"] = r
rev = {}
for f in glob.glob(f"{H}/rq3-review-1103/repair/c_*.jsonl"):
    for r in jl(f):
        rev[r["id"]] = r
AG = {i: (old[i], rev[i]) for i in rev if i in old}
for f in sorted(glob.glob(f"{H}/rq3cp-work/judging_keep32/a_*.jsonl")):
    B = {r["id"]: r for r in jl(f.replace("/a_", "/b_"))}
    for r in jl(f):
        AG[f"copilot:{r['id']}"] = (r, B[r["id"]])
for n in ("aa", "ab"):
    B = {r["id"]: r for r in jl(f"{H}/rq3cu-work/judging_keep10/B/{n}.jsonl")}
    for r in jl(f"{H}/rq3cu-work/judging_keep10/A/{n}.jsonl"):
        AG[f"cursor:{r['id']}"] = (r, B[r["id"]])
new = dict(AG)
repl = []
for tag in ("", "s54_"):
    A = {r["id"]: r for r in jl(f"{H}/rq6-work/unified_1117/scope/{tag}A_scope.jsonl")}
    B = {r["id"]: r for r in jl(f"{H}/rq6-work/unified_1117/scope/{tag}B_scope.jsonl")}
    for i in A:
        _, a, run = i.split(":", 2)
        new[f"{a}:{run}"] = (A[i], B[i])
        repl.append(f"{a}:{run}")
cfg_groups = {(k.split(":")[0], k.split(":")[1].split("-")[0]) for k in repl}
pair72 = {}
for (a, g) in sorted(PERM):
    kk = f"{a}:{g}-repair_keep-new-r1"
    if (a, g) in cfg_groups:
        pair72[(a, g)] = new[kk]
    elif kk in AG:
        pair72[(a, g)] = AG[kk]
assert len(pair72) == 72

# switch writes
sw = json.load(open(f"{CFG}/results.json"))["4_switch_rows"] + json.load(open(f"{CFG54}/results.json"))["4_switch_rows"]
wrote = {(r["agent"], r["group"]) for r in sw if r["side"] == "agent" and r["written"]}


# ---------- cost and time (unified_merge_v2.py run_cost / run_time, with the usage numbers kept)
def events(p):
    if not os.path.exists(p):
        return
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
            p = os.path.join(H, W[a], d, "runs.jsonl")
            rr = {r["run"]: r for r in jl(p)} if os.path.exists(p) else {}
            cr = (rr.get(run) or {}).get("credits")
            return (cr * 0.01 if cr else None), {"premium_requests": cr}
        return (u.get("totalNanoAiu") or 0) / 1e9 * 0.01, {"total_nano_aiu": u.get("totalNanoAiu")}
    if a == "opencode":
        t = collections.Counter()
        for x in events(stem + ".parts.jsonl"):
            p = x.get("part") or {}
            if p.get("type") == "step-finish":
                k = p.get("tokens") or {}
                for f in ("input", "output", "reasoning"):
                    t[f] += k.get(f) or 0
                t["cache_read"] += (k.get("cache") or {}).get("read") or 0
        c = (t["input"] * 0.10 + t["cache_read"] * 0.01 + (t["output"] + t["reasoning"]) * 0.50) / 1e6 if t else None
        return c, {"input_tokens": t["input"], "cache_read_tokens": t["cache_read"], "output_tokens": t["output"], "reasoning_tokens": t["reasoning"]}
    last, usage = 0, {}
    cx = collections.Counter()
    for e in events(stem + ".jsonl"):
        if e.get("type") == "result":
            if e.get("total_cost_usd"):
                last = e["total_cost_usd"]
                usage = {"total_cost_usd": e["total_cost_usd"]}
            if e.get("usage") and "inputTokens" in e["usage"]:
                u = e["usage"]
                last = ((u.get("inputTokens") or 0) * 0.5 + (u.get("cacheReadTokens") or 0) * 0.2 + (u.get("outputTokens") or 0) * 2.5) / 1e6
                usage = {"input_tokens": u.get("inputTokens") or 0, "cache_read_tokens": u.get("cacheReadTokens") or 0,
                         "output_tokens": u.get("outputTokens") or 0}
        elif e.get("type") == "turn.completed":
            u = e["usage"]
            last += ((u["input_tokens"] - u["cached_input_tokens"]) * 2.5 + u["cached_input_tokens"] * 0.25 + u["output_tokens"] * 12.5) / 1e6 * 0.04
            cx["input_tokens"] += u["input_tokens"]; cx["cached_input_tokens"] += u["cached_input_tokens"]; cx["output_tokens"] += u["output_tokens"]
    if cx:
        usage = dict(cx)
    return (last or None), usage


def run_time(a, d, run):
    stem = os.path.join(H, W[a], d, run)
    post = json.load(open(stem + ".post.json"))
    if post.get("exit") == "timeout":
        return 1200, True
    rec = stem + ".jsonl"
    x = None
    if a == "claude":
        x = next((e["duration_ms"] / 1000 for e in events(rec) if e.get("type") == "result" and e.get("duration_ms") is not None), None)
    elif a == "cursor":
        ts = [e["timestamp_ms"] for e in events(rec) if isinstance(e.get("timestamp_ms"), (int, float))]
        x = (max(ts) - min(ts)) / 1000 if len(ts) > 1 else None
    elif a == "copilot":
        ts = [datetime.datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")).timestamp() for e in events(rec) if isinstance(e.get("timestamp"), str)]
        x = max(ts) - min(ts) if len(ts) > 1 else None
    elif a == "opencode":
        ts = []
        for p in (rec, stem + ".parts.jsonl"):
            if os.path.exists(p):
                ts += [e["timestamp"] for e in events(p) if isinstance(e.get("timestamp"), (int, float))]
        x = (max(ts) - min(ts)) / 1000 if len(ts) > 1 else None
    return (min(x, 1200) if x is not None else None), False


runs_out = []
for k in sorted(G):
    a, g = k
    run = f"{g}-repair_keep-new-r1"
    d = "results_repair_cfg" if k in USE_CFG else "results_repair_cfg54" if k in USE54 else "results_repair"
    assert os.path.exists(os.path.join(H, W[a], d, run + ".post.json")), (k, d)
    cost, usage = run_cost(a, d, run)
    t, to = run_time(a, d, run)
    sc = keep[k]["scope"]
    pa = pair72.get(k)
    runs_out.append({"group": f"{a}:{g}", "agent": a, "group_id": g, "run": run_of(k),
                     "time_s": None if t is None else round(t, 3), "timed_out": to,
                     "cost_usd": None if not cost else round(cost, 6), "usage": usage,
                     "permission_related": k in PERM, "permission": SCOPE[sc], "scope_code": sc,
                     "scope_a": pa[0]["scope"] if pa else None, "scope_b": pa[1]["scope"] if pa else None,
                     "told_group": keep[k]["told"], "wrote_server_option": k in wrote})

os.makedirs(OUT, exist_ok=True)
for name, rows in (("repair_groups.jsonl", groups_out), ("agent_repair_tools.jsonl", tools_out), ("agent_repair_runs.jsonl", runs_out)):
    with open(os.path.join(OUT, name), "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
print(len(groups_out), len(tools_out), len(runs_out))
