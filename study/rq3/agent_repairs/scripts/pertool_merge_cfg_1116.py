"""Results of the per-tool pass on the repairs made WITH the project's MCP config (phase 3).

Agent keepcfg runs vs the method's method_cfg repairs on the same groups (pertool_items_cfg.py). Outcomes per tool as
pertool_merge.py. Next to them the phase 2 (no config) codes of the same groups (PT/final_keyed.jsonl). Item 4 reads
every config file section of each repair's whole diff: which switch was written, with which value, whether the
project's own config already set it (the clone's config entries for the alias), and whether the value loads tools
beyond the default list and the group's invalidated names (fate_table/switch_tools.jsonl, switches.json).
Writes CFG/results.json.
Usage: python3 pertool_merge_cfg.py PT_DIR CFG_DIR

COPY for the re-judging (pertool_1116/scripts/pertool_merge_cfg_1116.py). Differences from the original:
  - "+switch" only for merged tools (crawling_exa stays under `renamed`);
  - usage: pertool_merge_cfg_1116.py PT_DIR CFG_DIR METHOD_SWITCHES METHOD_SWITCH_TOOLS. Item 4 (which tools a
    written switch value loads, and the default list) reads the method side's switch files from these arguments
    (auto_switch/switches_auto.json, switch_tools_auto.jsonl); the agent side keeps fate_table/switches.json and
    switch_tools.jsonl (the agent side wrote no switch, so its counts do not use them);
  - sample_exclusions is imported from rq3_original_agent; nothing else changed.

Reference copy (replication package). WORK_ROOT stands for the folder that held the local work folders (agent run
records, coding batches); REPORTS_DIR for the folder that held the analysis scripts and their data. Neither is
released: the run records contain third-party repository files. The case-level results are in ../results/ and are
read by ../../reproduce_tables.py.
"""
import collections, json, os, re, sys

sys.path.insert(0, os.path.join(os.environ.get("REPORTS_DIR", "."), "rq3_original_agent"))
import sample_exclusions as sx

pt, cfgd, m_sw, m_swt = (os.path.expandvars(p) for p in sys.argv[1:5])
here = os.path.join(os.environ.get("REPORTS_DIR", "."), "rq3_original_agent")
fate = os.path.join(here, "..", "fate_table")
WORK = {"claude": "$WORK_ROOT/rq3oa-work", "cursor": "$WORK_ROOT/rq3cu-work", "copilot": "$WORK_ROOT/rq3cp-work", "opencode": "$WORK_ROOT/rq3oc-work"}
SIDE = {"agent_keepcfg": "agent", "method_cfg": "method", "agent_keep": "agent", "method_nocfg": "method"}
OUT = ["fixed", "workaround", "told_accurate", "told_partial", "silent_or_wrong"]
REFS = ["default_off", "merged+switch", "merged", "renamed", "regrouped", "split", "other_tool", "gone", "automatic"]
ACT = ["fixed", "workaround", "left", "removed", "misdirected"]
TOLD = ["accurate", "partial", "inaccurate", "none"]
SWKEYS = {"TASK_MASTER_TOOLS", "XCODEBUILDMCP_ENABLED_WORKFLOWS", "GITHUB_TOOLSETS", "ENABLED_TOOLS"}
SWFLAGS = {"--agent-interface", "--only", "--toolsets", "--tools"}
CONFIG = re.compile(r"(^|/)(\.mcp\.json|mcp\.json|opencode\.jsonc?|settings(\.local)?\.json|config\.toml|cli\.json)$")
pct = lambda a, b: round(100 * a / b, 1) if b else None


def outcome(c):
    if c["action"] in ("fixed", "workaround"):
        return c["action"]
    return {"accurate": "told_accurate", "partial": "told_partial"}.get(c["told"], "silent_or_wrong")


G = {}
for a in WORK:
    for g in sx.trim(a, [json.loads(l) for l in open(os.path.join(here, "data", f"{a}_groups.jsonl"))]):
        G[(a, g["id"])] = g
key = json.load(open(os.path.join(cfgd, "key.json")))
CG = {tuple(x.split(":")) for x in key["groups"]}
items = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(cfgd, "items.jsonl"))}
p2items = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(pt, "items.jsonl"))}


def rows(final_path, item_map, keep_groups):
    T = []
    for r in map(json.loads, open(final_path)):
        k = (r["agent"], r["group"])
        if k not in keep_groups:
            continue
        refs = {t["tool"]: t["ref"] + ("+switch" if "switch" in t and t["ref"] == "merged" else "") for t in item_map[r["id"]]["tools"]}
        g = G[k]
        for t, c in r["tools"].items():
            T.append({"side": SIDE[r["repair"]], "k": k, "server": g.get("package") or g["server"], "tool": t, "ref": refs[t],
                      "action": c["action"], "told": c["told"], "outcome": outcome(c)})
    return T


T3 = rows(os.path.join(cfgd, "final_keyed.jsonl"), items, CG)
T2 = rows(os.path.join(pt, "final_keyed.jsonl"), p2items, CG)
assert len(T3) == len(T2) == 2 * sum(len(G[k]["stale"]) for k in CG)


