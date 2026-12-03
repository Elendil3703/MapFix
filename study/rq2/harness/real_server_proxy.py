"""Stands where mock_server.py stands, but connects a real MCP server (reverse check of paper RQ2; not used for reported numbers).
Looks up the package in a JSON map: {"package": {"cmd": [...]}} starts a stdio server, {"package": {"url": "..."}} posts each
message to a remote server. Passes messages both ways and appends every tools/call and its answer to $MOCK_LOG.
Usage (as an MCP command): python3 real_server_proxy.py MAP_JSON PACKAGE
"""
import json, os, subprocess, sys, threading, urllib.request

conf = json.load(open(sys.argv[1]))[sys.argv[2]]
log = open(os.environ["MOCK_LOG"], "a") if os.environ.get("MOCK_LOG") else None
pending, lock = {}, threading.Lock()


def record(m):
    with lock:
        call = pending.pop(m.get("id"), None)
    if call and log:
        res = m.get("result") or {}
        text = " ".join(c.get("text", "") for c in res.get("content", [])) or json.dumps(m.get("error") or "")
        log.write(json.dumps({"method": "tools/call", "tool": call["name"], "input": call.get("arguments"),
                              "result": text[:6000], "error": bool(res.get("isError") or m.get("error"))}) + "\n")
        log.flush()


def out(line):
    sys.stdout.write(line if line.endswith("\n") else line + "\n")
    sys.stdout.flush()


def note(m):
    if m.get("method") == "tools/call":
        with lock:
            pending[m["id"]] = m["params"]


if "url" in conf:
    session = None
    for line in sys.stdin:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        note(m)
        head = {"content-type": "application/json", "accept": "application/json, text/event-stream"}
        if session:
            head["mcp-session-id"] = session
        try:
            r = urllib.request.urlopen(urllib.request.Request(conf["url"], line.encode(), head), timeout=120)
            session = r.headers.get("mcp-session-id") or session
            body = r.read().decode()
        except Exception as e:
            if "id" in m:
                err = {"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32000, "message": str(e)[:300]}}
                record(err)
                out(json.dumps(err))
            continue
        for part in body.splitlines() if "data:" in body else [body]:
            part = part[5:].strip() if part.startswith("data:") else part.strip()
            if part.startswith("{"):
                msg = json.loads(part)
                record(msg)
                out(part)
else:
    srv = subprocess.Popen(conf["cmd"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)

    def down():
        for line in srv.stdout:
            try:
                record(json.loads(line))
            except ValueError:
                pass
            out(line)

    threading.Thread(target=down, daemon=True).start()
    for line in sys.stdin:
        try:
            note(json.loads(line))
        except ValueError:
            pass
        srv.stdin.write(line)
        srv.stdin.flush()
    srv.terminate()
