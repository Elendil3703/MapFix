"""RQ3.2: when did projects stop referring to a tool their server removed?

For each (server, project) pair of the step 4 sample whose server removed tools
(RQ1) that are not back in its newest version, follow every file at the step 6
locations through the repository's history and record, per file and removed
tool, the commits at which a reference appears or disappears.

A reference is either structured, as in step 6 (step6_position.needle): the
form the agent uses with the server's name, e.g. mcp__<alias>__<tool>,
Mcp(<alias>:<tool>), <alias>/<tool>, <alias>_<tool>; or a bare tool name, as
step 6 matches it in prose (step6_match.py): only names with "_", "-", "." or
an inner capital, not glued to other name characters (so not inside a
structured form). Bare matches need coding (is it this server's tool?); for
each one the first matching version's snippets go to OUT_DIR/bare_snippets.jsonl.
Aliases: every name the project's MCP configurations give the server
(entries.jsonl) plus those its step 6 references use; all of a server's
aliases are matched together.

Per repository: a bare clone without file contents (--filter=blob:none) of the
default branch; git log lists the commits that touched step 6 locations, and
only those files' contents are fetched. Nothing is checked out or executed;
the clone is deleted afterwards.

Writes OUT_DIR/timelines.jsonl: one line per (pair, file, tool) with the
commits (time, present in any form or not, file deleted; structured and bare
matches separately; whether the file then names a
tool that took the removed one over, or allows the whole server) in order, and, for RQ3.3, one
line per (pair, MCP configuration file, commit) with the package specs it
holds (kind "pin"); OUT_DIR/scan_log.jsonl.
Usage: python3 -I scan_history.py DATASET_DIR PAIRS OUT_DIR WORK_DIR [WORKERS]
  PAIRS: JSON lines with server and repo

Reference copy (replication package). It reads the dataset under its local file names: sample_projects.jsonl =
dataset/projects.jsonl, rq1_coded.jsonl = dataset/removed_tools.jsonl, server_list.json = dataset/servers.json,
version_pairs.jsonl = dataset/updates.jsonl, tools/<package>.jsonl = dataset/tool_lists/<package>.jsonl.gz. The
history scan clones public repositories; its intermediate outputs (timelines, snippets, coding items) hold repository
text and are not released. The case-level results are in ../results/ and are read by ../../reproduce_tables.py.
"""
import collections, concurrent.futures, json, os, re, shutil, subprocess, sys, time

ds, pairs_path, out, work = sys.argv[1:5]
workers = int(sys.argv[5]) if len(sys.argv) > 5 else 4
TC = r"[A-Za-z0-9_\-]"
LOCATIONS = [  # step6_fetch.py LOCATIONS, without the CI workflows (dropped from the paper)
    r"(^|/)\.claude/settings(\.local)?\.json$", r"(^|/)\.claude/agents/.+\.md$", r"(^|/)\.claude/commands/.+\.md$",
    r"(^|/)SKILL\.md$", r"(^|/)CLAUDE(\.local)?\.md$", r"(^|/)AGENTS\.md$",
    r"(^|/)\.cursor/(cli|permissions)\.json$", r"(^|/)\.cursor/rules/.+\.mdc?$|(^|/)\.cursorrules$",
    r"(^|/)\.github/prompts/.+\.prompt\.md$", r"(^|/)\.github/(agents|chatmodes)/.+\.md$",
    r"(^|/)\.github/(copilot-instructions\.md|instructions/.+\.md)$", r"(^|/)\.vscode/settings\.json$",
    r"(^|/)\.codex/config\.toml$", r"(^|/)\.codex/(prompts|skills)/.+\.md$", r"(^|/)opencode\.jsonc?$",
    r"(^|/)\.opencode/(agents?|commands?)/.+\.md$", r"(^|/)(\.mcp\.json|\.cursor/mcp\.json|\.vscode/mcp\.json)$"]
