"""RQ3 with OpenCode: rebuild each run's diff without the files OpenCode generates.

OpenCode installs its own plugin package into .opencode/ when a project has that folder
(node_modules, package.json, .gitignore, bun.lock), in the background, and run_opencode.py's first
version added them to the diff with `git add -f`. Up to 3,657 files, so the kept text, cut at
20,000 or 200,000 characters, lost the agent's real edits. Found before any labeling.

The session database holds the patch of every edit. This replays them in order on the test project
in a new git repository and takes the diff from there. A run stops the script unless:
- every name recorded as left in the files at the end of the run (stale_after) is still found;
- the lines deleted match the recorded total: generated files add lines but delete none.

Keeps the first version as <run>.post_raw.json and rewrites `diff` and `diff_text` in <run>.post.json.
Usage: python3 -I fix_opencode_diffs.py WORK_DIR
"""
import glob, json, os, re, shutil, subprocess, sys, tempfile

work = sys.argv[1]
LIMITS = {"results": 20000, "results_repair": 200000}
RUN_DIR = "/private/tmp/rqo/work/"
GENERATED = re.compile(r"(^|/)(node_modules/|\.opencode/(package\.json|package-lock\.json|bun\.lockb?|\.gitignore)$)")


def holds(path, tool, alias):
    """the name alone, or in OpenCode's form <alias>_<tool>; not as part of a longer word"""
    if not os.path.isfile(path):
        return False
    spelled = re.sub(r"[^A-Za-z0-9_-]", "_", alias) + "_"
    return re.search(r"(?:(?<![A-Za-z0-9-])(?<![A-Za-z0-9]_)|(?<=" + re.escape(spelled) + r"))" + re.escape(tool) + r"(?![\w-])",
                     open(path, encoding="utf-8", errors="replace").read()) is not None


def deleted(stat):
    m = re.search(r"(\d+) deletions?\(-\)", stat.strip().splitlines()[-1]) if stat.strip() else None
    return int(m.group(1)) if m else 0


def patches(stem):
    """the text of every edit that went through, in order"""
    out = []
    for line in open(stem + ".parts.jsonl", errors="replace"):
        x = json.loads(line)["part"]
        s = x.get("state") or {}
        if x.get("type") != "tool" or s.get("status") != "completed":
            continue
        if x.get("tool") == "apply_patch":
            out.append(s["input"]["patchText"])
        elif x.get("tool") in ("edit", "write", "multiedit"):
            raise SystemExit(f"{stem}: tool {x['tool']} not handled")
    return out


def find(lines, want, start):
    """where `want` sits at or after start: exact, then ignoring spaces at line ends, then at both ends"""
    for norm in (lambda t: t, str.rstrip, str.strip):
        w = [norm(t) for t in want]
        for i in range(start, len(lines) - len(want) + 1):
            if [norm(t) for t in lines[i:i + len(want)]] == w:
                return i
    return None


def update(path, body, stem):
    text = open(path, encoding="utf-8", errors="surrogateescape", newline="").read()
    lines = text.split("\n")
    cursor, hunk = 0, []

    def flush():
        nonlocal cursor, hunk, lines
        if not hunk:
            return
        old = [l[1:] for l in hunk if l[:1] in (" ", "-") or l == ""]
        new = [l[1:] for l in hunk if l[:1] in (" ", "+") or l == ""]
        at = find(lines, old, cursor) if old else len(lines) - (lines[-1] == "")
        if at is None:
            at = find(lines, old, 0)
        assert at is not None, (stem, path, old[:3])
        lines[at:at + len(old)] = new
        cursor, hunk = at + len(new), []

    for l in body:
        if l.startswith("@@"):
            flush()
            head = l[2:].strip()
            if head:
                at = next((i for i in range(cursor, len(lines)) if head in lines[i]), None)
                if at is not None:
                    cursor = at + 1
        elif l.startswith("*** End of File"):
            flush()
        else:
            hunk.append(l)
    flush()
    open(path, "w", encoding="utf-8", errors="surrogateescape", newline="").write("\n".join(lines))


