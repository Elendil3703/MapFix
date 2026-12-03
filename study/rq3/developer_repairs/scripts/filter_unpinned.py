"""Keep only the timeline rows of pairs that do not pin an exact server version.

A stale reference needs an unpinned project (HTML, RQ2 definition), so RQ3.3 is
rerun on these rows. The pin is the step 4 sample's (strictest across the
project's configs, as in Q2.1). A pair that switched to an exact version only
after it was exposed (FULL_REPAIRS, from analyze.py on the full timelines) was
unpinned while its references were stale, so it is kept. RQ3.4 (pin-backs)
still uses the full timelines. DEFAULT_OFF_CHECK (optional,
dataset/default_off_check.jsonl): pairs whose "default-off" tools the project
turns on, or where this cannot be told from the repository, are dropped too.
With a sixth argument "loaded", a reference row is kept only when an agent that
reads its file has the server in the project's MCP config (the rule of
dataset/step6_loaded.py: the file's agent by folder as in step6_summary.py,
AGENTS.md read by all five agents, other shared files by none).
With a seventh argument ENABLED_TOOLS (dataset/enabled_tools.jsonl) a reference row is also
dropped when, for every agent that reads its file, the project's own configuration still loads the tool or
switches the server off (the per-tool rule of dataset/step6_loaded.py; the project's current config is used).
Usage: python3 filter_unpinned.py SAMPLE_PROJECTS TIMELINES OUT FULL_REPAIRS [DEFAULT_OFF_CHECK [loaded [ENABLED_TOOLS]]]

Reference copy (replication package). It reads the dataset under its local file names: sample_projects.jsonl =
dataset/projects.jsonl, rq1_coded.jsonl = dataset/removed_tools.jsonl, server_list.json = dataset/servers.json,
version_pairs.jsonl = dataset/updates.jsonl, tools/<package>.jsonl = dataset/tool_lists/<package>.jsonl.gz. The
history scan clones public repositories; its intermediate outputs (timelines, snippets, coding items) hold repository
text and are not released. The case-level results are in ../results/ and are read by ../../reproduce_tables.py.
"""
import json, sys

sample, timelines, out, full = sys.argv[1:5]
later = {(p["server"], p["repo"]) for p in json.load(open(full))["pinned_exact_after_removal"] if p["after_exposure"]}
exact = {(r["server"], r["repo"]) for r in map(json.loads, open(sample)) if r["pin"] == "exact"} - later
if len(sys.argv) > 5:
    exact |= {(r["server"], r["repo"]) for r in map(json.loads, open(sys.argv[5])) if r["status"] != "off"}
loaded = len(sys.argv) > 6 and sys.argv[6] == "loaded"
cfg = {(r["server"], r["repo"]): set(r["agents"]) for r in map(json.loads, open(sample))}
FOLDERS = (("/.claude/", "claude"), ("/.cursor/", "cursor"), ("/.cursorrules", "cursor"),
           ("/.github/", "vscode"), ("/.vscode/", "vscode"), ("/.codex/", "codex"), ("/.agents/", "codex"),
           ("/.opencode/", "opencode"), ("/opencode.json", "opencode"), ("/.mcp.json", "claude"),
           ("/CLAUDE.md", "claude"), ("/CLAUDE.local.md", "claude"))


def readers(path):
    p = "/" + path
    for k, a in FOLDERS:
        if k in p:
            return {a}
    return {"claude", "cursor", "vscode", "codex", "opencode"} if p.endswith("/AGENTS.md") else set()


on = set()
if len(sys.argv) > 7:
    on = {(x["server"], x["repo"], x["agent"], x["tool"]) for x in map(json.loads, open(sys.argv[7]))}


def still_loaded(r):
    who = readers(r["path"]) & cfg.get((r["server"], r["repo"]), set())
    return bool(who) and all((r["server"], r["repo"], a, r.get("tool")) in on or (r["server"], r["repo"], a, "*") in on for a in who)


kept = dropped = 0
with open(out, "w") as f:
    for line in open(timelines):
        r = json.loads(line)
        if (r["server"], r["repo"]) in exact or (loaded and r.get("kind") != "pin"
                                                  and not readers(r["path"]) & cfg.get((r["server"], r["repo"]), set())) \
                or (on and r.get("kind") != "pin" and still_loaded(r)):
            dropped += 1
            continue
        f.write(line)
        kept += 1
print(json.dumps({"exact_pairs": len(exact), "kept_pinned_later": len(later), "rows_kept": kept, "rows_dropped": dropped}))
