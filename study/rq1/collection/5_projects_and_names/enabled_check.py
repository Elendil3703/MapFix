"""Paper Section 4.2.1 (pinning and affected projects): which stale tool names does a project's own
configuration still load on the newest release of the server?

A tool that is only disabled by default is not stale for a project that enables it. For every pair of a
project and an agent (a repair group) on a server that has a server option, the check is made per tool:
  1. real start: config_harvest.py (part of the MapFix tool-mapping-table build) starts the newest release
     with the project's own MCP entry (option values, Serena --context / --mode / --project,
     .xcodebuildmcp/config.yaml) and reads tools/list;
  2. where that start fails (firebase-tools needs the network for one of its groups), the option table
     (MapFix repair.py enabled_tools: the union of the tool groups that the value names, each read by a real start).
A stale name in the loaded list is not stale for that agent. Also recorded: a config entry that the agent's
own client treats as switched off (OpenCode and Codex `enabled = false`), where the agent does not connect at all.

Inputs:
  DATASET_DIR           the dataset folder (local file names, e.g. server_list.json)
  CONFIG_HARVEST_JSONL  output of config_harvest.py (one tools/list per project config)
  GROUPS_DIR            <agent>_groups.jsonl, the repair groups of each agent (built for RQ2/RQ3)
  WORK_ROOT             folder with one work folder per agent (WORK below), each holding clones/<owner>__<repo>
  MAPFIX_DIR            folder with repair.py and the option tables that this check used: tool_fate_table.jsonl,
                        switches.json, switch_tools.jsonl (the earlier, hand-written option lists; see MANIFEST)
Writes GROUPS_DIR/enabled_by_project.json (one row per group with a finding) and DATASET_DIR/enabled_tools.jsonl
(server, repo, agent, tool or "*", reason; staged as study/rq1/data/enabled_tools.jsonl), which step6_loaded.py reads.
Usage: python3 enabled_check.py DATASET_DIR CONFIG_HARVEST_JSONL GROUPS_DIR WORK_ROOT MAPFIX_DIR   (Python 3.11+)
"""
import collections, json, os, sys, tomllib

data, harvest_path = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
groups_dir, work_root, FT = (os.path.abspath(a) for a in sys.argv[3:6])
sys.path.insert(0, FT)
import repair  # noqa: E402

servers, remote = repair.load_servers(data, os.path.join(FT, "tool_fate_table.jsonl"), os.path.join(FT, "switches.json"),
                                      os.path.join(FT, "switch_tools.jsonl"))
WORK = {"claude": "rq3oa-work", "cursor": "rq3cu-work", "copilot": "rq3cp-work", "opencode": "rq3oc-work", "codex": "rq3cx-work"}
OWN = {"claude": (".mcp.json",), "cursor": (".cursor/mcp.json",), "copilot": (".vscode/mcp.json",),
       "opencode": ("opencode.json", "opencode.jsonc"), "codex": (".codex/config.toml",)}
DATASET_AGENT = {"copilot": "vscode"}
HONOURS_ENABLED = {"opencode", "codex"}                       # clients that read `enabled = false` on a server entry
started = collections.defaultdict(list)
for r in map(json.loads, open(harvest_path)):
    started[(r["agent"], r["group"])].append(r)


def entries(clone, agent, alias, sid):
    res = []
    for f in repair.project_files(clone):
        rel = f.replace(os.sep, "/")
        if not rel.endswith(OWN[agent]):
            continue
        if agent == "codex":
            try:
                e = tomllib.loads(open(os.path.join(clone, f), encoding="utf-8", errors="replace").read()).get("mcp_servers", {}).get(alias)
            except tomllib.TOMLDecodeError:
                e = None
        else:
            c = repair.find_conn(repair.read_connections(clone, [f], servers, remote), alias)
            e = c.entry if c is not None and c.sid == sid else None
        if e is not None:
            res.append((rel, e))
    return res


rows, drops = [], []
for agent in WORK:
    for g in map(json.loads, open(os.path.join(groups_dir, f"{agent}_groups.jsonl"))):
        srv = servers[g["package"]]
        clone = os.path.join(work_root, WORK[agent], "clones", g["repo"].replace("/", "__"))
        found = entries(clone, agent, g["alias"], g["package"])
        stale = sorted({s["tool"] for s in g["stale"]})
        off = agent in HONOURS_ENABLED and bool(found) and all(e.get("enabled") is False for _, e in found)
        loaded, how = set(), []
        if srv.switch:
            by_file = {r["config"]: r for r in started.get((agent, g["id"]), [])}
            for rel, e in found:
                table = repair.enabled_tools(repair.Connection("x", srv.sid, False, "", e), srv)
                r = by_file.get(rel)
                if r is not None and r["status"] == "ok":
                    names, src = set(r["tools"]), "real start"
                    if set(stale) & names != set(stale) & table:
                        how.append(f"{rel}: the switch table alone gives {sorted(set(stale) & table)}")
                else:
                    names, src = table, "switch table (real start: %s)" % (r["status"] if r else "not run")
                hit = sorted(set(stale) & names)
                if hit:
                    how.append(f"{rel}: {src}, {len(names)} tools loaded")
                loaded |= set(hit)
        if not loaded and not off:
            continue
        rows.append({"agent": agent, "group": g["id"], "repo": g["repo"], "server": g["server"], "package": g["package"], "units": g["units"],
                     "stale": stale, "stale_loaded": sorted(loaded), "server_switched_off": off, "evidence": how})
        a = DATASET_AGENT.get(agent, agent)
        if off:
            drops.append({"server": g["server"], "repo": g["repo"], "agent": a, "tool": "*",
                          "reason": "the project's config switches this server off for this agent (enabled: false)"})
        for t in sorted(loaded):
            drops.append({"server": g["server"], "repo": g["repo"], "agent": a, "tool": t,
                          "reason": "still loaded by the project's own configuration on the newest version"})
json.dump(rows, open(os.path.join(groups_dir, "enabled_by_project.json"), "w"), indent=1, ensure_ascii=False)
with open(os.path.join(data, "enabled_tools.jsonl"), "w") as f:
    for d in drops:
        f.write(json.dumps(d, ensure_ascii=False) + "\n")
for r in rows:
    print(r["agent"], r["group"], r["repo"], f"{len(r['stale_loaded'])}/{len(r['stale'])} stale names loaded", r["stale_loaded"],
          "SERVER OFF" if r["server_switched_off"] else "", r["evidence"])
print(len(rows), "groups,", len(drops), "rows in enabled_tools.jsonl")