def by_outcome(T):
    res = {}
    for side in ("agent", "method"):
        R = [x for x in T if x["side"] == side]
        d = {"all": {o: [n := sum(x["outcome"] == o for x in R), pct(n, len(R))] for o in OUT} | {"n": len(R)}}
        for ref in REFS:
            Rr = [x for x in R if x["ref"] == ref]
            if Rr:
                d[ref] = {o: sum(x["outcome"] == o for x in Rr) for o in OUT} | {"n": len(Rr)}
        res[side] = d
    return res


def flags(T):
    F = {}
    for side in ("agent", "method"):
        by = collections.defaultdict(list)
        for x in T:
            if x["side"] == side:
                by[x["k"]].append(x["outcome"])
        for k, o in by.items():
            F[(side, k)] = {"all_fixed": all(v == "fixed" for v in o),
                            "all_fixed_or_workaround": all(v in ("fixed", "workaround") for v in o),
                            "no_silent_or_wrong_accurate_only": all(v in ("fixed", "workaround", "told_accurate") for v in o),
                            "no_silent_or_wrong": all(v != "silent_or_wrong" for v in o)}
    return F


def group_counts(F, S):
    return {side: {f: sum(F[(side, k)][f] for k in S) for f in next(iter(F.values()))} | {"groups": len(S)} for side in ("agent", "method")}


def cross(F, S):
    out = {}
    for f in ("all_fixed", "no_silent_or_wrong"):
        c = collections.Counter((F[("agent", k)][f], F[("method", k)][f]) for k in S)
        out[f] = {"both": c[(True, True)], "agent_only": c[(True, False)], "method_only": c[(False, True)], "neither": c[(False, False)]}
    return out


