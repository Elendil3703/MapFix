"""The project's own MCP config entry for the studied server, made safe to put into a repair run
(MCP_STUB=1 in run_cursor.py, run_copilot.py, run_opencode.py; run_batch.py has its own copy for .mcp.json).

A repair that cannot see the MCP config cannot turn a switch on, while MapFix repairs the project with
its config (paper RQ4). So the repair run gets the agent's own config file back with one entry, the studied
server's: credentials taken out (env values, tokens in arguments, URL user parts and queries), switch values
kept (they are no credentials), and the start command replaced by the stand-in server's launcher, so the
real server never starts. The other servers of the file are left out for the same reason. A remote entry
(url) is written as the common `mcp-remote <url>` form behind the launcher.

entry(clone_dir, root, agent, alias) -> (relative path of the config file, the scrubbed entry without its
command) or (None, None); wrap(agent, alias, entry, launcher) -> the file content to write.
"""
import json, os, re

SECRET = re.compile(r"(?i)key|token|secret|passw|bearer|auth")
SWITCH_ENV = {"TASK_MASTER_TOOLS", "XCODEBUILDMCP_ENABLED_WORKFLOWS", "GITHUB_TOOLSETS", "ENABLED_TOOLS"}
FILES = {"cursor": (".cursor/mcp.json", "mcpServers"), "copilot": (".vscode/mcp.json", "servers"), "opencode": ("opencode.json", "mcp")}


def strip_jsonc(text):
    text = re.sub(r"(?m)^\s*//.*$", "", text)
    return re.sub(r",(\s*[}\]])", r"\1", text)


def scrub(v, name=""):
    if isinstance(v, dict):
        return {k: "<redacted>" if k.lower() in ("env", "environment", "headers") and isinstance(x, str)
                else {a: (y if a in SWITCH_ENV and isinstance(y, str) else "<redacted>") for a, y in x.items()}
                if k.lower() in ("env", "environment", "headers") and isinstance(x, dict)
                else scrub(x, k) for k, x in v.items()}
    if isinstance(v, list):
        res, hide = [], False
        for x in v:
            hide_this = hide or (isinstance(x, str) and (SECRET.search(x) and "=" in x or re.fullmatch(r"[\w-]{24,}", x)))
            res.append("<redacted>" if hide_this and isinstance(x, str) else scrub(x, name))
            hide = isinstance(x, str) and x.startswith("-") and bool(SECRET.search(x))
        return res
    if isinstance(v, str):
        v = re.sub(r"://[^/@\s]+@", "://", v)
        return re.sub(r"\?.*$", "", v) if v.startswith("http") else v
    return v


def entry(clone_dir, root, agent, alias):
    rel, key = FILES[agent]
    path = os.path.join(clone_dir, root, rel)
    if not os.path.isfile(path):
        return None, None
    try:
        cfg = json.loads(strip_jsonc(open(path, encoding="utf-8", errors="replace").read()))
    except ValueError:
        return None, None
    entries = cfg.get(key) or cfg.get("mcpServers") or {}
    norm = lambda a: re.sub(r"[^a-z0-9]", "_", str(a).lower())
    hits = [e for a, e in entries.items() if isinstance(e, dict) and (a == alias or norm(a) == norm(alias))]
    if not hits:
        return None, None
    e = scrub(hits[0])
    url = e.get("url") or e.get("serverUrl")
    cmd = e.get("command")
    args = list(e.get("args") or [])
    if isinstance(cmd, list):                                   # OpenCode: command is the whole argument list
        args = [str(x) for x in cmd[1:]] + args
    if url and not cmd:
        args = ["mcp-remote", url]
    rest = {k: v for k, v in e.items() if k not in ("command", "args", "url", "serverUrl", "type", "enabled", "tools")}
    return os.path.join(root, rel), {"args": args, **rest}


def wrap(agent, alias, e, launcher):
    key = FILES[agent][1]
    if agent == "opencode":
        body = {"type": "local", "command": [launcher] + e["args"], "enabled": True, **{k: v for k, v in e.items() if k != "args"}}
    elif agent == "copilot":
        body = {"type": "stdio", "command": launcher, **e}
    else:
        body = {"command": launcher, **e}
    return {key: {alias: body}}
