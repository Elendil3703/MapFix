"""Original script behind the release and removal frequency numbers of paper Section 4.1.1 (median release
interval, share of updates with a modification, share of updates that remove tools, share of servers that
remove a tool) and the version-bump levels used for Section 4.1.3. It also computes statistics that the
paper does not report (parameter changes of kept tools, first-to-newest tool fates, version bumps of all
updates).

Counted over the 49 servers of server_list.json. A remote server takes the history of the package standing
in for it; when that package is also a package server on the list, the same history counts once for each
server.

Release frequency (q2_2) counts stable releases (versions.json, without the "as of" points). For general
CLIs whose MCP server is one subcommand (mcp_subcommand), only releases from the first version that started
as an MCP server count. Each server's median interval between consecutive releases, then the median over
servers. Modification frequency (q2_3_pairs) compares consecutive versions on the main line (comparable
pairs only, sample A of the paper).

Potentially breaking for a project that hard-codes tool names or calls: a tool removed, a parameter
removed, or a parameter newly required (an existing one made required, or a new one added as required).

Version bump of each comparable pair (rq1_semver): major / minor / patch; "dev" for 0.x, where semver
allows anything; "calver" for date-based numbers and scheme switches; an "as of" point is labelled by the
bump of the wrapped package.

Reads the local file names: server_list.json, versions.json, tools/<slug>.jsonl, version_pairs.jsonl,
tool_changes.jsonl (published as dataset/servers.json, releases.json, tool_lists/<slug>.jsonl.gz,
updates.jsonl, tool_changes.jsonl). study/rq1/reproduce_tables.py recomputes the paper's numbers from the
published files with the same rules.
Writes evolution_stats.json. Usage: python3 evolution_stats.py DATA_DIR
"""
import collections, json, os, re, statistics, sys
from datetime import datetime

data = sys.argv[1]
sel = json.load(open(os.path.join(data, "server_list.json")))
history = {x["server"]: x["server"] for x in sel["local"]} | {x["server"]: x["package"] for x in sel["remote"]}
servers = list(history)
subcommand = {x["server"] for x in sel["local"] if x["mcp_subcommand"]}
versions = json.load(open(os.path.join(data, "versions.json")))
versions = {s: versions[history[s]] for s in servers}
pairs = [json.loads(l) for l in open(os.path.join(data, "version_pairs.jsonl"))]
pairs = [dict(p, server=s) for s in servers for p in pairs if p["server"] == history[s]]
changes = [json.loads(l) for l in open(os.path.join(data, "tool_changes.jsonl"))]
changes = [dict(c, server=s) for s in servers for c in changes if c["server"] == history[s]]


def slug(sid):
    return re.sub(r"[^\w.-]+", "_", sid)


def day(t):
    return datetime.fromisoformat(t[:19])


def ok_tools(sid):
    best = {}
    for line in open(os.path.join(data, "tools", slug(history[sid]) + ".jsonl")):
        r = json.loads(line)
        if r["status"] == "ok" or r["version"] not in best:
            best[r["version"]] = r
    return {v: {t["name"]: t for t in r["tools"]} for v, r in best.items() if r["status"] == "ok"}


line_of = collections.defaultdict(list)
for p in pairs:
    if not line_of[p["server"]]:
        line_of[p["server"]].append((p["from"], p["from_date"]))
    line_of[p["server"]].append((p["to"], p["to_date"]))

out = {"servers": len(servers)}

# release frequency
freq = {}
for sid in servers:
    vs = [v for v in versions[sid] if "margin_hours" not in v]
    if sid in subcommand:
        first = line_of[sid][0][1]
        vs = [v for v in vs if v["published"] >= first]
    ts = sorted(day(v["published"]) for v in vs)
    gaps = [(b - a).total_seconds() / 86400 for a, b in zip(ts, ts[1:])]
    # major bumps: distinct leading numbers of semver versions; calendar versions (leading number >= 1000,
    # e.g. 2025.4.x) and switches between version schemes are not counted
    heads = {int(h) for h in (v["version"].lstrip("v").split(".")[0] for v in vs) if h.isdigit() and int(h) < 1000}
    majors = max(len(heads) - 1, 0)
    freq[sid] = {"releases": len(vs), "first": ts[0].date().isoformat(), "last": ts[-1].date().isoformat(),
                 "median_gap_days": round(statistics.median(gaps), 1) if gaps else None, "major_bumps": majors}