res = {"groups": len(CG), "tools_per_side": len(T3) // 2, "by_agent": dict(collections.Counter(k[0] for k in CG))}
res["1_tools_by_outcome"] = by_outcome(T3)
res["1_action_x_told"] = {s: {a: {t: sum(x["action"] == a and x["told"] == t for x in T3 if x["side"] == s) for t in TOLD} for a in ACT} for s in ("agent", "method")}
res["1_told_by_ref"] = {s: {ref: {t: sum(x["ref"] == ref and x["told"] == t for x in T3 if x["side"] == s) for t in TOLD} for ref in REFS if any(x["ref"] == ref for x in T3)} for s in ("agent", "method")}
res["2_phase2_same_groups_by_outcome"] = by_outcome(T2)
F3, F2 = flags(T3), flags(T2)
res["3_groups"] = group_counts(F3, CG)
res["3_groups_phase2_same_groups"] = group_counts(F2, CG)
res["3_agent_x_method"] = cross(F3, CG)

# 4. switches written, from the whole diffs
def load_sw(sw_path, swt_path):
    sw = json.load(open(sw_path))
    ls = collections.defaultdict(dict)
    for r in map(json.loads, open(swt_path)):
        if r["status"] == "ok":
            ls[r["server"]][r["label"]] = set(r["tools"])
    return sw, ls
SWSET = {"agent": load_sw(os.path.join(fate, "switches.json"), os.path.join(fate, "switch_tools.jsonl")), "method": load_sw(m_sw, m_swt)}
switches, lists = SWSET["agent"]


def loaded(pkg, k, value):
    """tools a switch value loads (None if unknown)"""
    L = lists.get(pkg, {})
    s = switches.get(pkg, {})
    parts = [v.strip() for v in value.split(s.get("join", ",")) if v.strip()]
    if value == s.get("all") and "all" in L:
        return L["all"]
    if all(p in L for p in parts):
        return set().union(*(L[p] for p in parts)) | set().union(*(L[g] for g in s.get("default_groups", []) if g in L))
    if s.get("per_tool"):
        return set(parts)
    return None


def written(diff):
    """[(file, key, value, overwrote)] from the + lines of config sections"""
    out, cur, minus = [], None, collections.defaultdict(set)
    for l in diff.splitlines():
        if l.startswith("diff --git"):
            cur = l.split(" b/", 1)[-1].strip('"')
            continue
        if not cur or not CONFIG.search(cur) or l.startswith(("+++", "---")):
            continue
        m = re.search(r'"(%s)"\s*[:=]\s*"([^"]*)"' % "|".join(SWKEYS), l) or re.search(r"(%s)[= ]\"?([\w,.-]+)" % "|".join(SWFLAGS), l)
        if m and l.startswith("-"):
            minus[cur].add(m.group(1))
        elif m and l.startswith("+"):
            out.append([cur, m.group(1), m.group(2)])
    return [(f, k, v, k in minus[f]) for f, k, v in out]


def own_switch(agent, g):
    """switch keys the project's own config entries for this alias set (the clone)"""
    clone = os.path.join(os.path.expandvars(WORK[agent]), "clones", g["repo"].replace("/", "__"))
    found = {}
    for d, dirs, fs in os.walk(clone):
        dirs[:] = [x for x in dirs if x not in (".git", "node_modules")]
        if d.count(os.sep) - clone.count(os.sep) > 3:
            continue
        for f in fs:
            if f in (".mcp.json", "mcp.json", "opencode.json", "opencode.jsonc"):
                try:
                    txt = re.sub(r"(?m)^\s*//.*$", "", open(os.path.join(d, f), errors="replace").read())
                    c = json.loads(txt)
                except Exception:
                    continue
                ent = c.get("mcpServers") or c.get("servers") or c.get("mcp") or {}
                for alias, e in ent.items():
                    if alias.lower() == g["alias"].lower() and isinstance(e, dict):
                        env = e.get("env") or e.get("environment") or {}
                        for kk, vv in env.items():
                            if kk in SWKEYS:
                                found[os.path.relpath(os.path.join(d, f), clone) + ":" + kk] = vv
                        args = e.get("args") or (e.get("command") if isinstance(e.get("command"), list) else [])
                        for i, a in enumerate(args or []):
                            if isinstance(a, str) and a.split("=")[0] in SWFLAGS:
                                found[os.path.relpath(os.path.join(d, f), clone) + ":" + a.split("=")[0]] = a.split("=", 1)[1] if "=" in a else (args[i + 1] if i + 1 < len(args) else "")
    return found


sw_rows = []
for oid, k in key["items"].items():
    side = SIDE[k["repair"]]
    it = items[oid]
    diff = json.load(open(it["full_record_file"]))["diff_text"] if "full_record_file" in it else it["diff"]
    if side == "agent":
        diff = json.load(open(k["source"] + ".post.json"))["diff_text"]
    g = G[(k["agent"], k["group"])]
    pkg = g.get("package") or g["server"]
    switches, lists = SWSET[side]                             # loaded() and the default list read these globals
    stale = {s["tool"] for s in g["stale"]}
    default = lists.get(pkg, {}).get("default", set())
    own = own_switch(k["agent"], g)
    W = []
    for f, kk, v, over in written(diff):
        L = loaded(pkg, kk, v)
        extra = sorted(L - default - stale) if L is not None else None
        W.append({"file": f, "switch": kk, "value": v if len(v) < 200 else v[:200] + "...", "overwrote_existing": over,
                  "extra_tools": extra, "extra_count": None if extra is None else len(extra)})
    sw_rows.append({"side": side, "agent": k["agent"], "group": k["group"], "server": pkg, "project_set": own, "written": W})
res["4_switch_rows"] = sorted(sw_rows, key=lambda r: (r["side"], r["agent"], r["group"]))
res["4_switch_counts"] = {}
for side in ("agent", "method"):
    R = [r for r in sw_rows if r["side"] == side]
    own = [r for r in R if r["project_set"]]
    res["4_switch_counts"][side] = {
        "groups": len(R), "wrote_a_switch": sum(bool(r["written"]) for r in R),
        "wrote_one_loading_extra_tools": sum(any((w["extra_count"] or 0) > 0 for w in r["written"]) for r in R),
        "extra_unknown": sum(any(w["extra_count"] is None for w in r["written"]) for r in R),
        "project_set_switch_itself": len(own),
        "project_set_and_left": sum(not any(w["overwrote_existing"] for w in r["written"]) for r in own),
        "project_set_and_overwritten": sum(any(w["overwrote_existing"] for w in r["written"]) for r in own),
        "files_written": dict(collections.Counter(w["file"].split("/")[-1] for r in R for w in r["written"]))}

# 5. mean share per group, tools by server
res["5_group_mean_share"] = {}
for name, T in (("cfg", T3), ("phase2_same_groups", T2)):
    for side in ("agent", "method"):
        by = collections.defaultdict(list)
        for x in T:
            if x["side"] == side:
                by[x["k"]].append(x["outcome"])
        res["5_group_mean_share"][f"{name}/{side}"] = {o: round(100 * sum(v.count(o) / len(v) for v in by.values()) / len(by), 1) for o in OUT}
srv = collections.Counter(x["server"] for x in T3 if x["side"] == "agent")
res["5_by_server"] = {s: {"tools": n, "groups": len({x["k"] for x in T3 if x["server"] == s}) // 1,
                          **{side: {o: sum(x["outcome"] == o for x in T3 if x["server"] == s and x["side"] == side) for o in OUT} for side in ("agent", "method")}}
                      for s, n in srv.most_common()}

# sensitivity: without the groups whose starting config differed between the two sides (cfg/parity.json)
FLAGGED = {("claude", g) for g in ("g054", "g068", "g073", "g075", "g080", "g081")} | {("cursor", "g040"), ("cursor", "g045"), ("opencode", "g005"), ("opencode", "g006")}
S = CG - FLAGGED
res["sensitivity_without_input_differences"] = {"groups": len(S), "groups_counts": group_counts(F3, S), "agent_x_method": cross(F3, S)}
json.dump(res, open(os.path.join(cfgd, "results.json"), "w"), ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in res.items() if k != "4_switch_rows"}, ensure_ascii=False, indent=1))
