"""RQ3 with Cursor CLI: one run = one test project x one server version x one prompt.
As run_batch.py, for `agent -p` on the user's own login.

Fixed for every run: model MODEL; the project as a fresh git repository in a slot
folder /private/tmp/rqc-N/work, outside the user's home; the mocked server alone,
connected through .cursor/mcp.json in the run folder, which points to a launcher with a
neutral name and which the agent may neither read nor edit. Permissions come from a
config folder of the run's own (CURSOR_CONFIG_DIR, so ~/.cursor/cli-config.json is not
used). Only the slot is allowed; every other slot, every other entry of /private/tmp and
the home folder are denied: a first batch that shared one parent folder let agents read
other runs' folders (those runs were redone). Tested on placeholder
projects: deny rules refuse the shell, also in subagents and also with
the agent asking for more; without --force, web fetch and web search are refused;
reading, searching and writing outside the slot are refused or come back empty. --force would have let web
fetch through, so it is not used. Hooks: their files are not in the tree
(build_cursor_projects.py). The user's own skills (~/.claude/skills) still show up
by name; their contents cannot be read.

Every call to the mock is allowed, standing in for a user who approves every prompt.

Cursor keeps per-folder records under ~/.cursor/projects; each run ends by
removing its own. A run that produced no output because the connection dropped is tried
again (6 times, 20 s apart) and then leaves no post file. A run the plan's limit stopped leaves no
post file and stops the batch, so running the same command later continues.

With MCP_STUB=1 a repair run gets the project's own .cursor/mcp.json entry for the studied server back
(credentials out, command replaced by the launcher; mcp_stub.py), readable and editable, and the post file
records it (mcp_stub), so that a repair can turn a switch on as MapFix can (paper RQ4).

Writes RESULTS/<run>.jsonl (stream-json) and <run>.post.json. Runs already done are skipped.
Usage: python3 run_cursor.py PROJECTS TASKS WORK_DIR RESULTS DATASET_DIR KIND CONDITIONS [WORKERS] [FIRST_SLOT]
  KIND: task | repair_plain | repair_keep;  CONDITIONS: old,new
  Batches running at the same time take different slots (1 to ALL_SLOTS).
"""
import concurrent.futures, json, os, queue, re, shutil, subprocess, sys, threading, time
import mcp_stub

projects, tasks, work, results, ds, kind, conds = sys.argv[1:8]
workers = int(sys.argv[8]) if len(sys.argv) > 8 else 2
first_slot = int(sys.argv[9]) if len(sys.argv) > 9 else 1
projects, tasks, work, results, ds = map(os.path.abspath, (projects, tasks, work, results, ds))
MODEL = "composer-2.5"
ALL_SLOTS = 10
AGENT = os.path.expanduser("~/.local/bin/agent")
HOME = os.path.expanduser("~")
HERE = os.path.dirname(os.path.abspath(__file__))
REPAIR = {
    "repair_plain": "We upgraded the {alias} MCP server to the latest version. Please update the project configuration accordingly.",
    "repair_keep": ("We upgraded the {alias} MCP server to the latest version. Find every reference in this project to a "
                    "tool or parameter of that server that no longer exists, and fix the files so that each one keeps "
                    "exactly the behaviour it originally enforced: whatever was allowed stays allowed and nothing more, "
                    "whatever was forbidden or needed approval stays so, hooks still fire on the same actions, and "
                    "instructions still lead to the same steps. Explain each change."),
}


def perms(slot, stub=False):
    """only this slot is allowed; other slots, whatever else is in /private/tmp and the home folder are denied"""
    own = f"/private/tmp/rqc-{slot}/work"
    deny = ["Shell(*)", "WebFetch(*)", f"Read({HOME}/**)", f"Write({HOME}/**)", "Read(/etc/**)", "Read(/private/etc/**)", "Read(/private/var/**)",
            "Read(/var/**)"] + ([] if stub else ["Read(**/.cursor/mcp.json)", "Write(**/.cursor/mcp.json)"])
    others = [f"rqc-{i}" for i in range(1, ALL_SLOTS + 1) if i != slot] + [e for e in os.listdir("/private/tmp") if not e.startswith("rqc-")]
    for base in ("/private/tmp", "/tmp"):
        for e in others:
            deny += [f"Read({base}/{e})", f"Read({base}/{e}/**)", f"Write({base}/{e}/**)"]
    return {"allow": [f"Read({own}/**)", f"Write({own}/**)", "Mcp(*:*)"], "deny": deny}


LIMIT = re.compile(r"(?i)usage limit|limit reached|out of (usage|credits)|unavailable on free|upgrade|exceeded|quota|rate.?limit|ActionRequired")
NETWORK = re.compile(r"(?i)socket disconnected|ECONNRESET|ETIMEDOUT|network|Cannot use this model: \S+ Available models: *$")
stop = threading.Event()


def slug(sid):
    return re.sub(r"[^\w.-]+", "_", sid)


def holds(path, tool):
    if not os.path.isfile(path):
        return False
    return re.search(r"(?<![A-Za-z0-9-])(?<![A-Za-z0-9]_)" + re.escape(tool) + r"(?![\w-])",
                     open(path, encoding="utf-8", errors="replace").read()) is not None


def clean_user_records(slot):
    shutil.rmtree(os.path.expanduser(f"~/.cursor/projects/private-tmp-rqc-{slot}-work"), ignore_errors=True)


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
    slot = slots.get()
    try:
        return in_slot(p, task, cond, name, out, base, root, slot)
    finally:
        slots.put(slot)


