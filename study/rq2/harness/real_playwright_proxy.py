"""Stands where mock_server.py stands, but connects the real Playwright test MCP server (mock-server check of paper RQ2).
Passes stdio both ways and appends every tools/call and its answer to $MOCK_LOG. Each run gets its own copy of the small
Playwright project, so saved plans do not mix. The page under test is a local sign-in page on port 3000.
Usage (as an MCP command): python3 real_playwright_proxy.py PW_DIR
"""
import json, os, shutil, subprocess, sys, tempfile, threading

base = sys.argv[1]
top = tempfile.mkdtemp(prefix="rqpw-")
for n in os.listdir(base):
    if n != "node_modules" and os.path.isfile(os.path.join(base, n)):
        shutil.copy(os.path.join(base, n), top)
os.symlink(os.path.join(base, "node_modules"), os.path.join(top, "node_modules"))
srv = subprocess.Popen([os.path.join(top, "node_modules", ".bin", "playwright"), "run-test-mcp-server", "--headless"],
                       cwd=top, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
log = open(os.environ["MOCK_LOG"], "a") if os.environ.get("MOCK_LOG") else None
pending, lock = {}, threading.Lock()


def down():
    for line in srv.stdout:
        try:
            m = json.loads(line)
            with lock:
                call = pending.pop(m.get("id"), None)
            if call and log:
                text = " ".join(c.get("text", "") for c in (m.get("result") or {}).get("content", []))
                log.write(json.dumps({"method": "tools/call", "tool": call["name"], "input": call.get("arguments"),
                                      "result": text[:4000], "error": bool((m.get("result") or {}).get("isError"))}) + "\n")
                log.flush()
        except ValueError:
            pass
        sys.stdout.write(line)
        sys.stdout.flush()


threading.Thread(target=down, daemon=True).start()
for line in sys.stdin:
    try:
        m = json.loads(line)
        if m.get("method") == "tools/call":
            with lock:
                pending[m["id"]] = m["params"]
        if m.get("method") == "initialize":  # the test projects have no node_modules: keep the server on its own small project
            m["params"].get("capabilities", {}).pop("roots", None)
            line = json.dumps(m) + "\n"
    except ValueError:
        pass
    srv.stdin.write(line)
    srv.stdin.flush()
srv.terminate()
shutil.rmtree(top, ignore_errors=True)
