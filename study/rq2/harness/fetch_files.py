"""RQ2 experiment, step 2: get the files Claude Code reads for each project.

For every repository of projects.jsonl, take the step 6 index rows of files
Claude Code reads (.claude/**, CLAUDE.md, CLAUDE.local.md, AGENTS.md) plus
.mcp.json. Step 6 read each file at the repository's HEAD a few days earlier
and recorded its size, not its content hash; so read the same paths at HEAD
again (GitHub GraphQL, BATCH files per request, as step6_fetch.py does) and
record whether each file still has the size step 6 saw. Whether the stale
reference is still in the text is checked in make_task_inputs.py. Strings that look like keys or tokens are
replaced with REDACTED.

The files are third-party data that may hold secrets: WORK_DIR must be outside
the project. Writes WORK_DIR/files/<repo slug>/<path> and WORK_DIR/fetch_log.jsonl.
Usage: python3 fetch_files.py PROJECTS STEP6_INDEX WORK_DIR   (needs gh, logged in)
"""
import json, os, re, subprocess, sys

projects, index, work = sys.argv[1:4]
TOKEN = re.compile(r"(?<![A-Za-z0-9_-])(?:"
                   r"sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|"
                   r"xox[abpr]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{30,}|eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
                   r")")  # not inside a word: "task-master-ai__get_task" is no key
KEYVAL = re.compile(r"((?:api[_-]?key|token|secret|password)[\"']?\s*[:=]\s*[\"'])([^\"'\s]{12,})", re.I)


def wanted(path):
    base = path.rsplit("/", 1)[-1]
    return "/.claude/" in "/" + path or base in ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", ".mcp.json")


def redact(data):
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    return KEYVAL.sub(r"\1REDACTED", TOKEN.sub("REDACTED", text)).encode()


repos = {json.loads(l)["repo"] for l in open(projects)}
rows = {}
for line in open(index):
    r = json.loads(line)
    if r["repo"] in repos and r["fetched"] and wanted(r["path"]):
        rows.setdefault(r["repo"], {})[r["path"]] = r["bytes"]
BATCH = 40
os.makedirs(work, exist_ok=True)
logp = os.path.join(work, "fetch_log.jsonl")
done = {json.loads(l)["repo"] for l in open(logp)} if os.path.exists(logp) else set()
log = open(logp, "a")
for repo in sorted(rows):
    if repo in done:
        continue
    want, got = rows[repo], {}
    owner, name = repo.split("/", 1)
    paths = sorted(want)
    for i in range(0, len(paths), BATCH):
        part = paths[i:i + BATCH]
        fields = " ".join(f"f{j}: object(expression: {json.dumps('HEAD:' + q)}) {{ ... on Blob {{ isBinary text }} }}"
                          for j, q in enumerate(part))
        q = f"query {{ repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) {{ {fields} }} }}"
        r = subprocess.run(["gh", "api", "graphql", "-f", f"query={q}"], capture_output=True, text=True)
        data = ((json.loads(r.stdout or "{}").get("data") or {}).get("repository") or {}) if r.returncode == 0 else {}
        for j, q_path in enumerate(part):
            obj = data.get(f"f{j}") or {}
            if obj.get("text") is not None and not obj.get("isBinary"):
                got[q_path] = obj["text"].encode()
    for path, data in got.items():
        dest = os.path.join(work, "files", repo.replace("/", "__"), path)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        open(dest, "wb").write(redact(data))
    log.write(json.dumps({"repo": repo, "wanted": len(want), "got": len(got),
                          "same_size": sum(len(d) == want[p] for p, d in got.items())}) + "\n")
    log.flush()
    print(repo, len(got), "/", len(want), flush=True)
