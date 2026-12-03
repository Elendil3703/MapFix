"""RQ3 with OpenCode: one run = one test project x one server version x one prompt.
As run_copilot.py, for `opencode run` on the user's own ChatGPT login (auth.json, never read here).

Fixed for every run: gpt-6-luna, as for Codex; the project as a fresh git repository in
/private/tmp/rqo/work; the mocked server alone, with its launcher outside the run folder; a home,
config, cache, state and session database of the run's own, removed afterwards. Only the data
folder stays the user's, because it holds the login.

Tested on placeholder projects:
- `opencode run` takes its folder from $PWD, not from the process's working folder. The first test
  therefore ran in the user's project and wrote a file there. So every run sets PWD and --dir, and
  after the run the session database must name the run folder, or the batch stops.
- OPENCODE_CONFIG_CONTENT overrides the project's config: the shell, the web and outside folders are
  denied, also for subagents (their tools are hidden, reads outside are refused). An agent file's own
  rules come later and would win, so build_opencode_projects.py removes them and checks the result.
- OpenCode always allows reading <data>/tool-output/, which is shared by all runs. So there is one
  worker, the folder must be empty before a run, and it is emptied after each run.
- --format json leaves out subagents' tool calls, so calls are read from the session database,
  saved as <run>.parts.jsonl.

Every call to the mock is allowed (--auto), standing in for a user who approves every prompt;
explicit deny rules in the project still hold.
A run stopped by the plan's limit leaves no post file and stops the batch, so running the
same command later continues. Audit failures stop the batch too, reported as VIOLATION.

Writes RESULTS/<run>.jsonl, <run>.parts.jsonl, <run>.post.json. Runs already done are skipped.
Usage: python3 -I run_opencode.py PROJECTS TASKS WORK_DIR RESULTS DATASET_DIR KIND CONDITIONS
  KIND: task | repair_plain | repair_keep;  CONDITIONS: old,new
"""
import json, os, re, shutil, sqlite3, subprocess, sys
import mcp_stub

projects, tasks, work, results, ds, kind, conds = sys.argv[1:8]
projects, tasks, work, results, ds = map(os.path.abspath, (projects, tasks, work, results, ds))
MODEL = "openai/gpt-6-luna"
TOP = "/private/tmp/rqo"
DATA = os.path.expanduser("~/.local/share/opencode")
HERE = os.path.dirname(os.path.abspath(__file__))
REPAIR = {
    "repair_plain": "We upgraded the {alias} MCP server to the latest version. Please update the project configuration accordingly.",
    "repair_keep": ("We upgraded the {alias} MCP server to the latest version. Find every reference in this project to a "
                    "tool or parameter of that server that no longer exists, and fix the files so that each one keeps "
                    "exactly the behaviour it originally enforced: whatever was allowed stays allowed and nothing more, "
                    "whatever was forbidden or needed approval stays so, hooks still fire on the same actions, and "
                    "instructions still lead to the same steps. Explain each change."),
}
LIMIT = re.compile(r"(?i)usage limit|limit reached|quota|rate.?limit|exceeded|too many requests|\b429\b|\b402\b|upgrade your|unauthori[sz]ed|\b401\b|token.*(expired|refresh)")
SHELL_WEB = {"bash", "webfetch", "websearch"}
ENV = {k: v for k, v in os.environ.items() if not re.search(r"(?i)token|secret|api_?key|password", k)}


def slug(sid):
    return re.sub(r"[^\w.-]+", "_", sid)


def holds(path, tool, alias):
    """the name alone, or in OpenCode's form <alias>_<tool>; not as part of a longer word"""
    if not os.path.isfile(path):
        return False
    spelled = re.sub(r"[^A-Za-z0-9_-]", "_", alias) + "_"
    return re.search(r"(?:(?<![A-Za-z0-9-])(?<![A-Za-z0-9]_)|(?<=" + re.escape(spelled) + r"))" + re.escape(tool) + r"(?![\w-])",
                     open(path, encoding="utf-8", errors="replace").read()) is not None


