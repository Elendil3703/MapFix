"""RQ3 with OpenCode, step 2: turn each unit into a runnable test project.

As build_copilot_projects.py, for what OpenCode reads. OpenCode loads a project's config, plugins
and custom tools with no trust step, so the tree leaves out, wherever they sit: MCP configuration
files, .env files, plugin and custom tool folders, .opencode/package.json (it starts `bun install`),
and the files other clients run or keep keys in (hooks, .claude/settings*.json, .cursor/, .codex/).

opencode.json and opencode.jsonc keep only permission, tools, agent, default_agent and local
instructions. Everything else can start code, reach the network or move the model (mcp, plugin,
formatter, lsp, provider, model, share, ...). Agent files lose `model:`, so every run stays on the
run's model. The rules for the shell, the web, outside folders and `*` are removed from agent
files and from the kept config, because an agent's own rules come after the run's deny rules and
the last match wins (placeholder test). OpenCode adds "$schema" to the config it reads,
so the tree has it already and the run's diff stays clean.

check_agents() asks OpenCode itself, offline, for each agent's rules and stops if any of them
would allow the shell, the web or outside folders.

Writes WORK_DIR/projects/<id>/tree/, root and agent (the agent a run selects, if the unit's file
is a primary agent) and WORK_DIR/stripped.jsonl (what was removed, no file text).
Usage: python3 -I build_opencode_projects.py UNITS WORK_DIR
"""
import json, os, re, shutil, subprocess, sys

units, work = sys.argv[1:3]
DROP_NAMES = {".mcp.json", "mcp.json", "mcp-config.json", "mcp_config.json", "hooks.json"}
DROP_PATH = re.compile(r"(^|/)(\.env(\.[^/]*)?$|\.opencode/(plugins?|tools?|node_modules)/|\.opencode/(package\.json|package-lock\.json|bun\.lockb?|\.gitignore)$|"
                       r"\.github/hooks/|\.claude/settings[^/]*\.json$|\.claude/hooks/|\.github/copilot/settings[^/]*\.json$|\.copilot/|\.cursor/|\.codex/)")
KEEP_ENV = re.compile(r"\.env\.(example|sample|template)$")
CONFIG = {"opencode.json", "opencode.jsonc"}
AGENT_MD = re.compile(r"(^|/)\.opencode/(agents?|modes?)/.*\.md$")
FRONT = re.compile(r"\A(---\r?\n)(.*?)(\r?\n---)", re.S)
KEEP_KEYS = {"permission", "tools", "agent", "default_agent", "instructions"}
BLOCKED = {"*", "bash", "webfetch", "websearch", "external_directory"}


def parse_jsonc(text):
    """JSON with comments and trailing commas; strings are left alone"""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
        elif text.startswith("/*", i):
            i = text.index("*/", i) + 2
        else:
            out.append(c)
            i += 1
    return json.loads(re.sub(r",(\s*[}\]])", r"\1", "".join(out)))


def clean_rules(d):
    """the permission or tools mapping without rules for the shell, the web and outside folders"""
    return {k: v for k, v in d.items() if k not in BLOCKED} if isinstance(d, dict) else {}


def clean_agent(a):
    a = {k: v for k, v in a.items() if k != "model"}
    for key in ("permission", "tools"):
        if key in a:
            a[key] = clean_rules(a[key])
    return a


def no_outside(x):
    """the config without values that read the environment or a file outside the project when loaded"""
    if isinstance(x, dict):
        return {k: no_outside(v) for k, v in x.items()}
    if isinstance(x, list):
        return [no_outside(v) for v in x]
    if isinstance(x, str) and any(k == "env" or re.match(r"[~/]|.*\.\.", v) for k, v in re.findall(r"\{(env|file):([^}]*)\}", x)):
        return ""
    return x


def clean_config(text):
    cfg = parse_jsonc(text)
    kept = {"$schema": "https://opencode.ai/config.json"}
    for k in KEEP_KEYS & set(cfg):
        kept[k] = cfg[k]
    for key in ("permission", "tools"):
        if key in kept:
            kept[key] = clean_rules(kept[key])
    if "agent" in kept:
        kept["agent"] = {n: clean_agent(a) for n, a in kept["agent"].items() if isinstance(a, dict)}
    if "instructions" in kept:
        kept["instructions"] = [x for x in kept["instructions"] if not re.match(r"(?i)[a-z][a-z0-9+.-]*://|[~/]|\.\.", x)]
    return json.dumps(no_outside(kept), indent=2, ensure_ascii=False) + "\n"


def clean_front(text):
    """the agent file without `model:` and without blocked rules under permission: and tools:"""
    m = FRONT.match(text)
    if not m:
        return text
    keep, section, drop_nested, first = [], None, None, None
    for line in m.group(2).split("\n"):
        indent = len(line) - len(line.lstrip(" \t"))
        key = re.match(r"""\s*["']?([^"':\s]+)["']?\s*:""", line)
        name = key.group(1) if key else None
        if drop_nested is not None:
            if line.strip() and indent > drop_nested:
                continue
            drop_nested = None
        if indent == 0 and line.strip():
            section, first = name, None
            if name == "model":
                continue
            if name in ("permission", "tools") and re.search(r":\s*\S", line.split("#")[0]):
                keep.append(f"{name}: {{}}")  # an inline mapping: its rules are not checked one by one
                continue
        elif section in ("permission", "tools") and line.strip():
            first = indent if first is None else first
            if indent == first and name in BLOCKED:  # only a rule of the section itself, not `task: {"*": ...}`
                drop_nested = indent
                continue
        keep.append(line)
    for i, line in enumerate(keep):  # a section left empty would make the whole config invalid
        if re.match(r"(permission|tools):\s*(#.*)?$", line):
            rest = [x for x in keep[i + 1:] if x.strip() and not x.lstrip().startswith("#")]
            if not rest or not rest[0][0] in " \t":
                keep[i] = line.split(":")[0] + ": {}"
    return m.group(1) + "\n".join(keep) + m.group(3) + text[m.end():]