def replay(rd, run_dir, text, stem):
    """one apply_patch call: *** Add File, *** Delete File, *** Update File with hunks, *** Move to"""
    def resolve(p):
        p = p.strip()
        if p.startswith(RUN_DIR):
            p = p[len(RUN_DIR):]
        else:
            assert not os.path.isabs(p), (stem, p)
            p = os.path.normpath(os.path.join(os.path.relpath(run_dir, RUN_DIR.rstrip("/")), p))
        assert not p.startswith(".."), (stem, p)
        return os.path.join(rd, p)
    lines = text.split("\n")
    ops, cur = [], None
    for l in lines:
        m = re.match(r"\*\*\* (Add File|Delete File|Update File): (.*)$", l)
        if m:
            cur = [m.group(1), resolve(m.group(2)), None, []]
            ops.append(cur)
        elif l.startswith("*** Move to:"):
            cur[2] = resolve(l.split(":", 1)[1])
        elif l.startswith(("*** Begin Patch", "*** End Patch")):
            cur = None if l.startswith("*** End") else cur
        elif cur is not None:
            cur[3].append(l)
    for kind, path, move, body in ops:
        if body and body[-1] == "":
            body = body[:-1]
        if kind == "Add File":
            os.makedirs(os.path.dirname(path), exist_ok=True)
            open(path, "w", encoding="utf-8", errors="surrogateescape", newline="").write("".join(x[1:] + "\n" for x in body))
        elif kind == "Delete File":
            os.remove(path)
        else:
            update(path, body, stem)
            if move:
                os.makedirs(os.path.dirname(move), exist_ok=True)
                os.replace(path, move)


PROJECT = {p["id"]: p for f in ("opencode_units.jsonl", "opencode_groups.jsonl")
           for p in map(json.loads, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", f)))}
summary = []
for folder, limit in LIMITS.items():
    for post_path in sorted(glob.glob(os.path.join(work, folder, "*.post.json"))):
        stem = post_path[:-len(".post.json")]
        raw = stem + ".post_raw.json"
        post = json.load(open(raw if os.path.exists(raw) else post_path))
        if not os.path.exists(raw):
            shutil.copyfile(post_path, raw)
        tmp = tempfile.mkdtemp(dir=os.path.join(work))
        rd = os.path.join(tmp, "work")
        shutil.copytree(os.path.join(work, "projects", post["project"], "tree"), rd)
        git = lambda *a: subprocess.run(["git", "-c", "gc.auto=0", "-C", rd, *a], capture_output=True, text=True)
        git("init", "-q")
        git("add", "-A", "-f")
        git("-c", "user.email=x@y", "-c", "user.name=x", "commit", "-qm", "base")
        changes = patches(stem)
        for c in changes:
            replay(rd, post["run_dir"], c, post["run"])
        git("add", "-A", "-f")
        stat, text = git("diff", "--cached", "--stat=200").stdout, git("diff", "--cached").stdout
        # the first version missed <alias>_<tool>, so a name it found must still be found, and the rest are counted again
        alias = PROJECT[post["project"]]["alias"]
        lost = [x["tool"] for x in post["stale_after"] if x["still"] and not holds(os.path.join(rd, x["path"]), x["tool"], alias)]
        assert not lost, (post["run"], "stale_after differs", lost)
        post["stale_after"] = [{**x, "still": holds(os.path.join(rd, x["path"]), x["tool"], alias)} for x in post["stale_after"]]
        assert deleted(stat) == deleted(post["diff"]), (post["run"], "deletions", deleted(stat), deleted(post["diff"]))
        assert not [l for l in stat.splitlines()[:-1] if GENERATED.search(l.split("|")[0].strip())], post["run"]
        post["diff_with_generated_files"] = post["diff"].strip().splitlines()[-1] if post["diff"].strip() else ""
        post["diff"], post["diff_text"] = stat, text[:limit]
        json.dump(post, open(post_path, "w"), indent=1)
        shutil.rmtree(tmp, ignore_errors=True)
        summary.append((post["run"], len(stat.splitlines()[:-1]), len(changes), post["diff_with_generated_files"][:40], len(text) > limit))
for s in summary:
    print(*s, sep="  ")
