"""Paper Section 3, Step 3 (input of the remote-server check): snapshot tools/list of each selected remote server
over Streamable HTTP, without credentials.

Each server is reached at its most common endpoint (remote_urls.json). The
result is one of: ok (tools listed anonymously), auth_required (HTTP 401/403;
oauth=true when the server advertises OAuth metadata, so a user login can
unlock it later), or error. Each run appends to
remote_snapshots/<date>.jsonl.

Usage: python3 remote_snapshot.py DATA_DIR [SERVER ...]   (default: all selected remote servers)
"""
import json, os, sys, time, urllib.error, urllib.request

data = sys.argv[1]
urls = json.load(open(os.path.join(data, "remote_urls.json")))
only = set(sys.argv[2:])
urls = {k: v for k, v in urls.items() if not only or k in only}
PROTOCOL = "2025-06-18"
outdir = os.path.join(data, "remote_snapshots")
os.makedirs(outdir, exist_ok=True)
out_path = os.path.join(outdir, time.strftime("%Y-%m-%d") + ".jsonl")


def post(url, body, session=None):
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "MCP-Protocol-Version": PROTOCOL, "User-Agent": "mcp-harvest/0.2 (research snapshot)"}
    if session:
        headers["Mcp-Session-Id"] = session
    req = urllib.request.Request(url, json.dumps(body).encode(), headers, method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read().decode("utf-8", "replace")
        sid = r.headers.get("Mcp-Session-Id") or session
        if "text/event-stream" in (r.headers.get("Content-Type") or ""):
            msgs = [json.loads(l[5:]) for l in raw.splitlines() if l.startswith("data:") and l[5:].strip()]
            msg = next((m for m in msgs if m.get("id") == body.get("id")), msgs[-1] if msgs else {})
        else:
            msg = json.loads(raw) if raw.strip() else {}
        return msg, sid


def snapshot(url):
    try:
        init, sid = post(url, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                               "params": {"protocolVersion": PROTOCOL, "capabilities": {},
                                          "clientInfo": {"name": "mcp-harvest", "version": "0.2"}}})
        if "result" not in init:
            return {"status": "init_error", "error": init.get("error")}
        try:
            post(url, {"jsonrpc": "2.0", "method": "notifications/initialized"}, sid)
        except urllib.error.HTTPError as e:
            if e.code not in (202, 204):
                raise
        tools, cursor = [], None
        for page in range(50):
            msg, sid = post(url, {"jsonrpc": "2.0", "id": 2 + page, "method": "tools/list",
                                  "params": {"cursor": cursor} if cursor else {}}, sid)
            if "result" not in msg:
                return {"status": "list_error", "error": msg.get("error"), "initialize": init["result"]}
            tools += msg["result"].get("tools", [])
            cursor = msg["result"].get("nextCursor")
            if not cursor:
                break
        return {"status": "ok", "initialize": init["result"], "tools": tools}
    except urllib.error.HTTPError as e:
        auth = e.headers.get("WWW-Authenticate") or ""
        if e.code in (401, 403):
            return {"status": "auth_required", "http": e.code, "oauth": "resource_metadata" in auth or "Bearer" in auth}
        return {"status": "error", "http": e.code, "error": e.read().decode("utf-8", "replace")[:300]}
    except Exception as e:
        return {"status": "error", "error": f"{type(e).__name__}: {e}"[:300]}


with open(out_path, "a") as f:
    for server, cands in urls.items():
        url = cands[0]["url"]
        r = dict(snapshot(url), server=server, url=url, taken=time.strftime("%Y-%m-%dT%H:%M:%S"))
        f.write(json.dumps(r) + "\n")
        print(f"{server:45s} {r['status']:14s} {len(r.get('tools') or [])} tools {r.get('http', '')} "
              f"{'oauth' if r.get('oauth') else ''} {str(r.get('error') or '')[:80]}", flush=True)