def check_agents(tree, start):
    """OpenCode's own rules for every agent of the project: the last match must deny"""
    top = os.path.join(work, "check_home")
    shutil.rmtree(top, ignore_errors=True)
    os.makedirs(top)
    run_dir = os.path.join(tree, start)
    content = {"permission": {"bash": "deny", "webfetch": "deny", "websearch": "deny", "external_directory": "deny"}}
    env = {k: v for k, v in os.environ.items() if not re.search(r"(?i)token|secret|api_?key|password", k)}
    env.update(PWD=run_dir, HOME=top, XDG_CONFIG_HOME=top + "/c", XDG_CACHE_HOME=top + "/ca", XDG_STATE_HOME=top + "/s",
               XDG_DATA_HOME=top + "/d", OPENCODE_DB=top + "/db.sqlite", OPENCODE_DISABLE_AUTOUPDATE="1", OPENCODE_CONFIG_CONTENT=json.dumps(content))
    git = lambda *a: subprocess.run(["git", "-C", tree, *a], capture_output=True, text=True)
    git("init", "-q")
    names = {"build", "plan", "general", "explore"}
    for d in ("agent", "agents", "mode", "modes"):
        for root, _, files in os.walk(os.path.join(tree, ".opencode", d)):
            names |= {f[:-3] for f in files if f.endswith(".md")}
    for name in sorted(names):
        r = subprocess.run(["opencode", "debug", "agent", name], cwd=run_dir, env=env, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        if f"Agent {name} not found" in r.stderr:  # turned off in its own file: it cannot run
            continue
        rules = json.loads(r.stdout)["permission"] if r.stdout.lstrip().startswith("{") else None
        assert rules is not None, (name, r.stdout[:300], r.stderr[:300])
        for perm in ("bash", "webfetch", "websearch"):
            last = [x for x in rules if x["permission"] in (perm, "*")][-1]
            assert last["action"] == "deny", (name, perm, last)
        last = [x for x in rules if x["permission"] in ("external_directory", "*") and x["pattern"] == "*"][-1]
        assert last["action"] == "deny", (name, "external_directory", last)
    shutil.rmtree(os.path.join(tree, ".git"), ignore_errors=True)
    shutil.rmtree(top, ignore_errors=True)
    return len(names)


inputs = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(work, "task_inputs.jsonl"))}
log = open(os.path.join(work, "stripped.jsonl"), "w")
for line in open(units):
    p = json.loads(line)
    if not p["usable"]:
        continue
    inp = inputs[p["id"]]
    primary = inp["path"]
    start = primary.split(".opencode/")[0] if ".opencode/" in primary else (os.path.dirname(primary) + "/" if "/" in primary else "")
    src = os.path.join(work, "clones", p["repo"].replace("/", "__"))
    dest = os.path.join(work, "projects", p["id"])
    tree = os.path.join(dest, "tree")
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(tree)
    dropped, cleaned = [], []
    for root, _, files in os.walk(src):
        for name in files:
            full = os.path.join(root, name)
            rel = os.path.relpath(full, src)
            if os.path.islink(full):
                continue
            if name in DROP_NAMES or (DROP_PATH.search(rel) and not KEEP_ENV.search(rel)):
                dropped.append(rel)
                continue
            target = os.path.join(tree, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            if name in CONFIG or AGENT_MD.search(rel):
                text = open(full, encoding="utf-8", errors="replace", newline="").read()
                clean = clean_config(text) if name in CONFIG else clean_front(text)
                cleaned.append(rel)
                open(target, "w", encoding="utf-8", newline="").write(clean)
                continue
            shutil.copyfile(full, target)
    open(os.path.join(dest, "root"), "w").write(start)
    agent = ""
    if inp.get("file_kind") == "agent":
        front = FRONT.match(open(os.path.join(tree, primary), encoding="utf-8", errors="replace").read())
        mode = re.search(r"^mode:\s*['\"]?(\w+)", front.group(2), re.M) if front else None
        agent = inp["name"] if not mode or mode.group(1) != "subagent" else ""
    open(os.path.join(dest, "agent"), "w").write(agent)
    assert inp["tool"] in open(os.path.join(tree, primary), encoding="utf-8", errors="replace").read(), p["id"]
    checked = check_agents(tree, start)
    log.write(json.dumps({"id": p["id"], "dropped": dropped, "cleaned": cleaned, "agents_checked": checked}) + "\n")
    print(p["id"], p["alias"], repr(start), repr(agent), "dropped", len(dropped), "cleaned", len(cleaned), "agents checked", checked)