EXCLUDE = {"npm:nx-mcp"}  # its tools are listed only inside an Nx workspace: "removed" is a step 5 artefact
LOC = re.compile("|".join(f"(?:{p})" for p in LOCATIONS))
SKIP = re.compile(r"(^|/)(node_modules|vendor|\.venv|dist|build)/")
MCP_CONFIG = re.compile(r"(^|/)(\.mcp\.json|\.cursor/mcp\.json|\.vscode/mcp\.json|\.codex/config\.toml|opencode\.jsonc?)$")


def slug(sid):
    return re.sub(r"[^\w.-]+", "_", sid)


TOKEN = re.compile(r"(?<![A-Za-z0-9_-])(?:"
                   r"sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|"
                   r"xox[abpr]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{30,}|eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
                   r")")  # not inside a word: "task-master-ai__get_task" is no key
KEYVAL = re.compile(r"((?:api[_-]?key|token|secret|password)[\"']?\s*[:=]\s*[\"'])([^\"'\s]{12,})", re.I)


def redact(text):
    return KEYVAL.sub(r"\1<REDACTED>", TOKEN.sub("<REDACTED>", text))


def bare(tool):
    """step6_match.py's prose rule: only distinctive names, not glued to other name characters"""
    if not re.search(r"[_.\-]|[a-z][A-Z]", tool):
        return None
    return r"(?<![A-Za-z0-9_\-./])" + re.escape(tool) + r"(?![A-Za-z0-9_\-])"


def snippets(rx, text, n=3, w=240):
    out = []
    for m in rx.finditer(text):
        out.append(redact(text[max(0, m.start() - w):m.end() + w]))
        if len(out) == n:
            break
    return out


# files where step6_match.py accepts the OpenCode form <alias>_<tool> and the VS Code form <alias>/<tool>
OPENCODE_FORM = re.compile(r"(^|/)(opencode\.jsonc?|SKILL\.md|AGENTS\.md|\.mcp\.json|\.codex/config\.toml)$|(^|/)\.opencode/"
                           r"|(^|/)\.(cursor|vscode)/mcp\.json$|(^|/)\.github/(agents|chatmodes)/")
VSCODE_FORM = re.compile(r"(^|/)\.github/(prompts|agents|chatmodes|instructions)/|(^|/)\.github/copilot-instructions\.md$"
                         r"|(^|/)\.vscode/|(^|/)(SKILL\.md|AGENTS\.md|\.mcp\.json)$|(^|/)\.cursor/mcp\.json$")
KINDS = [(o, v) for o in (False, True) for v in (False, True)]


def kind(path):
    return bool(OPENCODE_FORM.search(path)), bool(VSCODE_FORM.search(path))


def patterns(alias, tool, current=frozenset(), k=(True, True)):
    """structured forms of one tool under one alias (step6_position.needle, forms with the server's name).
    k = whether the file takes the OpenCode form <alias>_<tool> and the VS Code form <alias>/<tool>
    (as in step6_match.py: elsewhere "exa_search" is just a setting's name). <alias>_<tool> is also
    left out when that string is itself a current tool of the server (puppeteer renamed navigate
    to puppeteer_navigate)."""
    a, t = re.escape(alias), re.escape(tool)
    n = re.sub(r"[^A-Za-z0-9_-]", "_", alias)  # how Claude Code writes the server name
    seps = (["_"] if k[0] and f"{alias}_{tool}" not in current else []) + (["/"] if k[1] else [])
    return [r"mcp__(?:" + a + "|" + re.escape(n) + r")__" + t + r"(?!" + TC + ")",
            r"Mcp\(\s*" + a + r"\s*:\s*" + t + r"\s*\)"] + \
        ([r"(?<![A-Za-z0-9_\-])" + a + "[" + "".join(seps) + "]" + t + r"(?!" + TC + ")"] if seps else [])


# removed tools per package: absent from the newest main-line version, with the date of the last removal
sel = json.load(open(os.path.join(ds, "server_list.json")))
package_of = {x["server"]: x["server"] for x in sel["local"]} | {x["server"]: x["package"] for x in sel["remote"]}
newest = {}
for line in open(os.path.join(ds, "version_pairs.jsonl")):
    p = json.loads(line)
    newest[p["server"]] = p["to"]
