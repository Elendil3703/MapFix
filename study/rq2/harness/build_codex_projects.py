"""RQ3 with Codex, step 2: turn each unit into a runnable test project.

As rq2_experiment/build_projects.py, for what Codex reads. The tree is the
repository's shallow clone without any .codex/config.toml or .mcp.json (they
can hold keys and start third-party commands). From the project's own
.codex/config.toml, in the folder Codex starts in, two things are kept:
  - settings.json: the studied server's tool rules (tools.<name>.approval_mode,
    enabled_tools, disabled_tools, default_tools_approval_mode), which run_codex.py
    puts on the stand-in server, as Claude Code's rules go in with --settings;
  - config_scrubbed.toml: the file's mcp_servers with values that could be
    credentials taken out. The repair runs (paper RQ3) put it back so the agent sees
    and can edit it. Codex does not load it: the run folder is not trusted.
Hooks and execpolicy rules are turned off by run_codex.py.

Codex finds skills and AGENTS.md from the folder it starts in up to the
repository root: a unit in X/.agents/ or X/.codex/ starts in X (root).

Writes WORK_DIR/projects/<id>/tree/, settings.json, root and, when the project
has one, config_scrubbed.toml and config_at (where it goes back). Needs Python 3.11+ (tomllib).
Usage: python3.12 -I build_codex_projects.py UNITS WORK_DIR
"""
import json, os, re, shutil, sys, tomllib

units, work = sys.argv[1:3]
SECRET = re.compile(r"(?i)key|token|secret|passw|bearer|auth")
HIDE = {"env", "headers", "http_headers", "env_http_headers", "http_headers_helper"}
NAMES = {"enabled_tools", "disabled_tools", "tools"}  # tool names and their rules: what the repair runs are about


def scrub(v):
    if isinstance(v, dict):
        return {k: ("<redacted>" if k.lower() in HIDE else x if k in NAMES else scrub(x)) for k, x in v.items()}
    if isinstance(v, list):
        out, hide = [], False
        for x in v:
            hide_this = isinstance(x, str) and (hide or (SECRET.search(x) and "=" in x) or re.fullmatch(r"[\w-]{24,}", x))
            out.append("<redacted>" if hide_this else scrub(x))
            hide = isinstance(x, str) and x.startswith("-") and bool(SECRET.search(x))
        return out
    if isinstance(v, str):
        v = re.sub(r"://[^/@\s]+@", "://", v)
        return re.sub(r"\?.*$", "", v) if v.startswith("http") else v
    return v


def key(k):
    return k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else json.dumps(k)


def scalar(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, list):
        return "[" + ", ".join(scalar(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{key(k)} = {scalar(x)}" for k, x in v.items()) + "}"
    return json.dumps(v, ensure_ascii=False)


def dump(d, prefix=""):
    plain = [f"{key(k)} = {scalar(v)}" for k, v in d.items() if not isinstance(v, dict)]
    text = (f"[{prefix}]\n" if prefix and plain else "") + "".join(x + "\n" for x in plain) + ("\n" if plain else "")
    for k, v in d.items():
        if isinstance(v, dict):
            text += dump(v, f"{prefix}.{key(k)}" if prefix else key(k))
    return text


inputs = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(work, "task_inputs.jsonl"))}
for line in open(units):
    p = json.loads(line)
    if not p["usable"]:
        continue
    primary = inputs[p["id"]]["path"]
    m = re.match(r"(.*?)\.(?:agents|codex)/", primary)
    start = m.group(1) if m else (os.path.dirname(primary) + "/" if "/" in primary else "")
    src = os.path.join(work, "clones", p["repo"].replace("/", "__"))
    dest = os.path.join(work, "projects", p["id"])
    tree = os.path.join(dest, "tree")
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(tree)
    cfg = {}
    for root, _, files in os.walk(src):
        for name in files:
            full = os.path.join(root, name)
            rel = os.path.relpath(full, src)
            if rel in (start + ".codex/config.toml", ".codex/config.toml") and (not cfg or rel.startswith(start or " ")):
                try:
                    cfg, cfg_at = tomllib.load(open(full, "rb")), rel  # Codex reads every .codex/ from the start folder up
                except ValueError:
                    pass
            if name == ".mcp.json" or rel.endswith(".codex/config.toml"):
                continue
            os.makedirs(os.path.dirname(os.path.join(tree, rel)), exist_ok=True)
            shutil.copyfile(full, os.path.join(tree, rel))
    servers = cfg.get("mcp_servers") or {}
    own = servers.get(p["alias"]) or {}
    tools = own.get("tools") or {}
    rules = {"approve": sorted(t for t, r in tools.items() if isinstance(r, dict) and r.get("approval_mode") == "approve"),
             "other_modes": {t: r.get("approval_mode") for t, r in tools.items() if isinstance(r, dict) and r.get("approval_mode") != "approve"},
             "enabled_tools": own.get("enabled_tools"), "disabled_tools": own.get("disabled_tools"),
             "default_tools_approval_mode": own.get("default_tools_approval_mode")}
    json.dump({"permissions": rules, "hooks": {}}, open(os.path.join(dest, "settings.json"), "w"), indent=1)
    if servers:
        open(os.path.join(dest, "config_scrubbed.toml"), "w").write(dump({"mcp_servers": scrub(servers)}))
        open(os.path.join(dest, "config_at"), "w").write(cfg_at)
    open(os.path.join(dest, "root"), "w").write(start)
    print(p["id"], p["alias"], repr(start), sum(len(f) for _, _, f in os.walk(tree)), "files", {k: v for k, v in rules.items() if v}, "config" if servers else "")