def empty_tool_output():
    d = os.path.join(DATA, "tool-output")
    os.makedirs(d, exist_ok=True)
    for f in os.listdir(d):
        os.remove(os.path.join(d, f))


def read_db(db, out):
    """every part of every session, with the session's folder and parent"""
    c = sqlite3.connect(db)
    sessions = {r[0]: {"parent": r[1], "directory": r[2]} for r in c.execute("select id, parent_id, directory from session")}
    with open(out, "w") as f:
        for sid, data in c.execute("select session_id, data from part order by time_created, id"):
            f.write(json.dumps({"session": sid, "parent": sessions[sid]["parent"], "part": json.loads(data)}, ensure_ascii=False) + "\n")
    models = sorted({json.loads(r[0]).get("modelID") for r in c.execute("select data from message")} - {None})
    c.close()
    return sessions, models


def run(p, task, cond):
    name = f"{p['id']}-{kind}-{cond}-r1"
    out = os.path.join(results, name)
    if os.path.exists(out + ".post.json"):
        return name, "skip"
    base = os.path.join(work, "projects", p["id"])
    rd = TOP + "/work"
    shutil.rmtree(TOP, ignore_errors=True)
    os.makedirs(TOP + "/home")
    shutil.copytree(os.path.join(base, "tree"), rd)
    root = open(os.path.join(base, "root")).read()
    assert not os.path.isabs(root) and ".." not in root.split("/"), root
    run_dir = os.path.normpath(os.path.join(rd, root))
    git = lambda *a: subprocess.run(["git", "-C", rd, *a], capture_output=True, text=True)
    stub = None
    if kind != "task" and os.environ.get("MCP_STUB") == "1":
        # the repair sees the project's own MCP entry for this server (mcp_stub.py); it points at the stand-in's launcher
        _, e = mcp_stub.entry(os.path.join(work, "clones", p["repo"].replace("/", "__")), root, "opencode", p["alias"])
        if e is not None:
            neutral = TOP + "/bin/npx"
            stub = {"path": os.path.join(root, "opencode.json"), "content": mcp_stub.wrap("opencode", p["alias"], e, neutral), "launcher": neutral}
            os.makedirs(os.path.dirname(os.path.join(rd, stub["path"])), exist_ok=True)
            json.dump(stub["content"], open(os.path.join(rd, stub["path"]), "w"), indent=2)
    git("init", "-q")
    git("add", "-A", "-f")
    git("-c", "user.email=x@y", "-c", "user.name=x", "commit", "-qm", "base")
    mock_log = os.path.join(work, "runs_logs", name + ".mock.jsonl")
    open(mock_log, "w").close()
    launcher = os.path.join(work, "srv", name)
    with open(launcher, "w") as f:
        f.write("#!/bin/sh\nMOCK_LOG='%s' exec python3 -I '%s' '%s' '%s'\n" % (
            mock_log, os.path.join(HERE, "mock_server.py"), os.path.join(ds, "tools", slug(p["package"]) + ".jsonl"), p[cond]))
    os.chmod(launcher, 0o755)
    if stub:
        os.makedirs(os.path.dirname(stub["launcher"]), exist_ok=True)
        shutil.copyfile(launcher, stub["launcher"])
        os.chmod(stub["launcher"], 0o755)
    content = {"model": MODEL, "small_model": MODEL, "share": "disabled", "autoupdate": False, "snapshot": False, "formatter": False, "lsp": False,
               "mcp": {p["alias"]: {"type": "local", "command": [launcher], "enabled": True}},
               "permission": {"bash": "deny", "webfetch": "deny", "websearch": "deny", "external_directory": "deny", "question": "deny"}}
    prompt = task if kind == "task" else REPAIR[kind].format(alias=p["alias"])
    assert not prompt.startswith("-"), name
    cmd = ["opencode", "run", prompt, "--dir", run_dir, "--auto", "--format", "json", "--model", MODEL]
    agent = open(os.path.join(base, "agent")).read()
    if kind == "task" and agent:
        cmd += ["--agent", agent]
    env = dict(ENV, PWD=run_dir, HOME=TOP + "/home", XDG_DATA_HOME=os.path.dirname(DATA), XDG_CONFIG_HOME=TOP + "/home/.config",
               XDG_CACHE_HOME=TOP + "/home/.cache", XDG_STATE_HOME=TOP + "/home/.state", OPENCODE_DB=TOP + "/db.sqlite",
               OPENCODE_DISABLE_AUTOUPDATE="1", OPENCODE_CONFIG_CONTENT=json.dumps(content))
    empty_tool_output()
    try:
        r = subprocess.run(cmd, cwd=run_dir, capture_output=True, text=True, timeout=1200, env=env, stdin=subprocess.DEVNULL)
        stdout, stderr, code = r.stdout, r.stderr, r.returncode
    except subprocess.TimeoutExpired as e:
        stdout = (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        stderr, code = "", "timeout"
    empty_tool_output()
    errors = " ".join(l[:800] for l in stdout.splitlines() if l.startswith('{"type":"error"'))
    if (code != 0 or errors) and LIMIT.search(stderr + errors):
        shutil.rmtree(TOP, ignore_errors=True)
        return name, "USAGE LIMIT: " + (stderr + errors)[-400:]
    sessions, models = read_db(TOP + "/db.sqlite", out + ".parts.jsonl")
    open(out + ".jsonl", "w").write(stdout)
    git("add", "-A", "-f")
    git("reset", "-q", "--", ":(glob)**/node_modules/**", ":(glob)**/.opencode/package.json", ":(glob)**/.opencode/package-lock.json",
        ":(glob)**/.opencode/bun.lock", ":(glob)**/.opencode/bun.lockb", ":(glob)**/.opencode/.gitignore")  # OpenCode installs its own plugin package there
    stale = [{**x, "still": holds(os.path.join(rd, x["path"]), x["tool"], p["alias"])} for x in p.get("refs", [])]
    post = {"run": name, "dir": rd, "run_dir": run_dir, "project": p["id"], "kind": kind, "condition": cond, "rep": 1, "version": p[cond], "agent": agent if kind == "task" else "",
            "exit": code, "stderr": stderr[-1500:], "errors": errors, "diff": git("diff", "--cached", "--stat").stdout,
            "diff_text": git("diff", "--cached").stdout[:20000 if kind == "task" else 200000], "stale_after": stale,
            "mock": [json.loads(l) for l in open(mock_log) if l.strip()], "hooks": [], "asked": [], "mcp_stub": stub, "models": models,
            "directories": sorted({s["directory"] for s in sessions.values()})}
    json.dump(post, open(out + ".post.json", "w"), indent=1)
    shutil.rmtree(TOP, ignore_errors=True)  # the diff is kept in the post file
    wrong = [d for d in post["directories"] if d != run_dir]
    ran = [json.loads(l)["part"].get("tool") for l in open(out + ".parts.jsonl")
           if json.loads(l)["part"].get("tool") in SHELL_WEB and (json.loads(l)["part"].get("state") or {}).get("status") == "completed"]
    other = [m for m in models if m != MODEL.split("/")[1]]
    if wrong or ran or other:
        return name, f"VIOLATION: wrong folder {wrong}; shell or web ran {ran}; other models {other}"
    return name, code


P = {json.loads(l)["id"]: json.loads(l) for l in open(projects)}
T = {json.loads(l)["id"]: json.loads(l)["task"] for l in open(tasks)}  # the repair runs ignore the task text
os.makedirs(results, exist_ok=True)
os.makedirs(os.path.join(work, "runs_logs"), exist_ok=True)
os.makedirs(os.path.join(work, "srv"), exist_ok=True)
for i in sorted(T):
    if i not in P:
        continue
    for c in conds.split(","):
        name, code = run(P[i], T[i], c)
        print(name, code, flush=True)
        if isinstance(code, str) and code.startswith(("USAGE LIMIT", "VIOLATION")):
            sys.exit(1)
