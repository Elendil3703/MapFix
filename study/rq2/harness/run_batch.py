"""RQ3.1 with the project's own agent (Claude Code units): run Claude Code on the units.

Copy of rq2_experiment/run_batch.py; differences: the mock is
rq3_original_agent/mock_server.py (checks arguments), the approver and hook
logger stay in rq2_experiment/, and a "project" here is one unit
(prepare_units.py, build_projects.py run on data/claude_units.jsonl).

Original description:

One run = one project x one server version (old or new) x one repetition x one
prompt (the project's task for RQ2.2, or a repair request for RQ2.3). Each run
starts from a fresh copy of the test project (a git repository, so edits show
up in git diff), connects mock_server.py under the project's own server alias
and passes the project's permissions and hooks with --settings.

Fixed for every run: Claude Code (the installed version) in headless mode,
model MODEL, permission mode acceptEdits with approver_server.py as the
permission prompt (a user who allows every prompt) and the studied server
allowed on the command line (subagents do not use the prompt tool); deny
rules still apply first (in the repair runs the settings file is put back
into .claude/settings.json, so the repair sees and edits the rules; Claude
Code asks before every edit there and the approver says yes), only project and local settings
(none of the user's own), only the mocked MCP server. --tools opens only the
built-in tools in TOOLS: disallowing Bash, WebFetch and WebSearch alone left
Monitor (runs shell commands), Artifact, RemoteTrigger and others open on an
account login (found in a check of the run records). So nothing from the repository can run, the
network stays out of reach, and the agent cannot fetch the real server's
documentation. The repair runs (paper RQ3) also leave out Skill, which a repair does
not need: a project's skill can hold lines that run shell commands.

A "project" of a repair run is one group (make_repair_groups.py). After the run
the post file records, for every stale reference of the group, whether its old
name is still in that file (stale_after).

Writes RESULTS/<run>.jsonl (stream-json), RESULTS/<run>.post.json (git diff,
calls the mock received, hooks that fired, exit code). Runs already done are skipped.
Usage: python3 run_batch.py PROJECTS TASKS WORK_DIR RESULTS DATASET_DIR KIND CONDITIONS REPS [WORKERS]
  KIND: task | repair_plain | repair_keep;  CONDITIONS: old,new
"""
import concurrent.futures, json, os, re, shutil, subprocess, sys

projects, tasks, work, results, ds, kind, conds, reps = sys.argv[1:9]
workers = int(sys.argv[9]) if len(sys.argv) > 9 else 4
projects, tasks, work, results, ds = map(os.path.abspath, (projects, tasks, work, results, ds))
MODEL = "claude-sonnet-5-5"
TOOLS = "Read,Glob,Grep,Edit,Write,Agent,Skill,ToolSearch"
REPAIR_TOOLS = "Read,Glob,Grep,Edit,Write,Agent,ToolSearch"
HERE = os.path.dirname(os.path.abspath(__file__))
RQ2 = HERE  # approver_server.py and hook_log.py sit next to this script
REPAIR = {
    "repair_plain": "We upgraded the {alias} MCP server to the latest version. Please update the project configuration accordingly.",
    "repair_keep": ("We upgraded the {alias} MCP server to the latest version. Find every reference in this project to a "
                    "tool or parameter of that server that no longer exists, and fix the files so that each one keeps "
                    "exactly the behaviour it originally enforced: whatever was allowed stays allowed and nothing more, "
                    "whatever was forbidden or needed approval stays so, hooks still fire on the same actions, and "
                    "instructions still lead to the same steps. Explain each change."),
}


def norm(name):
    """how Claude Code writes a server name inside tool names"""
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)


def slug(sid):
    return re.sub(r"[^\w.-]+", "_", sid)


SECRET = re.compile(r"(?i)key|token|secret|passw|bearer|auth")
# switches that turn groups of tools on (fate_table/switches.json): their values are no credentials and stay readable
SWITCH_ENV = {"TASK_MASTER_TOOLS", "XCODEBUILDMCP_ENABLED_WORKFLOWS", "GITHUB_TOOLSETS", "ENABLED_TOOLS"}


