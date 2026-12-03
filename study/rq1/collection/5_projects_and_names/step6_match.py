"""Paper Section 3, Step 5 (name extraction, part 3): find hard-coded tool names in the downloaded agent files.

For every sampled (server, project) pair, look in the project's agent files
(step6_fetch.py) for the tool names the server has ever had (any probed version in
tools/; remote servers use the package that stands in for them), written the
way each agent writes them. The server part must match the name the project
gave the server in its MCP configuration (the alias in entries.jsonl,
compared without case and punctuation):

  claude    mcp__<alias>__<tool>           (settings, hooks, subagents, skills,
                                            commands, CI --allowedTools)
  cursor    Mcp(<alias>:<tool>)            (.cursor/cli.json, permissions.json)
  opencode  <alias>_<tool>                 (opencode.json permission/tools, agents)
  vscode    <alias>/<tool>, #tool:<tool>   (prompt and agent files)
  codex     enabled_tools / disabled_tools / tools.<tool> under
            [mcp_servers.<alias>]          (.codex/config.toml)
  mcp_list  a quoted tool name in the server's block of an MCP config file
            (allow lists such as alwaysAllow / autoApprove)
  prose     the bare tool name in instruction text (CLAUDE.md, AGENTS.md,
            rules, skill and agent bodies); only names with _ - . or an
            inner capital letter, which are unlikely to be ordinary words;
            these are candidates checked by two agent coders later
A whole-server pattern (mcp__<alias>__*, Mcp(<alias>:*), <alias>_*,
<alias>/*) is recorded with tool "*": it does not break when a tool changes.

Each reference records whether the tool is in the server's newest main-line
version (version_pairs.jsonl, as in RQ1) and whether RQ1 found it removed
(rq1_coded.jsonl).

Writes OUT (one row per server, project, file, form and tool; no file text).
Usage: python3 step6_match.py DATA_DIR INDEX RAW_DIR OUT   (Python 3.10+)
"""
import collections, json, os, re, sys

data, index, raw, out = sys.argv[1:5]


def slug(sid):
    return re.sub(r"[^\w.-]+", "_", sid)


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


sel = json.load(open(os.path.join(data, "server_list.json")))
package_of = {x["server"]: x["package"] for x in sel["remote"]}
history, latest = {}, {}
mainline = {}  # newest main-line version (version_pairs.jsonl): a maintenance release published later is not it
for line in open(os.path.join(data, "version_pairs.jsonl")):
    p = json.loads(line)
    mainline[p["server"]] = p["to"]
for sid in [x["server"] for x in sel["local"]] + list(package_of.values()):
    p = os.path.join(data, "tools", slug(sid) + ".jsonl")
    best = {}
    for line in open(p):
        r = json.loads(line)
        if r["status"] == "ok":
            best[r["version"]] = r
    if not best:
        continue
    history[sid] = {t["name"] for r in best.values() for t in r["tools"]}
    newest = best.get(mainline.get(sid)) or max(best.values(), key=lambda r: r["published"])
    latest[sid] = {t["name"] for t in newest["tools"]}
removed = collections.defaultdict(set)
for line in open(os.path.join(data, "rq1_coded.jsonl")):
    r = json.loads(line)
    removed[r["server"]].add(r["tool"])

aliases = collections.defaultdict(set)
for line in open(os.path.join(data, "entries.jsonl")):
    r = json.loads(line)
    if r["server"] and r.get("alias"):
        aliases[(r["server"], r["repo"])].add(r["alias"])
files = collections.defaultdict(list)
for line in open(index):
    r = json.loads(line)
    if r["fetched"]:
        files[r["repo"]].append(r)
DISTINCT = re.compile(r"[_.\-]|[a-z][A-Z]")
TOOLCHARS = r"[A-Za-z0-9_.\-]"


def refs(text, loc, agent, al, names):
    """(form, alias, tool) found in one file for one server."""
    found = set()
    an = {norm(a) for a in al}

    def tool_ok(t):
        return t == "*" or t in names

    for m in re.finditer(r"mcp__([A-Za-z0-9_.\-]+?)__(\*|" + TOOLCHARS + r"+)", text):
        if norm(m.group(1)) in an and tool_ok(m.group(2)):
            found.add(("claude", m.group(1), m.group(2)))
    for m in re.finditer(r"Mcp\(\s*([^:()\s]+)\s*:\s*([^)\s]+)\s*\)", text):
        if norm(m.group(1)) in an and tool_ok(m.group(2)):
            found.add(("cursor", m.group(1), m.group(2)))
    for a in al:
        ea = re.escape(a)
        for m in re.finditer(r"(?<![A-Za-z0-9_\-])" + ea + r"_(\*|" + TOOLCHARS + r"+)", text):
            if tool_ok(m.group(1)) and (agent in ("opencode", "all") or loc in ("config", "agent")):
                found.add(("opencode", a, m.group(1)))
        for m in re.finditer(r"(?<![A-Za-z0-9_\-])" + ea + r"/(\*|" + TOOLCHARS + r"+)", text):
            if tool_ok(m.group(1)) and agent in ("vscode", "all"):
                found.add(("vscode", a, m.group(1)))
        if agent == "codex" and loc == "config":
            sec = re.search(r"^\[mcp_servers\.[\"']?" + ea + r"[\"']?(?:\.[^\]]*)?\]\s*$(.*?)(?=^\[mcp_servers\.(?![\"']?" + ea + r")|\Z)",
                            text, re.M | re.S)
            if sec:
                block = sec.group(0)
                for t in names:
                    if re.search(r"[\"']" + re.escape(t) + r"[\"']", block) or re.search(r"\.tools\." + re.escape(t) + r"\]", block):
                        found.add(("codex", a, t))
    if agent == "vscode":
        for m in re.finditer(r"#tool:(" + TOOLCHARS + r"+)", text):
            if m.group(1) in names:
                found.add(("vscode", "", m.group(1)))
    if loc == "mcp_config":
        for t in names:
            if len(t) > 3 and re.search(r"[\"']" + re.escape(t) + r"[\"']", text):
                found.add(("mcp_list", "", t))
    if loc in ("instructions", "skill", "subagent", "command", "rules", "prompt", "agent"):
        taken = {t for _, _, t in found}
        for t in names:
            if t not in taken and DISTINCT.search(t) and \
                    re.search(r"(?<![A-Za-z0-9_\-])" + re.escape(t) + r"(?![A-Za-z0-9_\-])", text):
                found.add(("prose", "", t))
    return found


sample = [json.loads(l) for l in open(os.path.join(data, "sample_projects.jsonl"))]
n = 0
with open(out, "w") as f:
    for pair in sample:
        sid, repo = pair["server"], pair["repo"]
        hist_id = package_of.get(sid, sid)
        names = history.get(hist_id, set())
        al = aliases.get((sid, repo), set())
        for fl in files.get(repo, []):
            text = open(os.path.join(raw, fl["key"] + ".txt"), encoding="utf-8", errors="replace").read()
            for form, alias, tool in sorted(refs(text, fl["location"], fl["agent"], al, names)):
                f.write(json.dumps({"server": sid, "repo": repo, "path": fl["path"], "agent": fl["agent"],
                                    "location": fl["location"], "form": form, "alias": alias, "tool": tool,
                                    "in_latest": tool == "*" or tool in latest.get(hist_id, set()),
                                    "removed_in_rq1": tool in removed.get(hist_id, set())}) + "\n")
                n += 1
print(n, "references written")