gaps = sorted(f["median_gap_days"] for f in freq.values() if f["median_gap_days"] is not None)
rel = sorted(f["releases"] for f in freq.values())
out["q2_2"] = {
    "releases_total": sum(rel), "releases_median": statistics.median(rel), "releases_range": [rel[0], rel[-1]],
    "median_gap_days": {"median": statistics.median(gaps), "q1": gaps[len(gaps) // 4], "q3": gaps[3 * len(gaps) // 4]},
    "weekly_or_faster": [sum(g <= 7 for g in gaps), len(gaps)],
    "with_major_bump": sum(f["major_bumps"] > 0 for f in freq.values()),
    "per_server": freq,
}

# how widespread modifications are: consecutive pairs
comp = [p for p in pairs if p["comparable"]]
by_pair = collections.defaultdict(list)
for c in changes:
    by_pair[(c["server"], c["from"], c["to"])].append(c)
NEW_REQ = set()  # (server, to, tool, param) added as required
for sid in servers:
    T = ok_tools(sid)
    for p in [p for p in comp if p["server"] == sid]:
        A, B = T[p["from"]], T[p["to"]]
        for c in by_pair[(sid, p["from"], p["to"])]:
            if c["kind"] == "param_added":
                req = set((B[c["tool"]].get("inputSchema") or {}).get("required") or [])
                if c["detail"] in req:
                    NEW_REQ.add((sid, p["to"], c["tool"], c["detail"]))


def breaking(c):
    return c["kind"] in ("tool_removed", "param_removed", "param_required") or \
        (c["kind"] == "param_added" and (c["server"], c["to"], c["tool"], c["detail"]) in NEW_REQ)


kinds = collections.Counter()
for p in comp:
    cs = by_pair[(p["server"], p["from"], p["to"])]
    kinds["any"] += bool(cs)
    kinds["tool_added"] += any(c["kind"] == "tool_added" for c in cs)
    kinds["tool_removed"] += any(c["kind"] == "tool_removed" for c in cs)
    kinds["description_only"] += bool(cs) and all(c["kind"] == "description_changed" for c in cs)
    kinds["breaking"] += any(breaking(c) for c in cs)
# what the updates with a change changed (one update can have several kinds)
GROUP = {"tool_added": "tool_added", "tool_removed": "tool_removed", "description_changed": "description",
         "annotations_changed": "annotations"}
what = collections.Counter()
for p in comp:
    cs = by_pair[(p["server"], p["from"], p["to"])]
    for g in {GROUP.get(c["kind"], "params") for c in cs}:  # params: param_* and schema_other_changed
        what[g] += 1
param_breaking_updates = sum(any(breaking(c) and c["kind"] != "tool_removed" for c in by_pair[(p["server"], p["from"], p["to"])])
                             for p in comp)
per_server_break = collections.Counter()
for p in comp:
    if any(breaking(c) for c in by_pair[(p["server"], p["from"], p["to"])]):
        per_server_break[p["server"]] += 1
out["q2_3_pairs"] = {"comparable_pairs": len(comp), **{k: [v, round(100 * v / len(comp), 1)] for k, v in kinds.items()},
                     "servers_with_change": len({p["server"] for p in comp if by_pair[(p["server"], p["from"], p["to"])]}),
                     "servers_with_removal": len({c["server"] for c in changes if c["kind"] == "tool_removed"}),
                     "servers_with_breaking": len(per_server_break),
                     "what_changed": dict(what.most_common()), "params_breaking_updates": param_breaking_updates,
                     "change_rows_by_kind": dict(collections.Counter(c["kind"] for c in changes).most_common())}

# For tools whose name stays (not reported in the paper): per (update, tool), the parameter changes that can break a
# saved call, as in breaking() (a parameter removed, an existing one made required, or a new one
# that is required), against all (update, tool) pairs where the tool kept its name
kept = collections.Counter()
for p in comp:
    cs = [c for c in by_pair[(p["server"], p["from"], p["to"])] if c["kind"] not in ("tool_added", "tool_removed")]
    per_tool = collections.defaultdict(set)
    for c in cs:
        per_tool[c["tool"]].add("new_required" if c["kind"] == "param_added" and breaking(c) else c["kind"])
    for tool, ks in per_tool.items():
        kept["changed"] += 1
        hit = ks & {"param_removed", "param_required", "new_required"}
        kept["param_breaking"] += bool(hit)
        for k in hit:
            kept[k] += 1
out["rq1_kept_names"] = {"tool_updates_with_change": kept["changed"],
                         "param_breaking": [kept["param_breaking"], round(100 * kept["param_breaking"] / kept["changed"], 1)],
                         "by_kind": {k: kept[k] for k in ("param_removed", "param_required", "new_required")},
                         "updates_with_param_breaking": sum(
                             any(breaking(c) and c["kind"] != "tool_removed" for c in by_pair[(p["server"], p["from"], p["to"])])
                             for p in comp),
                         "updates_with_both": sum(
                             any(c["kind"] == "tool_removed" for c in by_pair[(p["server"], p["from"], p["to"])]) and
                             any(breaking(c) and c["kind"] != "tool_removed" for c in by_pair[(p["server"], p["from"], p["to"])])
                             for p in comp)}

# version bump of each comparable pair
def num(v):
    # an "as of" point <server version>+<package>-<version> changes the wrapped package's version
    v = v.rpartition("-")[2] if "+" in v else v
    return tuple(int(x) for x in v.lstrip("v").split(".")[:3])


def bump(a, b):
    x, y = num(a), num(b)
    if x[0] >= 1000 or y[0] >= 1000:
        return "calver"
    if y[0] == 0:
        return "dev"
    if y[0] > x[0]:
        return "major"
    return "minor" if y[1] > x[1] else "patch"


levels = collections.defaultdict(collections.Counter)
for p in comp:
    cs = by_pair[(p["server"], p["from"], p["to"])]
    lv = bump(p["from"], p["to"])
    levels[lv]["pairs"] += 1
    levels[lv]["breaking"] += any(breaking(c) for c in cs)
    levels[lv]["tool_removed"] += any(c["kind"] == "tool_removed" for c in cs)
nonmajor = levels["minor"] + levels["patch"]
out["rq1_semver"] = {lv: {k: [v, round(100 * v / c["pairs"], 1)] if k != "pairs" else v for k, v in c.items()}
                     for lv, c in sorted(levels.items())}
out["rq1_semver"]["non_major"] = {k: [v, round(100 * v / nonmajor["pairs"], 1)] if k != "pairs" else v
                                  for k, v in nonmajor.items()}

# first version -> newest version, per tool (as MCPEvol-Bench; not reported in the paper)
fate = collections.Counter()
per_server = {}
for sid in servers:
    T = ok_tools(sid)
    first, last = line_of[sid][0][0], line_of[sid][-1][0]
    A, B = T[first], T[last]
    f = collections.Counter()
    for n, t in A.items():
        if n not in B:
            f["removed"] += 1
        elif json.dumps([t.get("description"), t.get("inputSchema")], sort_keys=True) != \
                json.dumps([B[n].get("description"), B[n].get("inputSchema")], sort_keys=True):
            f["modified"] += 1
        else:
            f["unchanged"] += 1
    fate += f
    per_server[sid] = {"first": first, "last": last, **f}
n = sum(fate.values())
out["q2_3_first_to_last"] = {"initial_tools": n, **{k: [v, round(100 * v / n, 1)] for k, v in fate.items()},
                             "per_server": per_server}
json.dump(out, open(os.path.join(data, "evolution_stats.json"), "w"), indent=1)
print(json.dumps({k: v for k, v in out["q2_2"].items() if k != "per_server"}, indent=1))
print(json.dumps(out["q2_3_pairs"], indent=1))
print(json.dumps({k: v for k, v in out["q2_3_first_to_last"].items() if k != "per_server"}))
print(json.dumps(out["rq1_semver"], indent=1))
print(json.dumps(out["rq1_kept_names"]))
