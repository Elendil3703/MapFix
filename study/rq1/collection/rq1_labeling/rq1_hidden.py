"""Deleted tools, first pass: does the code of the new release still contain the name of the deleted tool?
Output published as the field in_new_code of dataset/deleted_tools.jsonl. deleted_tool_options.py then
determines which deleted tools an option makes available again (paper Section 4.1.2).

For every tool classed 1→0 (deleted) in rq1_coded.jsonl, download the new version's
code into WORK_DIR without installing it (npm pack, pip download, or the
GitHub source tarball of the tag for Docker and git servers; for an "as of"
point such as 2.0.0+mcp-for-blender-2.1.5, the wrapped package's version,
where the tools are defined) and look for
the tool name as a quoted string in code and data files (.js .cjs .mjs .ts
.py .go .json, minus package.json, lock files and docs). Still present means
the tool most likely sits behind a flag, toolset or setting that is off by
default (or the name is kept for an alias or a deprecation message); for a
project using the default configuration the tool is gone either way.

Writes rq1_hidden.jsonl. Usage: python3 rq1_hidden.py DATA_DIR WORK_DIR   (Python 3.12+)
"""
import glob, json, os, re, subprocess, sys, tarfile, zipfile

data, work = sys.argv[1], sys.argv[2]
GITHUB = {"docker:ghcr.io/github/github-mcp-server": "github/github-mcp-server",
          "git:https://github.com/oraios/serena": "oraios/serena"}
CODE = re.compile(r"\.(c?m?js|ts|py|go|json)$")
SKIP = re.compile(r"(^|/)(package(-lock)?\.json|.*\.lock|CHANGELOG.*|README.*|docs?/.*)$", re.I)
versions = json.load(open(os.path.join(data, "versions.json")))


def fetch(sid, v):
    kind, name = sid.split(":", 1)
    d = os.path.join(work, re.sub(r"\W", "_", f"{sid}_{v}"))
    if os.path.exists(os.path.join(d, ".done")):
        return d
    os.makedirs(d, exist_ok=True)
    if kind == "npm":
        subprocess.run(["npm", "pack", f"{name}@{v}", "--pack-destination", d, "-q"], capture_output=True)
        for t in glob.glob(d + "/*.tgz"):
            tarfile.open(t).extractall(d, filter="data")
    elif kind == "pypi":
        subprocess.run([sys.executable, "-m", "pip", "download", "--no-deps", "-d", d, f"{name}=={v}", "-q"],
                       capture_output=True)
        for f in glob.glob(d + "/*.whl"):
            zipfile.ZipFile(f).extractall(d)
        for f in glob.glob(d + "/*.tar.gz"):
            tarfile.open(f).extractall(d, filter="data")
    else:
        t = os.path.join(d, "src.tgz")
        with open(t, "wb") as f:
            subprocess.run(["gh", "api", f"repos/{GITHUB[sid]}/tarball/{v}"], stdout=f)
        tarfile.open(t).extractall(d, filter="data")
    open(os.path.join(d, ".done"), "w").close()
    return d


texts = {}


def text(d):
    if d not in texts:
        parts = []
        for p in glob.glob(d + "/**/*", recursive=True, include_hidden=True):
            rel = os.path.relpath(p, d)
            if os.path.isfile(p) and CODE.search(p) and not SKIP.search(rel) and "node_modules" not in rel \
                    and os.path.getsize(p) < 20_000_000:
                parts.append(open(p, encoding="utf-8", errors="replace").read())
        texts[d] = "\n".join(parts)
    return texts[d]


rows = [json.loads(l) for l in open(os.path.join(data, "rq1_coded.jsonl"))]
with open(os.path.join(data, "rq1_hidden.jsonl"), "w") as f:
    for r in rows:
        if r["class"] != "1→0":
            continue
        sid, v = r["server"], next(x.get("install", x["version"]) for x in versions[r["server"]] if x["version"] == r["to"])
        if "+" in r["to"]:  # versions.py TIMELINE_DEPS label: <server version>+<package>-<version>
            pkg, _, pv = r["to"].split("+", 1)[1].rpartition("-")
            sid, v = f"{sid.split(':')[0]}:{pkg}", pv
        t = text(fetch(sid, v))
        present = bool(re.search(r"[\"'`]" + re.escape(r["tool"]) + r"[\"'`]", t))
        f.write(json.dumps({"server": r["server"], "from": r["from"], "to": r["to"], "tool": r["tool"],
                            "code_size": len(t), "in_new_code": present}) + "\n")
        f.flush()
        print(r["server"], r["to"], r["tool"], present, flush=True)