latest_tools = {}
for pkg, v in newest.items():
    for line in open(os.path.join(ds, "tools", slug(pkg) + ".jsonl")):
        r = json.loads(line)
        if r["version"] == v and r["status"] == "ok":
            latest_tools[pkg] = {t["name"] for t in r["tools"]}
removed = collections.defaultdict(dict)  # package -> tool -> (removal date, class, targets)
for line in open(os.path.join(ds, "rq1_coded.jsonl")):
    r = json.loads(line)
    if r["tool"] not in latest_tools.get(r["server"], set()):
        removed[r["server"]][r["tool"]] = {"date": r["to_date"][:10], "version": r["to"], "class": r["class"], "targets": r["targets"]}
aliases = collections.defaultdict(set)
for line in open(os.path.join(ds, "entries.jsonl")):
    e = json.loads(line)
    if e.get("server") and e.get("alias"):
        aliases[(e["server"], e["repo"])].add(e["alias"])
for line in open(os.path.join(ds, "step6_refs.jsonl")):
    r = json.loads(line)
    if r.get("alias"):
        aliases[(r["server"], r["repo"])].add(r["alias"])


def scan(repo, pairs):
    t0 = time.time()
    dest = os.path.join(work, repo.replace("/", "__") + ".git")
    shutil.rmtree(dest, ignore_errors=True)
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    git = lambda *a, **k: subprocess.run(["git", "-C", dest, "-c", "core.hooksPath=/dev/null", *a], capture_output=True,
                                         env=env, timeout=1800, **k)
    r = subprocess.run(["git", "clone", "-q", "--bare", "--single-branch", "--filter=blob:none",
                        f"https://github.com/{repo}.git", dest], capture_output=True, text=True, env=env, timeout=1800)
    if r.returncode:
        shutil.rmtree(dest, ignore_errors=True)
        return [], {"repo": repo, "ok": False, "err": r.stderr[-200:]}
    log = git("log", "--format=@%H %ct", "--name-status", "--no-renames", "--reverse").stdout.decode("utf-8", "replace")
    changes, cur = collections.defaultdict(list), None  # path -> [(commit, time, status)]
    for line in log.splitlines():
        if line.startswith("@"):
            h, ts = line[1:].split()
            cur = (h, int(ts))
        elif line.strip() and cur:
            status, _, path = line.partition("\t")
            if LOC.search(path) and not SKIP.search(path):
                changes[path].append((cur[0], cur[1], status[0]))
    head_time = int(git("log", "-1", "--format=%ct").stdout.decode().strip() or 0)
    # tool patterns of the repo's sampled servers
    tools = []
    for server in pairs:
        pkg = package_of[server]
        al = sorted(aliases[(server, repo)])
        wild = [r"mcp__(?:" + re.escape(a) + "|" + re.escape(re.sub(r"[^A-Za-z0-9_-]", "_", a)) + r")(?:__\*)?[\"'\s,\]]|(?<![A-Za-z0-9_\-])"
                + re.escape(a) + r"/\*" for a in al]
        wrx = re.compile("|".join(wild)) if wild else None
        for tool, info in removed.get(pkg, {}).items():
            cur = latest_tools.get(pkg, set())
            srx = {k: re.compile("|".join(x for a in al for x in patterns(a, tool, cur, k))) for k in KINDS} if al else None
            brx = re.compile(bare(tool)) if bare(tool) else None
            tgt = {k: [x for t in info["targets"] for x in [bare(t)] + [y for a in al for y in patterns(a, t, cur, k)] if x]
                   for k in KINDS}
            if srx or brx:
                tools.append((server, tool, info, srx, brx, {k: re.compile("|".join(v)) for k, v in tgt.items() if v}, wrx))
    pins = []  # how the MCP configuration names each sampled server's package, version included
    for server in pairs:
        pkg = package_of[server]
        name = pkg.split(":", 1)[1] if ":" in pkg else pkg
        if pkg.startswith(("npm:", "pypi:", "docker:")):
            pins.append((server, re.compile(re.escape(name) + r"(?:[@:=]=?[\w.\-^~<>=*]+)?(?![\w./-])")))
    pin_rows, snips = [], []
    rows, fetched = [], 0
    if tools or pins:
        # blob ids from the local trees, then fetch all missing contents in a few requests
        want = [(path, h) for path, cs in changes.items() for h, _, st in cs if st != "D"]
        oid = {}
        for i in range(0, len(want), 500):
            part = want[i:i + 500]
            r = git("rev-parse", *[f"{h}:{path}" for path, h in part])
            for (path, h), o in zip(part, r.stdout.decode().split()):
                oid[(path, h)] = o
        ids = sorted(set(oid.values()))
        for i in range(0, len(ids), 1000):
            git("fetch", "-q", "--filter=blob:none", "origin", *ids[i:i + 1000])
        fetched = len(ids)
        for path, cs in changes.items():
            states = collections.defaultdict(list)
            for h, ts, st in cs:
                if st == "D" or (path, h) not in oid:
                    text = None
                else:
                    blob = git("cat-file", "-p", oid[(path, h)])
                    text = blob.stdout.decode("utf-8", "replace") if blob.returncode == 0 else None
                if MCP_CONFIG.search(path):
                    for server, rx in pins:
                        pin_rows.append({"server": server, "repo": repo, "path": path, "t": ts, "commit": h[:12],
                                         "specs": sorted(set(rx.findall(text))) if text else None})
                k = kind(path)
                for server, tool, info, srx, brx, trx, wrx in tools:
                    trx = trx.get(k)
                    st = bool(text and srx and srx[k].search(text))
                    bm = bool(text and brx and brx.search(text))
                    if bm and not any(x[5] for x in states[(server, tool)]):
                        snips.append({"server": server, "repo": repo, "path": path, "tool": tool, "commit": h[:12],
                                      "snippets": snippets(brx, text)})
                    states[(server, tool)].append((ts, None if text is None else st or bm, h[:12],
                                                   bool(text and trx and trx.search(text)), bool(text and wrx and wrx.search(text)),
                                                   bm, st))
            for (server, tool), seq in states.items():
                if any(x[1] for x in seq):
                    info = removed[package_of[server]][tool]
                    rows.append({"server": server, "repo": repo, "path": path, "tool": tool, "removed": info,
                                 "mcp_config_file": bool(MCP_CONFIG.search(path)),
                                 "events": [{"t": ts, "present": s, "commit": h, "target": tg, "wildcard": wc,
                                             "structured": sm, "bare": bm} for ts, s, h, tg, wc, bm, sm in seq],
                                 "head_time": head_time})
    shutil.rmtree(dest, ignore_errors=True)
    rows += [dict(r, kind="pin") for r in pin_rows] + [dict(r, kind="snippet") for r in snips]
    return rows, {"repo": repo, "ok": True, "commits_touching": sum(len(v) for v in changes.values()), "files": len(changes),
                  "blobs": fetched, "rows": len(rows), "secs": round(time.time() - t0, 1)}


by_repo = collections.defaultdict(set)
for line in open(pairs_path):
    p = json.loads(line)
    if removed.get(package_of[p["server"]]) and p["server"] not in EXCLUDE:
        by_repo[p["repo"]].add(p["server"])
os.makedirs(out, exist_ok=True)
os.makedirs(work, exist_ok=True)
logp = os.path.join(out, "scan_log.jsonl")
done = {json.loads(l)["repo"] for l in open(logp)} if os.path.exists(logp) else set()
todo = [(r, s) for r, s in sorted(by_repo.items()) if r not in done]
print(len(todo), "repositories to scan", flush=True)
with open(os.path.join(out, "timelines.jsonl"), "a") as tf, open(logp, "a") as lf, \
        open(os.path.join(out, "bare_snippets.jsonl"), "a") as sf, \
        concurrent.futures.ThreadPoolExecutor(workers) as ex:
    for rows, info in ex.map(lambda x: scan(*x), todo):
        for r in rows:
            (sf if r.get("kind") == "snippet" else tf).write(json.dumps(r, ensure_ascii=False) + "\n")
        lf.write(json.dumps(info) + "\n")
        tf.flush()
        lf.flush()
        print(info, flush=True)
