"""Paper Section 3, Step 3 (check of remote servers). Remote servers that need a login: snapshot tools/list through
mcp-remote, which runs the OAuth flow in the browser on first use and keeps the
tokens in mcp-remote's own cache for later runs.

Runs on the user's own machine (a browser is needed), one server at a time;
only initialize and tools/list are sent, never a tool call. Servers are those
whose most recent anonymous snapshot was auth_required. Variants with URL
parameters that most project configs use are snapshotted as well, when the
user provides the value (SUPABASE_PROJECT_REF: any project of the user's own).
Results are appended to remote_snapshots/<date>.jsonl with via=mcp-remote;
stderr is not stored.

Servers whose authorization service rejects mcp-remote (no dynamic client
registration) can be reached with a token the user creates: put one
header line (Authorization with a bearer token) in the file named in HEADER_FILES
inside the folder MCP_HEADER_DIR, with mode 600. The file is passed to mcp-remote as --header-file; this script
never reads it.

Usage: python3 remote_login.py DATA_DIR [SERVER ...]
"""
import glob, json, os, queue, subprocess, sys, threading, time

data = sys.argv[1]
only = set(sys.argv[2:])
MCP_REMOTE = "mcp-remote@0.15.2"
LOGIN_WAIT, LIST_WAIT = 300, 60  # seconds: the first start waits for the browser login
urls = json.load(open(os.path.join(data, "remote_urls.json")))
records = [json.loads(l) for f in sorted(glob.glob(os.path.join(data, "remote_snapshots", "*.jsonl"))) for l in open(f)]
anonymous = {}
for r in records:  # the most recent anonymous result of each server decides whether it needs a login
    if not r.get("via"):
        anonymous[r["server"]] = r["status"]
need = [s for s, st in anonymous.items() if st == "auth_required" and s in urls]
done = {r["server"] for r in records if r.get("via") and r["status"] == "ok"}
# by default skip servers already snapshotted through a login; name servers to redo them
need = [s for s in dict.fromkeys(need) if ((s in only) if only else (s not in done))]
out_path = os.path.join(data, "remote_snapshots", time.strftime("%Y-%m-%d") + ".jsonl")


HEADER_DIR = os.environ.get("MCP_HEADER_DIR", "headers")  # folder with the header files (mode 600)
# GitHub: a fine-grained personal access token shows all tools, as OAuth does; a classic token
# hides tools its scopes do not cover (github-mcp-server docs/scope-filtering.md).
HEADER_FILES = {"remote:api.githubcopilot.com/mcp": ("github.headers", "fine_grained_pat"),
                "remote:mcp.render.com": ("render.headers", "api_key")}


def variants(server, url):
    """(variant name, url, extra mcp-remote arguments)."""
    if server in HEADER_FILES:
        name, variant = HEADER_FILES[server]
        path = os.path.join(HEADER_DIR, name)
        if not os.path.exists(path):
            print(f"    skip {server}: no {path}", flush=True)
            return
        if os.stat(path).st_mode & 0o077:
            print(f"    skip {server}: {path} must be readable only by you (chmod 600)", flush=True)
            return
        yield variant, url, ["--header-file", path]
        return
    yield "default", url, []
    ref = os.environ.get("SUPABASE_PROJECT_REF")
    if server == "remote:mcp.supabase.com" and ref:  # 86% of Supabase configs scope to one project
        yield "project_ref", f"{url}?project_ref={ref}", []


def snapshot(url, extra):
    p = subprocess.Popen(["npx", "-y", MCP_REMOTE, url] + extra, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=None, text=True, bufsize=1)  # stderr goes to the terminal: login prompts
    q = queue.Queue()

    def read():
        for line in p.stdout:
            q.put(line)
        q.put(None)
    threading.Thread(target=read, daemon=True).start()

    def call(mid, method, params, wait):
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": mid, "method": method, "params": params}) + "\n")
        p.stdin.flush()
        end = time.time() + wait
        while time.time() < end:
            try:
                line = q.get(timeout=max(0.1, end - time.time()))
            except queue.Empty:
                break
            if line is None:
                raise EOFError("mcp-remote exited")
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if msg.get("id") == mid:
                return msg
        raise TimeoutError(method)

    try:
        init = call(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                      "clientInfo": {"name": "mcp-harvest", "version": "0.2"}}, LOGIN_WAIT)
        if "result" not in init:
            return {"status": "init_error", "error": init.get("error")}
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        p.stdin.flush()
        tools, cursor, mid = [], None, 2
        for _ in range(50):
            r = call(mid, "tools/list", {"cursor": cursor} if cursor else {}, LIST_WAIT)
            mid += 1
            if "result" not in r:
                return {"status": "list_error", "error": r.get("error"), "initialize": init["result"]}
            tools += r["result"].get("tools", [])
            cursor = r["result"].get("nextCursor")
            if not cursor:
                break
        return {"status": "ok", "initialize": init["result"], "tools": tools}
    except (EOFError, TimeoutError, BrokenPipeError) as e:
        return {"status": "error", "error": f"{type(e).__name__}: {e}"}
    finally:
        p.terminate()
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()


with open(out_path, "a") as f:
    for i, server in enumerate(need, 1):
        base = urls[server][0]["url"]
        for name, url, extra in variants(server, base):
            print(f"\n[{i}/{len(need)}] {server} ({name}): if a browser tab opens, sign in and approve", flush=True)
            r = dict(snapshot(url, extra), server=server, variant=name, via=MCP_REMOTE,
                     url=url.split("?")[0], taken=time.strftime("%Y-%m-%dT%H:%M:%S"))
            f.write(json.dumps(r) + "\n")
            f.flush()
            print(f"    -> {r['status']}, {len(r.get('tools') or [])} tools {str(r.get('error') or '')[:100]}", flush=True)
