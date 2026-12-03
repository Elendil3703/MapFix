"""RQ2 experiment, step 2b: a shallow clone of each repository, so the agent
works in the real project (its code, docs and agent files), not in a folder
of configuration files alone.

git clone --depth 1 without checkout, then only files up to 512 KB are
checked out (sparse checkout); the .git folder is removed. Nothing in the clone is executed: the runs disallow Bash, hooks are
replaced (build_projects.py), and no package is installed. Strings that look
like keys or tokens are redacted in every text file.

Third-party data: WORK_DIR must be outside the project. Writes
WORK_DIR/clones/<repo slug>/ and WORK_DIR/clone_log.jsonl.
Usage: python3 -I clone_repos.py PROJECTS WORK_DIR
"""
import json, os, re, shutil, subprocess, sys

projects, work = sys.argv[1:3]
MAX_BYTES = 512 * 1024
TOKEN = re.compile(r"(?<![A-Za-z0-9_-])(?:"
                   r"sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|"
                   r"xox[abpr]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{30,}|eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
                   r")")  # not inside a word: "task-master-ai__get_task" is no key
KEYVAL = re.compile(r"((?:api[_-]?key|token|secret|password)[\"']?\s*[:=]\s*[\"'])([^\"'\s]{12,})", re.I)

repos = sorted({json.loads(l)["repo"] for l in open(projects)})
logp = os.path.join(work, "clone_log.jsonl")
done = {json.loads(l)["repo"] for l in open(logp)} if os.path.exists(logp) else set()
log = open(logp, "a")
for repo in repos:
    if repo in done:
        continue
    dest = os.path.join(work, "clones", repo.replace("/", "__"))
    shutil.rmtree(dest, ignore_errors=True)
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_LFS_SKIP_SMUDGE="1")
    git = lambda *a: subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *a], capture_output=True, text=True,
                                    timeout=900, env=env)
    r = git("clone", "-q", "--depth", "1", "--filter=blob:none", "--no-checkout", f"https://github.com/{repo}.git", dest)
    if r.returncode == 0:  # check out only files up to MAX_BYTES (a checkout would fetch every blob)
        sha = git("-C", dest, "rev-parse", "HEAD").stdout.strip()  # sizes from the API: ls-tree -l would fetch blobs
        t = subprocess.run(["gh", "api", f"repos/{repo}/git/trees/{sha}?recursive=1"], capture_output=True, text=True)
        small = [e["path"] for e in json.loads(t.stdout or "{}").get("tree", [])
                 if e.get("type") == "blob" and e.get("size", MAX_BYTES + 1) <= MAX_BYTES]
        git("-C", dest, "sparse-checkout", "init", "--no-cone")
        open(os.path.join(dest, ".git", "info", "sparse-checkout"), "w").write(
            "".join("/" + re.sub(r"([*?\[\\!#])", r"\\\1", f) + "\n" for f in small))
        r = git("-C", dest, "checkout", "-q", "HEAD")
    shutil.rmtree(os.path.join(dest, ".git"), ignore_errors=True)
    n = redacted = size = 0
    for root, _, files in os.walk(dest):
        for name in files:
            fp = os.path.join(root, name)
            if os.path.islink(fp):
                os.remove(fp)  # a link could point outside the clone
                continue
            n += 1
            size += os.path.getsize(fp)
            try:
                text = open(fp, encoding="utf-8").read()
            except (UnicodeDecodeError, OSError):
                continue
            new = KEYVAL.sub(r"\1REDACTED", TOKEN.sub("REDACTED", text))
            if new != text:
                open(fp, "w", encoding="utf-8").write(new)
                redacted += 1
    log.write(json.dumps({"repo": repo, "ok": r.returncode == 0, "files": n, "mb": round(size / 1e6, 1),
                          "redacted_files": redacted, "err": r.stderr[-200:] if r.returncode else ""}) + "\n")
    log.flush()
    print(repo, r.returncode, n, round(size / 1e6, 1), flush=True)
