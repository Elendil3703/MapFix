"""RQ3.1 with the project's own agent, step 2: run records and task material
for the units of one agent (make_units.py → data/units.jsonl).

Per unit: the server alias (as the project's references write it, else the
name its MCP configuration gives the server, the agent's own config first),
the versions on the server's main line (new = newest; old = the newest
earlier version that lists every old tool of the unit, else the one listing
most), and the RQ1 class and targets. Same rules as
rq2_experiment/select_projects.py, applied to one unit instead of a project.

Task material (as rq2_experiment/make_task_inputs.py): the unit's file from
the shallow clone (WORK_DIR/clones, else WORK_DIR/files), the old tool the
task aims at (the first of the unit's old tools still in the file and in the
old version), its description and schema, and 40 lines around it. A unit
whose file no longer holds any of its old tools is marked unusable.

Writes data/<agent>_units.jsonl (no file text) and WORK_DIR/task_inputs.jsonl
(outside the project: file excerpts).
Usage: python3 prepare_units.py DATASET_DIR WORK_DIR AGENT
"""
import collections, json, os, re, sys

ds, work, agent = sys.argv[1:4]
here = os.path.dirname(os.path.abspath(__file__))
CONFIG = {"claude": ".mcp.json", "cursor": ".cursor/mcp.json", "vscode": ".vscode/mcp.json",
          "codex": ".codex/config.toml", "opencode": "opencode.json"}


def slug(sid):
    return re.sub(r"[^\w.-]+", "_", sid)


sel = json.load(open(os.path.join(ds, "server_list.json")))
package_of = {x["server"]: x["server"] for x in sel["local"]} | {x["server"]: x["package"] for x in sel["remote"]}
mainline = collections.defaultdict(list)
for p in map(json.loads, open(os.path.join(ds, "version_pairs.jsonl"))):
    if not mainline[p["server"]]:
        mainline[p["server"]].append(p["from"])
    mainline[p["server"]].append(p["to"])
lists_cache = {}


def tool_lists(pkg):
    if pkg not in lists_cache:
        best = {}
        for r in map(json.loads, open(os.path.join(ds, "tools", slug(pkg) + ".jsonl"))):
            if r["status"] == "ok" or r["version"] not in best:
                best[r["version"]] = r
        lists_cache[pkg] = {v: {t["name"]: t for t in r["tools"]} for v, r in best.items() if r["status"] == "ok"}
    return lists_cache[pkg]


ref_alias = {}
for r in map(json.loads, open(os.path.join(ds, "step6_stale_loaded.jsonl"))):
    if r["alias"]:
        ref_alias.setdefault((r["server"], r["repo"], r["path"]), r["alias"])
        ref_alias.setdefault((r["server"], r["repo"]), r["alias"])
config_alias = {}
for e in map(json.loads, open(os.path.join(ds, "entries.jsonl"))):
    if e.get("server") and e.get("alias"):
        key = (e["server"], e["repo"])
        if key not in config_alias or e["path"] == CONFIG[agent]:
            config_alias[key] = e["alias"]


def kind_of(path):
    if path.endswith((".json", ".toml")):
        return "settings", None
    m = re.search(r"\.opencode/agents?/(.+)\.md$", path)  # OpenCode names an agent by its file
    if m:
        return "agent", m.group(1).rsplit("/", 1)[-1]
    m = re.search(r"\.claude/agents/(.+)\.md$", path)
    if m:
        return "subagent", m.group(1).rsplit("/", 1)[-1]
    m = re.search(r"\.github/agents/([^/]+?)\.(?:agents?\.)?md$", path)
    if m:
        return "agent", m.group(1)
    m = re.search(r"\.(?:claude|agents|codex|cursor|github|opencode)/skills/([^/]+)/", path)
    if m:
        return "skill", m.group(1)
    m = re.search(r"\.claude/commands/(.+)\.md$", path)
    if m:
        return "command", m.group(1).replace("/", ":")
    return "instructions", None


def frontmatter_name(text):
    m = re.match(r"---\n(.*?)\n---", text, re.S)
    n = re.search(r"^name:\s*['\"]?([^'\"\n]+)", m.group(1), re.M) if m else None
    return n.group(1).strip() if n else None


def read(repo, path):
    for base in ("clones", "files"):
        fp = os.path.join(work, base, repo.replace("/", "__"), path)
        if os.path.isfile(fp):
            return open(fp, encoding="utf-8", errors="replace").read()
    return ""


units = [u for u in map(json.loads, open(os.path.join(here, "data", "units.jsonl"))) if u["agent"] == agent]
out = open(os.path.join(here, "data", ("copilot" if agent == "vscode" else agent) + "_units.jsonl"), "w")
inp = open(os.path.join(work, "task_inputs.jsonl"), "w")
usable = 0
for u in units:
    pkg = package_of[u["server"]]
    lists = tool_lists(pkg)
    line = [v for v in mainline[pkg] if v in lists]
    new = line[-1]
    best, _, old = max((sum(t in lists[v] for t in u["old_tools"]), i, v) for i, v in enumerate(line[:-1]))
    alias = ref_alias.get((u["server"], u["repo"], u["path"])) or config_alias.get((u["server"], u["repo"])) \
        or ref_alias.get((u["server"], u["repo"]))
    rec = {**{k: u[k] for k in ("id", "server", "repo", "agent", "position", "class", "path", "old_tools", "targets")},
           "package": pkg, "alias": alias, "old": old, "new": new, "old_lists_all": best == len(u["old_tools"]),
           "stale": [{"tool": t, "class": u["class"], "targets": u["targets"]} for t in u["old_tools"]]}
    text = read(u["repo"], u["path"])
    tool = next((t for t in u["old_tools"] if t in text and t in lists[old]), None)
    if tool is None or not alias:
        rec["usable"] = False
        inp.write(json.dumps({"id": u["id"], "usable": False}) + "\n")
    else:
        rec["usable"] = True
        usable += 1
        lines = text.splitlines()
        at = next(i for i, l in enumerate(lines) if tool in l)
        kind, name = kind_of(u["path"])
        if kind in ("subagent", "agent") and agent != "opencode":
            name = frontmatter_name(text) or name
        t = lists[old][tool]
        inp.write(json.dumps({
            "id": u["id"], "usable": True, "server": u["server"], "alias": alias, "position": u["position"],
            "path": u["path"], "file_kind": kind, "name": name, "tool": tool,
            "tool_description": (t.get("description") or "")[:1500], "tool_schema": t.get("inputSchema"),
            "excerpt": "\n".join(lines[max(0, at - 20):at + 20]),
            "other_stale_tools": [x for x in u["old_tools"] if x != tool][:10]}, ensure_ascii=False) + "\n")
    out.write(json.dumps(rec, ensure_ascii=False) + "\n")
print(len(units), "units,", usable, "usable")
