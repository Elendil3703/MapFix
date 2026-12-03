"""Paper Section 3, Step 5 (name extraction, part 2): download the agent files of the
sampled repositories (192,148 files; their index is study/rq1/data/agent_files.jsonl.gz).

From the file lists of step6_trees.py, keep the files where one of the five agents
(or CI) can hold tool names (LOCATIONS: settings and permission files, agent
and skill definitions, prompt files, instruction files such as CLAUDE.md and
AGENTS.md, MCP configuration files, CI workflows), and download them with
GitHub GraphQL in batches.

Raw text can contain secrets, so it goes to RAW_DIR (keep it outside the
project); only the index is written to OUT. Resumable.

Usage: python3 step6_fetch.py TREES RAW_DIR OUT   (Python 3.10+; GITHUB_TOKEN as in step6_trees.py)
"""
import hashlib, json, os, re, sys, time, urllib.error, urllib.request

trees, raw, out = sys.argv[1:4]
os.makedirs(raw, exist_ok=True)
BATCH, MAX_BYTES = 25, 1_000_000
# (agent, location, path pattern); "all" = read by several agents
LOCATIONS = [
    ("claude", "settings", r"(^|/)\.claude/settings(\.local)?\.json$"),
    ("claude", "subagent", r"(^|/)\.claude/agents/.+\.md$"),
    ("claude", "command", r"(^|/)\.claude/commands/.+\.md$"),
    ("all", "skill", r"(^|/)SKILL\.md$"),
    ("claude", "instructions", r"(^|/)CLAUDE(\.local)?\.md$"),
    ("all", "instructions", r"(^|/)AGENTS\.md$"),
    ("ci", "workflow", r"^\.github/workflows/[^/]+\.ya?ml$"),
    ("cursor", "permissions", r"(^|/)\.cursor/(cli|permissions)\.json$"),
    ("cursor", "rules", r"(^|/)\.cursor/rules/.+\.mdc?$|(^|/)\.cursorrules$"),
    ("vscode", "prompt", r"(^|/)\.github/prompts/.+\.prompt\.md$"),
    ("vscode", "agent", r"(^|/)\.github/(agents|chatmodes)/.+\.md$"),
    ("vscode", "instructions", r"(^|/)\.github/(copilot-instructions\.md|instructions/.+\.md)$"),
    ("vscode", "settings", r"(^|/)\.vscode/settings\.json$"),
    ("codex", "config", r"(^|/)\.codex/config\.toml$"),
    ("codex", "prompt", r"(^|/)\.codex/(prompts|skills)/.+\.md$"),
    ("opencode", "config", r"(^|/)opencode\.jsonc?$"),
    ("opencode", "agent", r"(^|/)\.opencode/(agents?|commands?)/.+\.md$"),
    ("all", "mcp_config", r"(^|/)(\.mcp\.json|\.cursor/mcp\.json|\.vscode/mcp\.json)$"),
]
SKIP = re.compile(r"(^|/)(node_modules|vendor|\.venv|dist|build)/")
COMPILED = [(a, l, re.compile(p)) for a, l, p in LOCATIONS]


def token():
    """GitHub token from the GITHUB_TOKEN environment variable (never printed or written)."""
    t = os.environ.get("GITHUB_TOKEN", "").strip()
    if not t:
        raise SystemExit("set GITHUB_TOKEN to a GitHub token with read access to public repositories")
    return t


TOKEN = token()


def graphql(query):
    body = json.dumps({"query": query}).encode()
    while True:
        req = urllib.request.Request("https://api.github.com/graphql", data=body, method="POST",
                                     headers={"Authorization": f"Bearer {TOKEN}", "User-Agent": "mcp-dataset-step6"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (403, 429, 502, 503, 504):
                time.sleep(int(e.headers.get("Retry-After", 30)))
                continue
            return {"errors": [{"message": f"HTTP {e.code}"}]}
        except (urllib.error.URLError, TimeoutError):
            time.sleep(15)


def locate(path):
    if SKIP.search(path):
        return None
    for agent, loc, pat in COMPILED:
        if pat.search(path):
            return agent, loc
    return None


def key(repo, path):
    return hashlib.sha1(f"{repo}\0{path}".encode()).hexdigest()


todo = []
for line in open(trees):
    t = json.loads(line)
    for p in t["paths"]:
        hit = locate(p)
        if hit:
            todo.append((t["repo"], p, *hit))
done = set()
if os.path.exists(out):
    done = {(json.loads(l)["repo"], json.loads(l)["path"]) for l in open(out)}
todo = [x for x in todo if (x[0], x[1]) not in done]
print(len(todo), "files to fetch", flush=True)


def lit(s):
    return json.dumps(s)


with open(out, "a") as f:
    for i in range(0, len(todo), BATCH):
        batch = todo[i:i + BATCH]
        parts = []
        for j, (repo, path, _, _) in enumerate(batch):
            owner, name = repo.split("/", 1)
            parts.append(f'f{j}: repository(owner: {lit(owner)}, name: {lit(name)}) '
                         f'{{ object(expression: {lit("HEAD:" + path)}) {{ ... on Blob {{ byteSize isBinary text }} }} }}')
        res = graphql("query { " + " ".join(parts) + " }")
        d = res.get("data") or {}
        for j, (repo, path, agent, loc) in enumerate(batch):
            obj = ((d.get(f"f{j}") or {}).get("object")) or {}
            text = obj.get("text")
            ok = text is not None and not obj.get("isBinary") and (obj.get("byteSize") or 0) <= MAX_BYTES
            if ok:
                open(os.path.join(raw, key(repo, path) + ".txt"), "w").write(text)
            f.write(json.dumps({"repo": repo, "path": path, "agent": agent, "location": loc,
                                "bytes": obj.get("byteSize"), "fetched": ok, "key": key(repo, path)}) + "\n")
        f.flush()
        if (i // BATCH) % 40 == 0:
            print(i + len(batch), "fetched", flush=True)
print("finished", flush=True)
