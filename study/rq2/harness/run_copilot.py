"""RQ3 with GitHub Copilot CLI: one run = one test project x one server version x one prompt.
As run_cursor.py, for `copilot -p` on the user's own login (token in the keychain).

Fixed for every run: the model MODEL (gpt-6-luna for all reported runs; each run records the models it used); the project as a fresh git repository in a slot folder
/private/tmp/rqp-N/work; the mocked server alone, connected through --additional-mcp-config,
with the config and its launcher outside the run folder; a config folder of the run's own
(COPILOT_HOME), removed afterwards, so runs share no sessions or memory.

Tested on placeholder projects:
- --available-tools is an allowlist: shell and web tools are absent, also for subagents.
- Without --allow-all-paths, reading, searching and writing outside the start folder are
  refused, also for the system temp folder with --disallow-temp-dir.
- --trust-folder is needed to load project skills and agents, and also turns on project
  hooks and MCP servers, so build_copilot_projects.py takes those out of the tree.
- --disable-builtin-mcps keeps the GitHub server out: the login can reach the user's repositories.
- With no shell an agent cannot make a folder: `create` refuses a missing parent folder. So tasks
  write to folders that exist (found in a trial run).
- The CLI renames MCP tools with other characters (devserver.start becomes x-devserver-start), and
  an allowlist entry it does not know is ignored, which would hide the studied tool. exposed() gives
  the CLI's name, and any entry it reports as unknown stops the batch.

Audit while running: the session's list of connected MCP servers must hold the mock alone.
Anything else, or a tool the allowlist missed, stops the batch and is reported as VIOLATION. Environment variables that look
like tokens or keys are not passed on.

Every call to the mock is allowed, standing in for a user who approves every prompt.
A run stopped by the plan's limit leaves no post file and stops the batch, so running the
same command later continues.

Writes RESULTS/<run>.jsonl (--output-format json), <run>.usage.json, <run>.post.json. Runs already done are skipped.
MODEL names the model for the main agent and, through the run's settings.json, for the built-in subagents
(`--model` alone does not reach the built-in subagents); any other model in the usage file stops the batch,
BUDGET stops it at that many credits in all, and a network failure stops it with no post file.

Usage: python3 run_copilot.py PROJECTS TASKS WORK_DIR RESULTS DATASET_DIR KIND CONDITIONS [WORKERS] [FIRST_SLOT] [MODEL] [BUDGET]
  KIND: task | repair_plain | repair_keep;  CONDITIONS: old,new
  Batches running at the same time take different slots (1 to ALL_SLOTS).
"""
import concurrent.futures, json, os, queue, re, shutil, subprocess, sys, threading
import mcp_stub

projects, tasks, work, results, ds, kind, conds = sys.argv[1:8]
workers = int(sys.argv[8]) if len(sys.argv) > 8 else 1
first_slot = int(sys.argv[9]) if len(sys.argv) > 9 else 1
model = sys.argv[10] if len(sys.argv) > 10 else None
budget = float(sys.argv[11]) if len(sys.argv) > 11 else None
spent = 0.0
projects, tasks, work, results, ds = map(os.path.abspath, (projects, tasks, work, results, ds))
ALL_SLOTS = 10
MAX_CREDITS = "30"  # the CLI's minimum session cap; a soft cap, one run stays far below it
HERE = os.path.dirname(os.path.abspath(__file__))
NATIVE = ["view", "glob", "grep", "rg", "create", "edit", "apply_patch", "task", "skill", "read_agent", "list_agents", "write_agent"]
REPAIR = {
    "repair_plain": "We upgraded the {alias} MCP server to the latest version. Please update the project configuration accordingly.",
    "repair_keep": ("We upgraded the {alias} MCP server to the latest version. Find every reference in this project to a "
                    "tool or parameter of that server that no longer exists, and fix the files so that each one keeps "
                    "exactly the behaviour it originally enforced: whatever was allowed stays allowed and nothing more, "
                    "whatever was forbidden or needed approval stays so, hooks still fire on the same actions, and "
                    "instructions still lead to the same steps. Explain each change."),
}
LIMIT = re.compile(r"(?i)usage limit|limit reached|quota|rate.?limit|exceeded|too many requests|\b429\b|\b402\b|out of (credits|requests)|upgrade your|budget")
SUBAGENTS = ("task", "research", "explore", "general-purpose", "code-review", "rubber-duck")
NETWORK = re.compile(r"(?i)ETIMEDOUT|timed out after|could not retrieve the list of available models|ECONNRE|Failed to get response from the AI model")
stop = threading.Event()
ENV = {k: v for k, v in os.environ.items() if not re.search(r"(?i)token|secret|api_?key|password", k)}


def slug(sid):
    return re.sub(r"[^\w.-]+", "_", sid)