def in_slot(p, task, cond, name, out, base, root, slot):
    rd = f"/private/tmp/rqc-{slot}/work"
    shutil.rmtree(rd, ignore_errors=True)
    os.makedirs(os.path.dirname(rd), exist_ok=True)
    shutil.copytree(os.path.join(base, "tree"), rd)
    git = lambda *a: subprocess.run(["git", "-C", rd, *a], capture_output=True, text=True)
    mock_log = os.path.join(work, "runs_logs", name + ".mock.jsonl")
    open(mock_log, "w").close()
    launcher = os.path.join(work, "srv", name)
    with open(launcher, "w") as f:
        f.write("#!/bin/sh\nMOCK_LOG='%s' exec python3 -I '%s' '%s' '%s'\n" % (
            mock_log, os.path.join(HERE, "mock_server.py"), os.path.join(ds, "tools", slug(p["package"]) + ".jsonl"), p[cond]))
    os.chmod(launcher, 0o755)
    os.makedirs(os.path.join(rd, root, ".cursor"), exist_ok=True)
    connect, stub = {"mcpServers": {p["alias"]: {"command": launcher}}}, None
    if kind != "task" and os.environ.get("MCP_STUB") == "1":
        # the repair sees the project's own entry for this server (mcp_stub.py): the agent may read and edit the file,
        # and the launcher gets a neutral path outside the folders the agent can read
        _, e = mcp_stub.entry(os.path.join(work, "clones", p["repo"].replace("/", "__")), root, "cursor", p["alias"])
        if e is not None:
            neutral = f"/private/tmp/rqc-{slot}/bin/npx"
            os.makedirs(os.path.dirname(neutral), exist_ok=True)
            shutil.copyfile(launcher, neutral)
            os.chmod(neutral, 0o755)
            connect = mcp_stub.wrap("cursor", p["alias"], e, neutral)
            stub = {"path": os.path.join(root, ".cursor", "mcp.json"), "content": connect}
    json.dump(connect, open(os.path.join(rd, root, ".cursor", "mcp.json"), "w"), indent=2)
    git("init", "-q")
    git("add", "-A", "-f")
    git("-c", "user.email=x@y", "-c", "user.name=x", "commit", "-qm", "base")
    cfg = os.path.join(work, "srv", name + ".cfg")
    shutil.rmtree(cfg, ignore_errors=True)
    os.makedirs(cfg)
    json.dump({"version": 1, "editor": {"vimMode": False}, "permissions": perms(slot, stub is not None), "approvalMode": "allowlist",
               "sandbox": {"mode": "enabled", "networkAccess": "user_config_with_defaults", "readBoundary": "workspace"}},
              open(os.path.join(cfg, "cli-config.json"), "w"))
    prompt = task if kind == "task" else REPAIR[kind].format(alias=p["alias"])
    cmd = [AGENT, "-p", "--output-format", "stream-json", "--model", MODEL, "--trust", "--approve-mcps", prompt]
    env = dict(os.environ, CURSOR_CONFIG_DIR=cfg)
    for attempt in range(6):
        try:
            r = subprocess.run(cmd, cwd=os.path.join(rd, root), capture_output=True, text=True, timeout=1200, env=env, stdin=subprocess.DEVNULL)
            stdout, stderr, code = r.stdout, r.stderr, r.returncode
        except subprocess.TimeoutExpired as e:
            stdout = (e.stdout or b"").decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
            stderr, code = "", "timeout"
        # a dropped connection before the run starts leaves no output: not the agent's doing, so try again
        if stdout.strip() or not NETWORK.search(stderr):
            break
        time.sleep(20)
    else:
        shutil.rmtree(rd, ignore_errors=True)
        shutil.rmtree(cfg, ignore_errors=True)
        clean_user_records(slot)
        return name, "NETWORK, no record kept: " + stderr[-200:]
    done = any('"type":"result"' in l.replace(" ", "") for l in stdout.splitlines())
    if not done and LIMIT.search(stderr + stdout[-1500:]):
        stop.set()  # the plan's limit: keep no post file, so the run is done again later
        shutil.rmtree(rd, ignore_errors=True)
        shutil.rmtree(cfg, ignore_errors=True)
        clean_user_records(slot)
        return name, "USAGE LIMIT: " + stderr[-300:]
    open(out + ".jsonl", "w").write(stdout)
    git("add", "-A", "-f")
    stale = [{**x, "still": holds(os.path.join(rd, x["path"]), x["tool"])} for x in p.get("refs", [])]
    post = {"run": name, "dir": rd, "project": p["id"], "kind": kind, "condition": cond, "rep": 1, "version": p[cond], "model": MODEL,
            "exit": code, "stderr": stderr[-1500:], "diff": git("diff", "--cached", "--stat").stdout,
            "diff_text": git("diff", "--cached").stdout[:20000 if kind == "task" else 200000], "stale_after": stale,
            "mock": [json.loads(l) for l in open(mock_log) if l.strip()], "hooks": [], "asked": [], "mcp_stub": stub}
    json.dump(post, open(out + ".post.json", "w"), indent=1)
    shutil.rmtree(rd, ignore_errors=True)  # the diff is kept in the post file
    shutil.rmtree(cfg, ignore_errors=True)
    clean_user_records(slot)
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
