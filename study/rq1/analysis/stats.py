"""Original script behind the dataset construction counts of paper Section 3, Steps 1 to 3 and Step 5
(82,641 repositories with an agent-read MCP configuration; 50,189 repositories that declare 15,203 public
servers; 28,558 repositories (56.9%) covered by the 49 servers) and the version pinning of the 4,900
projects (Section 4.2.1: 6.1% exact).

Third-party entries are entries with a server id (a published package, a Docker image, a git URL or a
remote host); entries that run the project's own script or a local address are excluded. A file "pins
nothing" when none of its third-party entries names an exact version.

Its inputs search_hits.jsonl, repos.jsonl, entries.jsonl, server_rank.csv and remote_snapshots/ are not
published (35 to 39 MB each, and raw configuration data can hold third-party secrets). The counts of Steps
1 to 3 are recomputed by study/rq1/reproduce_tables.py from study/rq1/data/config_repos.jsonl.gz, which
analysis/make_compact_inputs.py derived from repos.jsonl and entries.jsonl. The pinning numbers use
sample_projects.jsonl (published as dataset/projects.jsonl).

Writes dataset_stats.json. Usage: python3 stats.py DATA_DIR
"""
import collections, csv, glob, json, os, re, sys

data = sys.argv[1]
CONFIG_PATH = {"claude": r"(^|/)\.mcp\.json$", "cursor": r"(^|/)\.cursor/mcp\.json$",
               "vscode": r"(^|/)\.vscode/mcp\.json$", "codex": r"(^|/)\.codex/config\.toml$",
               "opencode": r"(^|/)opencode\.jsonc?$"}
out = {}

hits = collections.defaultdict(set)
for line in open(os.path.join(data, "search_hits.jsonl")):
    h = json.loads(line)
    hits[h["client"]].add((h["repo"], h["path"]))
out["search"] = {c: {"files": len(v), "repos": len({r for r, _ in v}),
                     "config_files": sum(bool(re.search(CONFIG_PATH[c], p)) for _, p in v)} for c, v in hits.items()}
# Step 1: repositories with a config file the agent reads (not a fork or template,
# not a personal global OpenCode config), as kept by rank.py
GLOBAL_PATH = r"(^|/)(\.config|dot_config)/opencode/"
cfg = set()
for line in open(os.path.join(data, "repos.jsonl")):
    m = json.loads(line)
    if m.get("found") and not m.get("isFork") and not m.get("isTemplate") \
            and re.search(CONFIG_PATH[m["client"]], m["path"]) and not re.search(GLOBAL_PATH, m["path"]):
        cfg.add(m["repo"])
out["search_config_repos"] = len(cfg)
out["search"]["all"] = {"files": sum(len(v) for v in hits.values()),
                        "repos": len({r for v in hits.values() for r, _ in v})}

rows = [json.loads(l) for l in open(os.path.join(data, "entries.jsonl"))]
third = [r for r in rows if r["server"]]
pins = collections.Counter(r["pin"] for r in third)
out["entries"] = {"repos": len({r["repo"] for r in rows}), "entries": len(rows), "third_party": len(third),
                  "third_party_repos": len({r["repo"] for r in third}),
                  "third_party_owners": len({r["repo"].split("/")[0].lower() for r in third}),
                  "servers": len({r["server"] for r in third}),
                  "pin": {k: [v, round(100 * v / len(third), 1)] for k, v in pins.most_common()}}
by_client = collections.defaultdict(collections.Counter)
for r in third:
    by_client[r["client"]][r["pin"]] += 1
out["entries"]["exact_share_by_client"] = {c: round(100 * v["exact"] / sum(v.values()), 1) for c, v in by_client.items()}
files = collections.defaultdict(list)
for r in third:
    files[(r["repo"], r["path"])].append(r["pin"])
out["entries"]["files_with_third_party"] = len(files)
out["entries"]["files_pinning_nothing"] = [sum("exact" not in v for v in files.values()),
                                           round(100 * sum("exact" not in v for v in files.values()) / len(files), 1)]
per_server_owners = collections.defaultdict(set)
for r in third:
    per_server_owners[r["server"]].add(r["repo"].split("/")[0].lower())
out["entries"]["servers_with_one_owner"] = sum(len(v) == 1 for v in per_server_owners.values())
out["entries"]["servers_with_10plus_owners"] = sum(len(v) >= 10 for v in per_server_owners.values())

