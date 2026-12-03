"""Paper Section 3, Step 5 (name extraction, part 1): list the files of every sampled
repository (sample_projects.jsonl, published as dataset/projects.jsonl).

One GitHub REST call per repository (git/trees/HEAD?recursive=1). Saves the
path list, not file contents. Resumable: repositories already in the output
are skipped. Waits for the rate limit to reset when it runs out.

The GitHub token is read from the GITHUB_TOKEN environment variable and is
never printed or written anywhere.

Writes TREES (JSON lines: repo, status, truncated, paths).
Usage: python3 step6_trees.py DATA_DIR TREES   (Python 3.10+)
"""
import json, os, sys, time, urllib.error, urllib.request

data, out = sys.argv[1], sys.argv[2]


def token():
    """GitHub token from the GITHUB_TOKEN environment variable (never printed or written)."""
    t = os.environ.get("GITHUB_TOKEN", "").strip()
    if not t:
        raise SystemExit("set GITHUB_TOKEN to a GitHub token with read access to public repositories")
    return t


TOKEN = token()


def get(url):
    while True:
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {TOKEN}", "Accept": "application/vnd.github+json",
                                                   "User-Agent": "mcp-dataset-step6"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (403, 429) and e.headers.get("X-RateLimit-Remaining") == "0":
                wait = max(5, int(e.headers.get("X-RateLimit-Reset", time.time() + 60)) - int(time.time()) + 5)
                print(f"rate limit, waiting {wait}s", flush=True)
                time.sleep(wait)
                continue
            if e.code in (502, 503, 504):
                time.sleep(10)
                continue
            return e.code, None
        except (urllib.error.URLError, TimeoutError):
            time.sleep(10)


repos = sorted({json.loads(l)["repo"] for l in open(os.path.join(data, "sample_projects.jsonl"))})
done = set()
if os.path.exists(out):
    done = {json.loads(l)["repo"] for l in open(out)}
todo = [r for r in repos if r not in done]
print(len(repos), "repositories,", len(todo), "to list", flush=True)
with open(out, "a") as f:
    for i, repo in enumerate(todo, 1):
        status, body = get(f"https://api.github.com/repos/{repo}/git/trees/HEAD?recursive=1")
        paths = [t["path"] for t in (body or {}).get("tree", []) if t.get("type") == "blob"]
        f.write(json.dumps({"repo": repo, "status": status, "truncated": bool((body or {}).get("truncated")),
                            "paths": paths}) + "\n")
        f.flush()
        if i % 200 == 0:
            print(i, "listed", flush=True)
print("finished", flush=True)
