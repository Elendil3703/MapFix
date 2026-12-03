"""RQ3 with GitHub Copilot CLI, step 2: turn each unit into a runnable test project.

As build_cursor_projects.py, for what Copilot reads. Runs use --trust-folder, without
which project skills and agents do not load, and which also turns on project hooks and
project MCP servers (tested on placeholder projects). So the tree leaves out,
wherever they sit: MCP configuration files, .github/hooks/, .claude/settings*.json,
.claude/hooks/, .github/copilot/settings*.json, .copilot/ and .cursor/hooks.json.

A Markdown file can start a server too: 43 agent files declare `mcp-servers:` in their
front matter (npx, docker). Under the run that would start third-party code and bypass
the stand-in server, so the block is removed from every front matter under .github,
.claude and .agents. All 43 blocks hold only a command and `tools: ["*"]`, so no tool
name is lost; the script stops if any block names a studied tool, or if any is left.

Writes WORK_DIR/projects/<id>/tree/, root and agent (the agent a run selects, if the
unit's file is a custom agent) and WORK_DIR/stripped.jsonl (what was removed, no file text).
Usage: python3 -I build_copilot_projects.py UNITS WORK_DIR
"""
import json, os, re, shutil, sys

units, work = sys.argv[1:3]
DROP_NAMES = {".mcp.json", "mcp.json", "mcp-config.json", "mcp_config.json", "hooks.json"}
DROP_PATH = re.compile(r"(^|/)(\.github/hooks/|\.claude/settings[^/]*\.json$|\.claude/hooks/|\.github/copilot/settings[^/]*\.json$|\.copilot/|\.cursor/)")
AGENT_MD = re.compile(r"(^|/)\.(github|claude|agents)/.*\.md$")
FRONT = re.compile(r"\A(---\r?\n)(.*?)(\r?\n---)", re.S)
BLOCK_KEY = re.compile(r"^(mcp-servers|mcpServers|mcp_servers)\s*:", re.I)


def strip_block(text):
    """the file without the front matter's MCP server block, and the block"""
    m = FRONT.match(text)
    if not m:
        return text, ""
    keep, block, inside = [], [], False
    for line in m.group(2).split("\n"):
        if BLOCK_KEY.match(line):
            inside = True
            block.append(line)
        elif inside and (not line.strip() or line[0] in " \t"):
            block.append(line)
        else:
            inside = False
            keep.append(line)
    return m.group(1) + "\n".join(keep) + m.group(3) + text[m.end():], "\n".join(block)


inputs = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(work, "task_inputs.jsonl"))}
log = open(os.path.join(work, "stripped.jsonl"), "w")
for line in open(units):
    p = json.loads(line)
    if not p["usable"]:
        continue
    inp = inputs[p["id"]]
    primary = inp["path"]
    start = primary.split(".github/")[0] if ".github/" in primary else (os.path.dirname(primary) + "/" if "/" in primary else "")
    src = os.path.join(work, "clones", p["repo"].replace("/", "__"))
    dest = os.path.join(work, "projects", p["id"])
    tree = os.path.join(dest, "tree")
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(tree)
    dropped, stripped = 0, 0
    for root, _, files in os.walk(src):
        for name in files:
            full = os.path.join(root, name)
            rel = os.path.relpath(full, src)
            if os.path.islink(full):
                continue
            if name in DROP_NAMES or DROP_PATH.search(rel):
                dropped += 1
                continue
            os.makedirs(os.path.dirname(os.path.join(tree, rel)), exist_ok=True)
            if AGENT_MD.search(rel):
                text = open(full, encoding="utf-8", errors="replace", newline="").read()
                clean, block = strip_block(text)
                if block:
                    stripped += 1
                    assert not any(t["tool"] in block for t in p["stale"]), (p["id"], rel)
                    assert not strip_block(clean)[1], (p["id"], rel)
                    open(os.path.join(tree, rel), "w", encoding="utf-8", newline="").write(clean)
                    continue
            shutil.copyfile(full, os.path.join(tree, rel))
    open(os.path.join(dest, "root"), "w").write(start)
    agent = inp["name"] if inp.get("file_kind") == "agent" else ""
    open(os.path.join(dest, "agent"), "w").write(agent or "")
    assert inp["tool"] in open(os.path.join(tree, primary), encoding="utf-8", errors="replace").read(), p["id"]
    log.write(json.dumps({"id": p["id"], "dropped": dropped, "stripped": stripped}) + "\n")
    print(p["id"], p["alias"], repr(start), repr(agent), "dropped", dropped, "stripped", stripped)
