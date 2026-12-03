"""Derive the two compact inputs that study/rq1/reproduce_tables.py uses for paper Section 3, Steps 1, 2, 3
and 5, from collection outputs that are not published.

  data/config_repos.jsonl.gz   one row per repository found in Step 1 or parsed in Step 2:
                               repo, in_step1 (true when the repository has an MCP configuration file that
                               an agent reads, outside forks, templates and personal OpenCode configs, as in
                               stats.py), servers (the public third-party servers it declares, from
                               entries.jsonl). The 49 studied servers keep their ids; every other server id
                               is replaced by an opaque "other:<n>", because many of them are private hosts
                               and one embeds an API key.
  data/agent_files.jsonl.gz    one row per agent file listed in Step 5 (step6_index.jsonl): repo, path, agent,
                               location, fetched (false for the 3 files that failed to download).

Inputs (DATA_DIR, local names): repos.jsonl (Step 1), entries.jsonl (Step 2), server_list.json,
step6_index.jsonl (Step 5).
Usage: python3 make_compact_inputs.py DATA_DIR OUT_DIR
"""
import collections, gzip, json, os, re, sys

data, out = sys.argv[1], sys.argv[2]
CONFIG_PATH = {"claude": r"(^|/)\.mcp\.json$", "cursor": r"(^|/)\.cursor/mcp\.json$",
               "vscode": r"(^|/)\.vscode/mcp\.json$", "codex": r"(^|/)\.codex/config\.toml$",
               "opencode": r"(^|/)opencode\.jsonc?$"}
GLOBAL_PATH = r"(^|/)(\.config|dot_config)/opencode/"
cfg = set()
for line in open(os.path.join(data, "repos.jsonl")):
    m = json.loads(line)
    if m.get("found") and not m.get("isFork") and not m.get("isTemplate") \
            and re.search(CONFIG_PATH[m["client"]], m["path"]) and not re.search(GLOBAL_PATH, m["path"]):
        cfg.add(m["repo"])
sel = json.load(open(os.path.join(data, "server_list.json")))
chosen = {x["server"] for x in sel["local"] + sel["remote"]}
per, parsed = collections.defaultdict(set), set()
for line in open(os.path.join(data, "entries.jsonl")):
    r = json.loads(line)
    parsed.add(r["repo"])
    if r["server"]:
        per[r["repo"]].add(r["server"])
others = sorted({s for v in per.values() for s in v} - chosen)
opaque = {s: f"other:{i + 1}" for i, s in enumerate(others)}
with gzip.open(os.path.join(out, "config_repos.jsonl.gz"), "wt") as f:
    for repo in sorted(cfg | parsed):
        f.write(json.dumps({"repo": repo, "in_step1": repo in cfg,
                            "servers": sorted(s if s in chosen else opaque[s] for s in per.get(repo, ()))}) + "\n")
with gzip.open(os.path.join(out, "agent_files.jsonl.gz"), "wt") as f:
    for line in open(os.path.join(data, "step6_index.jsonl")):
        r = json.loads(line)
        f.write(json.dumps({k: r[k] for k in ("repo", "path", "agent", "location", "fetched")}) + "\n")