def exposed(alias, tool):
    """the name the CLI gives an MCP tool: devserver.start of server x is x-devserver-start"""
    return re.sub(r"[^A-Za-z0-9_-]", "-", alias) + "-" + re.sub(r"[^A-Za-z0-9_-]", "-", tool)


def tool_names(p, version):
    best = None
    for line in open(os.path.join(ds, "tools", slug(p["package"]) + ".jsonl")):
        r = json.loads(line)
        if r["version"] == version and r["status"] == "ok":
            best = r
    return [t["name"] for t in best["tools"]]


def holds(path, tool):
    if not os.path.isfile(path):
        return False
    return re.search(r"(?<![A-Za-z0-9-])(?<![A-Za-z0-9]_)" + re.escape(tool) + r"(?![\w-])",
                     open(path, encoding="utf-8", errors="replace").read()) is not None


def servers_seen(stdout):
    """names of MCP servers the session connected or tried, other than disabled ones"""
    seen = set()
    for line in stdout.splitlines():
        if '"session.mcp_servers_loaded"' not in line:
            continue
        try:
            for s in json.loads(line)["data"]["servers"]:
                if s.get("status") != "disabled":
                    seen.add(s["name"])
        except (ValueError, KeyError):
            pass
    return seen


def run(p, task, cond):
    name = f"{p['id']}-{kind}-{cond}-r1"
    out = os.path.join(results, name)
    if os.path.exists(out + ".post.json"):
        return name, "skip"
    if stop.is_set():
        return name, "not started"
    slot = slots.get()
    try:
        return in_slot(p, task, cond, name, out, os.path.join(work, "projects", p["id"]), slot)
    finally:
        slots.put(slot)