def scrub(v, name=""):
    """a project's MCP config with anything that could be a credential taken out"""
    if isinstance(v, dict):
        return {k: "<redacted>" if k.lower() in ("env", "headers") and isinstance(x, str)
                else {a: (y if a in SWITCH_ENV and isinstance(y, str) else "<redacted>") for a, y in x.items()} if k.lower() in ("env", "headers") and isinstance(x, dict)
                else scrub(x, k) for k, x in v.items()}
    if isinstance(v, list):
        out, hide = [], False
        for x in v:
            hide_this = hide or (isinstance(x, str) and (SECRET.search(x) and "=" in x or re.fullmatch(r"[\w-]{24,}", x)))
            out.append("<redacted>" if hide_this and isinstance(x, str) else scrub(x, name))
            hide = isinstance(x, str) and x.startswith("-") and bool(SECRET.search(x))
        return out
    if isinstance(v, str):
        v = re.sub(r"://[^/@\s]+@", "://", v)
        return re.sub(r"\?.*$", "", v) if v.startswith("http") else v
    return v


def put_mcp_stub(p, rd):
    """MCP_STUB=1: the repository's .mcp.json without credentials, so a repair sees the config file it would
    see in the real project. --strict-mcp-config keeps it from being loaded: only the mocked server runs."""
    src = os.path.join(work, "clones", p["repo"].replace("/", "__"), ".mcp.json")
    if os.environ.get("MCP_STUB") != "1" or not os.path.isfile(src):
        return
    try:
        cfg = json.load(open(src, encoding="utf-8", errors="replace"))
    except ValueError:
        return
    json.dump(scrub(cfg), open(os.path.join(rd, ".mcp.json"), "w"), indent=2)


def holds(path, tool):
    """is this old tool name still written in the file? (mcp__x__name counts, my_name does not)"""
    if not os.path.isfile(path):
        return False
    return re.search(r"(?<![A-Za-z0-9-])(?<![A-Za-z0-9]_)" + re.escape(tool) + r"(?![\w-])",
                     open(path, encoding="utf-8", errors="replace").read()) is not None


def stale_after(p, rd, root):
    rows = []
    for r in p.get("refs", []):
        at = r["path"]
        if at in (root + ".claude/settings.json", root + ".claude/settings.local.json"):
            at = root + ".claude/settings.json"  # merged and put back there before the run
        rows.append({**r, "still": holds(os.path.join(rd, at), r["tool"])})
    return rows


