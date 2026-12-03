"""Paper Section 3, Step 1 (config search), part 1: collect MCP client config files via GitHub code search.

Code search returns at most 1,000 results per query, so each query is split
by file size until every bucket fits. Progress is saved after each bucket, so
the script can be stopped and resumed.

Usage: python3 search.py OUT_DIR
"""
import json, os, subprocess, sys, time

QUERIES = {
    "claude": "filename:.mcp.json mcpServers",
    "cursor": "path:.cursor filename:mcp.json mcpServers",
    "vscode": "path:.vscode filename:mcp.json servers",
    "codex": "path:.codex filename:config.toml mcp_servers",
    "opencode": "filename:opencode.json mcp",
    "opencode_jsonc": "filename:opencode.jsonc mcp",
}
CLIENT = {"opencode_jsonc": "opencode"}  # query name -> client written to the hits
MAX_SIZE = 400_000
PAUSE = 6.5  # code search allows 10 requests per minute

out = sys.argv[1]
os.makedirs(out, exist_ok=True)
state_path = os.path.join(out, "search_state.json")
hits_path = os.path.join(out, "search_hits.jsonl")
state = json.load(open(state_path)) if os.path.exists(state_path) else {"done": [], "log": []}
done = set(map(tuple, state["done"]))


def api(q, page, per_page=100):
    while True:
        r = subprocess.run(["gh", "api", "-X", "GET", "search/code", "-f", f"q={q}",
                            "-f", f"per_page={per_page}", "-f", f"page={page}"],
                           capture_output=True, text=True)
        time.sleep(PAUSE)
        if r.returncode == 0:
            return json.loads(r.stdout)
        err = r.stderr + r.stdout
        if "rate limit" in err.lower() or "403" in err or "429" in err:
            print("rate limited, sleeping 70s", flush=True)
            time.sleep(70)
            continue
        if "422" in err:  # page beyond the 1,000 cap
            return {"items": [], "total_count": 0}
        print("error:", err[:200], flush=True)
        time.sleep(30)


def save():
    state["done"] = sorted(done)
    json.dump(state, open(state_path, "w"))


def collect(name, base, lo, hi):
    key = (name, lo, hi)
    if key in done:
        return
    q = f"{base} size:{lo}..{hi}"
    first = api(q, 1)
    total = first.get("total_count", 0)
    if total > 1000 and hi > lo:
        mid = (lo + hi) // 2
        collect(name, base, lo, mid)
        collect(name, base, mid + 1, hi)
        done.add(key); save()
        return
    items = first.get("items", [])
    page = 2
    while len(items) < min(total, 1000) and page <= 10:
        more = api(q, page).get("items", [])
        if not more:
            break
        items += more
        page += 1
    with open(hits_path, "a") as f:
        for it in items:
            f.write(json.dumps({"client": CLIENT.get(name, name), "repo": it["repository"]["full_name"],
                                "path": it["path"], "sha": it["sha"]}) + "\n")
    state["log"].append({"client": name, "lo": lo, "hi": hi, "total": total, "got": len(items)})
    print(f"{name} {lo}..{hi}: total {total}, got {len(items)}", flush=True)
    done.add(key); save()


for name, base in QUERIES.items():
    collect(name, base, 0, MAX_SIZE)
print("finished", flush=True)