sel = json.load(open(os.path.join(data, "server_list.json")))
chosen = {x["server"] for x in sel["local"] + sel["remote"]}
local = {x["server"] for x in sel["local"]}
cov = [r for r in third if r["server"] in chosen]
out["coverage"] = {
    "servers": [len(sel["local"]), len(sel["remote"])],
    "repos": [len({r["repo"] for r in cov}), round(100 * len({r["repo"] for r in cov}) / out["entries"]["third_party_repos"], 1)],
    "owners": len({r["repo"].split("/")[0].lower() for r in cov}),
    "entries": [len(cov), round(100 * len(cov) / len(third), 1)],
    "package_repos": len({r["repo"] for r in cov if r["server"] in local}),
    "remote_repos": len({r["repo"] for r in cov if r["server"] not in local}),
    "boundary": {"threshold": sel.get("min_owners"),
                 "last_in_head": min(([x["server"], x["owners"]] for x in sel["considered"]), key=lambda t: t[1]),
                 "first_below": next([r["server"], int(r["owners"])] for r in csv.DictReader(open(os.path.join(data, "server_rank.csv")))
                                     if int(r["owners"]) < (sel.get("min_owners") or 0))},
    "head_not_replayable": [[x["server"], x["history"]] for x in sel["considered"]
                            if not x["server"].startswith("remote:") and x["history"] != "replayable"],
    "remote_excluded": [len([x for x in sel["considered"] if x["history"] == "remote-no-public-history"]),
                        len({r["repo"] for r in third if r["server"] in
                             {x["server"] for x in sel["considered"] if x["history"] == "remote-no-public-history"}})],
}
# Servers whose tool lists could be obtained: a package server needs at least two versions that
# started (so that versions can be compared); a remote server needs at least one successful
# snapshot and two started versions of the package that stands in for its history.
# server_list.json stays the selection; this is the subset the analyses can use.
started = {}
for s in local | {x["package"] for x in sel["remote"]}:
    p = os.path.join(data, "tools", re.sub(r"[^\w.-]+", "_", s) + ".jsonl")
    started[s] = len({json.loads(l)["version"] for l in open(p) if json.loads(l)["status"] == "ok"}) if os.path.exists(p) else 0
snapped = set()
for f in glob.glob(os.path.join(data, "remote_snapshots", "*.jsonl")):
    snapped |= {json.loads(l)["server"] for l in open(f) if json.loads(l)["status"] == "ok"}
usable = ({s for s in local if started[s] >= 2} |
          {x["server"] for x in sel["remote"] if x["server"] in snapped and started[x["package"]] >= 2})
ucov = [r for r in third if r["server"] in usable]
out["analyzable"] = {
    "servers": [len(usable & local), len(usable - local)],
    "repos": [len({r["repo"] for r in ucov}), round(100 * len({r["repo"] for r in ucov}) / out["entries"]["third_party_repos"], 1)],
    "dropped": sorted(chosen - usable),
}
# Pinning over all entries of the selected servers (not reported in the paper)
sc = [r for r in third if r["server"] in chosen]
spins = collections.Counter(r["pin"] for r in sc)
sfiles = collections.defaultdict(list)
for r in sc:
    sfiles[(r["repo"], r["path"])].append(r["pin"])
sby = collections.defaultdict(collections.Counter)
for r in sc:
    sby[r["client"]][r["pin"]] += 1
out["entries_selected"] = {
    "servers": len({r["server"] for r in sc}), "entries": len(sc), "repos": len({r["repo"] for r in sc}),
    "pin": {k: [v, round(100 * v / len(sc), 1)] for k, v in spins.most_common()},
    "files": len(sfiles),
    "files_pinning_nothing": [sum("exact" not in v for v in sfiles.values()),
                              round(100 * sum("exact" not in v for v in sfiles.values()) / len(sfiles), 1)],
    "exact_share_by_client": {c: round(100 * v["exact"] / sum(v.values()), 1) for c, v in sby.items()},
}
# Pinning of the project sample (sample_projects.py): one (server, project) pair per project, its
# pinning is the most locked form among its files; shares by largest remainder (sum 100.0).
sample_path = os.path.join(data, "sample_projects.jsonl")
if os.path.exists(sample_path):
    sp = [json.loads(l) for l in open(sample_path)]
    pc = collections.Counter(r["pin"] for r in sp)
    raw = {k: 1000 * v / len(sp) for k, v in pc.items()}
    tenths = {k: int(v) for k, v in raw.items()}
    for k in sorted(raw, key=lambda k: raw[k] - tenths[k], reverse=True)[:1000 - sum(tenths.values())]:
        tenths[k] += 1
    pairs = {(r["server"], r["repo"]) for r in sp}
    by_agent = collections.defaultdict(lambda: collections.defaultdict(set))
    for r in third:
        if (r["server"], r["repo"]) in pairs:
            by_agent[r["client"]][(r["server"], r["repo"])].add(r["pin"])
    out["q2_1_sample"] = {
        "pairs": len(sp), "repos": len({r["repo"] for r in sp}), "per_server": len(sp) // len({r["server"] for r in sp}),
        "pin": {k: [v, tenths[k] / 10] for k, v in pc.most_common()},
        "package_pairs_exact": [pc["exact"], len([r for r in sp if r["pin"] != "remote"]),
                                round(100 * pc["exact"] / len([r for r in sp if r["pin"] != "remote"]), 1)],
        "exact_share_by_agent": {c: [sum("exact" in v for v in d.values()), len(d),
                                     round(100 * sum("exact" in v for v in d.values()) / len(d), 1)]
                                 for c, d in by_agent.items()},
    }
json.dump(out, open(os.path.join(data, "dataset_stats.json"), "w"), indent=1)
print(json.dumps(out, indent=1))