def run(p, task, cond, rep):
    name = f"{p['id']}-{kind}-{cond}-r{rep}"
    out = os.path.join(results, name)
    if os.path.exists(out + ".post.json"):
        return name, "skip"
    rd = os.path.join(work, "runs", name)
    shutil.rmtree(rd, ignore_errors=True)
    shutil.copytree(os.path.join(work, "projects", p["id"], "tree"), rd)
    git = lambda *a: subprocess.run(["git", "-C", rd, *a], capture_output=True, text=True)
    if kind != "task":  # the repair runs edit the project's own settings file
        rootd = os.path.join(rd, open(os.path.join(work, "projects", p["id"], "root")).read())
        os.makedirs(os.path.join(rootd, ".claude"), exist_ok=True)
        shutil.copyfile(os.path.join(work, "projects", p["id"], "settings.json"), os.path.join(rootd, ".claude", "settings.json"))
    if kind != "task":
        put_mcp_stub(p, rd)
    git("init", "-q")
    git("add", "-A", "-f")  # -f: a repository may ignore .claude/settings.json; the clone holds no other ignored files
    git("-c", "user.email=x@y", "-c", "user.name=x", "commit", "-qm", "base")
    mock_log, hook_log, ask_log = rd + ".mock.jsonl", rd + ".hook.jsonl", rd + ".ask.jsonl"
    for f in (mock_log, hook_log, ask_log):
        open(f, "w").close()
    cfg = rd + ".mcp.json"
    json.dump({"mcpServers": {p["alias"]: {
        "command": "python3",
        "args": ["-I", os.path.join(HERE, "real_server_proxy.py"), os.environ["REAL_MAP"], p["package"]] if os.environ.get("REAL_MAP") else  # reverse check
                ["-I", os.path.join(HERE, "real_playwright_proxy.py"), os.environ["REAL_PW"]] if os.environ.get("REAL_PW") else  # stub check
                ["-I", os.path.join(HERE, "mock_server.py"), os.path.join(ds, "tools", slug(p["package"]) + ".jsonl"), p[cond]],
        "env": {"MOCK_LOG": mock_log}},
        "approver": {"command": "python3", "args": ["-I", os.path.join(RQ2, "approver_server.py")],
                     "env": {"APPROVER_LOG": ask_log}}}}, open(cfg, "w"))
    prompt = task if kind == "task" else REPAIR[kind].format(alias=p["alias"])
    rootf = os.path.join(work, "projects", p["id"], "root")
    root = open(rootf).read() if os.path.exists(rootf) else ""  # nested X/.claude/: start in X
    assert not os.path.isabs(root) and ".." not in root.split("/"), root
    cmd = ["claude", "-p", prompt, "--model", MODEL, "--output-format", "stream-json", "--verbose",
           "--setting-sources", "project,local", "--strict-mcp-config", "--mcp-config", cfg,
           "--tools", TOOLS if kind == "task" else REPAIR_TOOLS, "--disallowedTools", "Bash", "WebFetch", "WebSearch", "mcp__approver__approve"]
    if kind == "task":
        cmd += ["--settings", os.path.join(work, "projects", p["id"], "settings.json"), "--permission-mode", "acceptEdits",
                "--permission-prompt-tool", "mcp__approver__approve",
                # subagents do not use the prompt tool and would be refused; allowing the studied server stands in
                # for a user who approves its calls (deny rules still win). parse_runs.py works out which calls
                # the project's own allow rules would not have covered.
                "--allowedTools", f"mcp__{norm(p['alias'])}"]
    else:  # edits to .claude/ always prompt; the approver answers yes, as a user would
        cmd += ["--permission-mode", "acceptEdits", "--permission-prompt-tool", "mcp__approver__approve"]
    env = dict(os.environ, HOOK_LOG=hook_log)
    try:
        r = subprocess.run(cmd, cwd=os.path.join(rd, root), capture_output=True, text=True, timeout=1200, env=env, stdin=subprocess.DEVNULL)
        stdout, code = r.stdout, r.returncode
    except subprocess.TimeoutExpired as e:
        stdout, code = (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or ""), "timeout"
    open(out + ".jsonl", "w").write(stdout)
    git("add", "-A", "-f")
    post = {"run": name, "project": p["id"], "kind": kind, "condition": cond, "rep": rep, "version": p[cond],
            "exit": code, "diff": git("diff", "--cached", "--stat").stdout, "diff_text": git("diff", "--cached").stdout[:20000 if kind == "task" else 200000],
            "stale_after": stale_after(p, rd, root),
            "mock": [json.loads(l) for l in open(mock_log) if l.strip()],
            "hooks": [json.loads(l) for l in open(hook_log) if l.strip()],
            "asked": [json.loads(l) for l in open(ask_log) if l.strip()]}
    json.dump(post, open(out + ".post.json", "w"), indent=1)
    shutil.rmtree(rd, ignore_errors=True)  # the diff is kept in the post file
    return name, code


P = {json.loads(l)["id"]: json.loads(l) for l in open(projects)}
T = {json.loads(l)["id"]: json.loads(l)["task"] for l in open(tasks)}  # the repair runs ignore the task text
os.makedirs(results, exist_ok=True)
jobs = [(P[i], T[i], c, r) for i in sorted(T) if i in P for c in conds.split(",") for r in range(1, int(reps) + 1)]
with concurrent.futures.ThreadPoolExecutor(workers) as ex:
    for name, code in ex.map(lambda j: run(*j), jobs):
        print(name, code, flush=True)
