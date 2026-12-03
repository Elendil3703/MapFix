"""RQ3 with Codex: one run = one test project x one server version x one prompt.
As run_batch.py, for Codex CLI (codex exec) on the user's own login.

Fixed for every run: model MODEL at Standard speed, the project's folder as a
fresh git repository, the workspace-write sandbox (no network for what it runs),
only the mocked server plus workspace_server.py. Nothing from the repository
can run: the shell tools are off, so Codex reads through workspace_server.py and
edits with apply_patch, and hooks and execpolicy rules are off. The user's own
Codex config (plugins, memories, notify, MCP servers) is not loaded
(--ignore-user-config, which still uses the login), bundled skills are off,
web search is off, sessions are not saved (--ephemeral). The project's skills
and AGENTS.md load as usual. .codex/config.toml, in the folder only in repair
runs, is not loaded: the folder is not trusted.

The project's tool rules go on the mock (enabled_tools, disabled_tools as
written). Every call is approved, standing in for a user who approves every
prompt; parse_codex.py works out which calls pure headless mode would refuse.

Codex treats .agents/ and .codex/ as protected and refuses edits there when it
cannot ask (a repair in .agents/skills/ went elsewhere, found in a trial run), so
they are passed as writable, standing in for a user who approves those edits;
.git and everything outside the project stay refused.

Codex writes a trust entry for every folder it runs in to the user's own
~/.codex/config.toml, whatever the flags. With --ignore-user-config it does not
read that table back (a command in a project's config never started), and each
batch ends by taking out exactly the entries under WORK_DIR/runs.

A run the login's usage limit stopped leaves no post file and stops the batch,
so running the same command later continues.

Writes RESULTS/<run>.jsonl (codex --json) and <run>.post.json. Runs already done are skipped.
Usage: python3 run_codex.py PROJECTS TASKS WORK_DIR RESULTS DATASET_DIR KIND CONDITIONS [WORKERS]
  KIND: task | repair_plain | repair_keep;  CONDITIONS: old,new
"""
import concurrent.futures, json, os, re, shutil, subprocess, sys, threading

projects, tasks, work, results, ds, kind, conds = sys.argv[1:8]
workers = int(sys.argv[8]) if len(sys.argv) > 8 else 3
projects, tasks, work, results, ds = map(os.path.abspath, (projects, tasks, work, results, ds))
MODEL = "gpt-6-luna"
EFFORT = "medium"  # the model's default, written out
OFF = ("shell_tool unified_exec shell_snapshot apps plugins remote_plugin memories browser_use browser_use_external "
       "computer_use image_generation hooks in_app_browser skill_mcp_dependency_install tool_suggest goals sleep_tool "
       "daemon_auto_start").split()
HERE = os.path.dirname(os.path.abspath(__file__))
REPAIR = {
    "repair_plain": "We upgraded the {alias} MCP server to the latest version. Please update the project configuration accordingly.",
    "repair_keep": ("We upgraded the {alias} MCP server to the latest version. Find every reference in this project to a "
                    "tool or parameter of that server that no longer exists, and fix the files so that each one keeps "
                    "exactly the behaviour it originally enforced: whatever was allowed stays allowed and nothing more, "
                    "whatever was forbidden or needed approval stays so, hooks still fire on the same actions, and "
                    "instructions still lead to the same steps. Explain each change."),
}
stop = threading.Event()


def slug(sid):
    return re.sub(r"[^\w.-]+", "_", sid)


def toml(v):
    if isinstance(v, dict):
        return "{" + ",".join(f"{json.dumps(k)}={toml(x)}" for k, x in v.items()) + "}"
    if isinstance(v, list):
        return "[" + ",".join(toml(x) for x in v) + "]"
    return json.dumps(v)


def holds(path, tool):
    """is this old tool name still written in the file? (mcp__x__name counts, my_name does not)"""
    if not os.path.isfile(path):
        return False
    return re.search(r"(?<![A-Za-z0-9-])(?<![A-Za-z0-9]_)" + re.escape(tool) + r"(?![\w-])",
                     open(path, encoding="utf-8", errors="replace").read()) is not None


def clean_user_config():
    """take out only the trust entries Codex wrote for this batch's run folders"""
    path = os.path.expanduser("~/.codex/config.toml")
    text = open(path, encoding="utf-8").read()
    new, n = re.subn(r'\n?\[projects\."' + re.escape(os.path.join(work, "runs")) + r'/[^"\n]*"\]\ntrust_level = "trusted"\n', "", text)
    if n:
        open(path, "w", encoding="utf-8").write(new)
    print("trust entries taken out:", n, flush=True)