def in_slot(p, task, cond, name, out, base, slot):
    top = f"/private/tmp/rqp-{slot}"
    rd, home = top + "/work", top + "/home"
    shutil.rmtree(top, ignore_errors=True)
    os.makedirs(home)
    shutil.copytree(os.path.join(base, "tree"), rd)
    root = open(os.path.join(base, "root")).read()
    assert not os.path.isabs(root) and ".." not in root.split("/"), root
    git = lambda *a: subprocess.run(["git", "-C", rd, *a], capture_output=True, text=True)
    stub = None
    if kind != "task" and os.environ.get("MCP_STUB") == "1":
        # the repair sees the project's own MCP entry for this server (mcp_stub.py); it points at the stand-in's launcher
        _, e = mcp_stub.entry(os.path.join(work, "clones", p["repo"].replace("/", "__")), root, "copilot", p["alias"])
        if e is not None:
            neutral = top + "/bin/npx"
            stub = {"path": os.path.join(root, ".vscode", "mcp.json"), "content": mcp_stub.wrap("copilot", p["alias"], e, neutral), "launcher": neutral}
            os.makedirs(os.path.dirname(os.path.join(rd, stub["path"])), exist_ok=True)
            json.dump(stub["content"], open(os.path.join(rd, stub["path"]), "w"), indent=2)
    git("init", "-q")
    git("add", "-A", "-f")
    git("-c", "user.email=x@y", "-c", "user.name=x", "commit", "-qm", "base")
    mock_log = os.path.join(work, "runs_logs", name + ".mock.jsonl")
    open(mock_log, "w").close()
    launcher = os.path.join(work, "srv", name)
    with open(launcher, "w") as f:
        if os.environ.get("REAL_MAP"):  # reverse check: a real server, see real_server_proxy.py
            f.write("#!/bin/sh\nMOCK_LOG='%s' exec python3 -I '%s' '%s' '%s'\n" % (mock_log, os.path.join(HERE, "real_server_proxy.py"), os.environ["REAL_MAP"], p["package"]))
        elif os.environ.get("REAL_PW"):  # stub check: the real Playwright server, see real_playwright_proxy.py
            f.write("#!/bin/sh\nMOCK_LOG='%s' exec python3 -I '%s' '%s'\n" % (mock_log, os.path.join(HERE, "real_playwright_proxy.py"), os.environ["REAL_PW"]))
        else:
            f.write("#!/bin/sh\nMOCK_LOG='%s' exec python3 -I '%s' '%s' '%s'\n" % (
                mock_log, os.path.join(HERE, "mock_server.py"), os.path.join(ds, "tools", slug(p["package"]) + ".jsonl"), p[cond]))
    os.chmod(launcher, 0o755)
    if stub:
        os.makedirs(os.path.dirname(stub["launcher"]), exist_ok=True)
        shutil.copyfile(launcher, stub["launcher"])
        os.chmod(stub["launcher"], 0o755)
    cfg = top + "/mcp.json"
    json.dump({"mcpServers": {p["alias"]: {"type": "stdio", "command": launcher, "args": [], "tools": ["*"]}}}, open(cfg, "w"))
    allow = NATIVE + [exposed(p["alias"], t) for t in tool_names(p, p[cond])]
    prompt = task if kind == "task" else REPAIR[kind].format(alias=p["alias"])
    usage = out + ".usage.json"
    cmd = ["copilot", "-p", prompt, "--allow-all-tools", "--trust-folder", "--no-auto-update", "--disable-builtin-mcps", "--disallow-temp-dir",
           "--sync-session=off", "--no-ask-user", "--max-ai-credits", MAX_CREDITS, "--output-format", "json",
           "--additional-mcp-config", "@" + cfg, "--available-tools=" + ",".join(allow), "--usage-output-file", usage]
    if model:
        cmd += ["--model", model]
        json.dump({"subagents": {"agents": {a: {"model": "inherit"} for a in SUBAGENTS}}}, open(home + "/settings.json", "w"))
    agent = open(os.path.join(base, "agent")).read()
    if kind == "task" and agent:
        cmd += ["--agent", agent]
    env = dict(ENV, COPILOT_HOME=home)
    try:
        r = subprocess.run(cmd, cwd=os.path.join(rd, root), capture_output=True, text=True, timeout=1200, env=env, stdin=subprocess.DEVNULL)
        stdout, stderr, code = r.stdout, r.stderr, r.returncode
    except subprocess.TimeoutExpired as e:
        stdout = (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        stderr, code = "", "timeout"
    extra = servers_seen(stdout) - {p["alias"]}
    unknown = sorted(set(re.findall(r'Unknown tool name in the tool allowlist: \\"([^"\\]+)', stdout)))  # a tool of the server the allowlist missed
    done = any('"type":"result"' in l.replace(" ", "") for l in stdout.splitlines()[-5:])
    errors = " ".join(l[:600] for l in stdout.splitlines() if '"session.error"' in l)
    if (code != 0 or not done or errors) and LIMIT.search(stderr + errors):
        stop.set()  # the plan's limit: keep no post file, so the run is done again later
        for f in (usage,):
            if os.path.exists(f):
                os.remove(f)
        shutil.rmtree(top, ignore_errors=True)
        return name, "USAGE LIMIT: " + (stderr + errors)[-300:]
    if (code != 0 or errors) and NETWORK.search(stderr + errors):
        stop.set()  # not the agent's behaviour: keep no post file, so the run is done again later
        if os.path.exists(usage):
            os.remove(usage)
        shutil.rmtree(top, ignore_errors=True)
        return name, "NETWORK: " + (stderr + errors)[-300:]
    open(out + ".jsonl", "w").write("".join(l + "\n" for l in stdout.splitlines() if '_delta"' not in l[:60]))  # streaming pieces repeat the full events
    git("add", "-A", "-f")
    stale = [{**x, "still": holds(os.path.join(rd, x["path"]), x["tool"])} for x in p.get("refs", [])]
    post = {"run": name, "dir": rd, "project": p["id"], "kind": kind, "condition": cond, "rep": 1, "version": p[cond], "agent": agent if kind == "task" else "",
            "exit": code, "stderr": stderr[-1500:], "diff": git("diff", "--cached", "--stat").stdout,
            "diff_text": git("diff", "--cached").stdout[:20000 if kind == "task" else 200000], "stale_after": stale,
            "mock": [json.loads(l) for l in open(mock_log) if l.strip()], "hooks": [], "asked": [], "mcp_stub": stub, "extra_servers": sorted(extra), "allowlist_unknown": unknown}
    json.dump(post, open(out + ".post.json", "w"), indent=1)
    shutil.rmtree(top, ignore_errors=True)  # the diff is kept in the post file
    if extra or unknown:
        stop.set()
        return name, f"VIOLATION: other MCP servers connected: {sorted(extra)}; tools the allowlist missed: {unknown}"
    global spent
    used = json.load(open(usage)) if os.path.exists(usage) else {}
    spent += (used.get("totalNanoAiu") or 0) / 1e9
    other = sorted(set(used.get("modelMetrics") or {}) - {model}) if model else []
    if other:
        stop.set()
        return name, f"VIOLATION: other models used: {other}"
    if budget and spent >= budget:
        stop.set()
        return name, f"BUDGET: {spent:.1f} credits used in this batch"
    return name, code


P = {json.loads(l)["id"]: json.loads(l) for l in open(projects)}
T = {json.loads(l)["id"]: json.loads(l)["task"] for l in open(tasks)}  # the repair runs ignore the task text
os.makedirs(results, exist_ok=True)
os.makedirs(os.path.join(work, "runs_logs"), exist_ok=True)
os.makedirs(os.path.join(work, "srv"), exist_ok=True)
slots = queue.Queue()
for i in range(first_slot, first_slot + workers):
    assert i <= ALL_SLOTS
    slots.put(i)
jobs = [(P[i], T[i], c) for i in sorted(T) if i in P for c in conds.split(",")]
with concurrent.futures.ThreadPoolExecutor(workers) as ex:
    for name, code in ex.map(lambda j: run(*j), jobs):
        print(name, code, flush=True)