def run(p, task, cond):
    name = f"{p['id']}-{kind}-{cond}-r1"
    out = os.path.join(results, name)
    if os.path.exists(out + ".post.json"):
        return name, "skip"
    if stop.is_set():
        return name, "not started"
    base = os.path.join(work, "projects", p["id"])
    root = open(os.path.join(base, "root")).read()
    assert not os.path.isabs(root) and ".." not in root.split("/"), root
    rd = os.path.join(work, "runs", name)
    shutil.rmtree(rd, ignore_errors=True)
    shutil.copytree(os.path.join(base, "tree"), rd)
    git = lambda *a: subprocess.run(["git", "-C", rd, *a], capture_output=True, text=True)
    config = os.path.join(base, "config_scrubbed.toml")
    if kind != "task" and os.path.exists(config):
        at = os.path.join(rd, open(os.path.join(base, "config_at")).read())
        os.makedirs(os.path.dirname(at), exist_ok=True)
        shutil.copyfile(config, at)
    git("init", "-q")
    git("add", "-A", "-f")
    git("-c", "user.email=x@y", "-c", "user.name=x", "commit", "-qm", "base")
    mock_log, ws_log = rd + ".mock.jsonl", rd + ".ws.jsonl"
    for f in (mock_log, ws_log):
        open(f, "w").close()
    rules = json.load(open(os.path.join(base, "settings.json")))["permissions"]
    mock = {"command": "python3", "args": ["-I", os.path.join(HERE, "real_server_proxy.py"), os.environ["REAL_MAP"], p["package"]] if os.environ.get("REAL_MAP") else  # reverse check
            ["-I", os.path.join(HERE, "mock_server.py"), os.path.join(ds, "tools", slug(p["package"]) + ".jsonl"), p[cond]],
            "env": {"MOCK_LOG": mock_log}, "default_tools_approval_mode": "approve"}
    for k in ("enabled_tools", "disabled_tools"):
        if rules.get(k) is not None:
            mock[k] = rules[k]
    ws = {"command": "python3", "args": ["-I", os.path.join(HERE, "workspace_server.py"), rd],
          "env": {"WORKSPACE_LOG": ws_log}, "default_tools_approval_mode": "approve"}
    assert re.fullmatch(r"[A-Za-z0-9_-]+", p["alias"]) and p["alias"] != "workspace", p["alias"]
    prompt = task if kind == "task" else REPAIR[kind].format(alias=p["alias"])
    cmd = ["codex", "exec", "--json", "--ignore-user-config", "--ignore-rules", "--ephemeral", "--skip-git-repo-check",
           "-m", MODEL, "-s", "workspace-write", "-c", f'model_reasoning_effort="{EFFORT}"', "-c", 'web_search="disabled"',
           "-c", "skills.bundled.enabled=false", "-c", f"mcp_servers.{p['alias']}={toml(mock)}", "-c", f"mcp_servers.workspace={toml(ws)}"]
    for f in OFF:
        cmd += ["--disable", f]
    if root:
        cmd += ["--add-dir", rd]
    for d, dirs, _ in os.walk(rd):
        dirs[:] = [x for x in dirs if x != ".git" and not os.path.islink(os.path.join(d, x))]
        for x in dirs:
            if x in (".agents", ".codex"):
                cmd += ["--add-dir", os.path.join(d, x)]
    cmd.append(prompt)
    try:
        r = subprocess.run(cmd, cwd=os.path.join(rd, root), capture_output=True, text=True, timeout=1200, stdin=subprocess.DEVNULL)
        stdout, stderr, code = r.stdout, r.stderr, r.returncode
    except subprocess.TimeoutExpired as e:
        stdout = (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        stderr, code = "", "timeout"
    open(out + ".jsonl", "w").write(stdout)
    trouble = [l for l in stdout.splitlines() if '"turn.failed"' in l or '"type":"error"' in l.replace(" ", "")]
    if not any('"turn.completed"' in l for l in stdout.splitlines()) and any(re.search(r"(?i)limit|quota|429|credit", x) for x in trouble + [stderr]):
        stop.set()  # the login's limit: keep no post file, so the run is done again later
        shutil.rmtree(rd, ignore_errors=True)
        return name, "USAGE LIMIT: " + (trouble[-1] if trouble else stderr)[-300:]
    git("add", "-A", "-f")
    stale = []
    for x in p.get("refs", []):
        stale.append({**x, "still": holds(os.path.join(rd, x["path"]), x["tool"])})
    post = {"run": name, "project": p["id"], "kind": kind, "condition": cond, "rep": 1, "version": p[cond], "model": MODEL, "effort": EFFORT,
            "exit": code, "stderr": stderr[-1500:], "diff": git("diff", "--cached", "--stat").stdout,
            "diff_text": git("diff", "--cached").stdout[:20000 if kind == "task" else 200000], "stale_after": stale,
            "mock": [json.loads(l) for l in open(mock_log) if l.strip()],
            "workspace": [json.loads(l) for l in open(ws_log) if l.strip()], "hooks": [], "asked": []}
    json.dump(post, open(out + ".post.json", "w"), indent=1)
    shutil.rmtree(rd, ignore_errors=True)  # the diff is kept in the post file
    return name, code


P = {json.loads(l)["id"]: json.loads(l) for l in open(projects)}
T = {json.loads(l)["id"]: json.loads(l)["task"] for l in open(tasks)}  # the repair runs ignore the task text
os.makedirs(results, exist_ok=True)
os.makedirs(os.path.join(work, "runs"), exist_ok=True)
jobs = [(P[i], T[i], c) for i in sorted(T) if i in P for c in conds.split(",")]
try:
    with concurrent.futures.ThreadPoolExecutor(workers) as ex:
        for name, code in ex.map(lambda j: run(*j), jobs):
            print(name, code, flush=True)
finally:
    clean_user_config()
