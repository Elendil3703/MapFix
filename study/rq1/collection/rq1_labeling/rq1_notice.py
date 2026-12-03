"""Paper Section 4.1.3 (disclosure of removals): collect the release notes of each update that removes
tools and classify its version bump. The labeled result is dataset/release_notes.jsonl (see
analysis/rq1_summary.py).

For every comparable version pair with removed tools (rq1_removed.jsonl),
collect the release notes of all versions published after the old version up
to the new one:
  - GitHub releases of the server's repository whose tag or title contains
    the version number (monorepos: the tag must also name the package, see
    TAG_HINT);
  - the section for that version in CHANGELOG.md of the new version's npm
    package (downloaded into WORK_DIR with npm pack, never installed), and in
    the repository's CHANGELOG.md at HEAD (CHANGELOG_PATHS for monorepos and
    moved repositories; earlier Azure MCP releases are in Azure/azure-mcp).
Then record how many removed tool names appear in the notes, and whether
they use words such as remove / rename / deprecate / breaking.

The version bump is the change between the two version numbers: major,
minor or patch; for 0.x versions "0.x-minor" / "0.x-patch" (semver allows
anything below 1.0; npm's ^ treats a 0.x minor like a major); "calver" for
date-based numbers such as 2025.4.8 and for a switch between schemes. For an
"as of" point (versions.py TIMELINE_DEPS) the bump is that of the wrapped package.

Writes rq1_notice.jsonl. Usage: python3 rq1_notice.py DATA_DIR WORK_DIR   (Python 3.12+)
"""
import collections, glob, json, os, re, subprocess, sys, tarfile

data, work = sys.argv[1], sys.argv[2]
os.makedirs(work, exist_ok=True)
REPO = {"docker:ghcr.io/github/github-mcp-server": "github/github-mcp-server",
        "docker:hashicorp/terraform-mcp-server": "hashicorp/terraform-mcp-server",
        "git:https://github.com/oraios/serena": "oraios/serena",
        "npm:@21st-dev/magic": "21st-dev/magic-mcp", "npm:@angular/cli": "angular/angular-cli",
        "npm:@azure-devops/mcp": "microsoft/azure-devops-mcp", "npm:@azure/mcp": "microsoft/mcp",
        "npm:@browsermcp/mcp": "BrowserMCP/mcp", "npm:@claude-flow/cli": "ruvnet/claude-flow",
        "npm:@magicuidesign/mcp": "magicuidesign/mcp", "npm:@mastra/mcp-docs-server": "mastra-ai/mastra",
        "npm:@modelcontextprotocol/server-puppeteer": "modelcontextprotocol/servers-archived",
        "npm:@notionhq/notion-mcp-server": "makenotion/notion-mcp-server",
        "npm:@playwright/mcp": "microsoft/playwright-mcp", "npm:@shopify/dev-mcp": "Shopify/dev-mcp",
        "npm:@supabase/mcp-server-supabase": "supabase-community/supabase-mcp",
        "npm:@upstash/context7-mcp": "upstash/context7", "npm:chrome-devtools-mcp": "ChromeDevTools/chrome-devtools-mcp",
        "npm:exa-mcp-server": "exa-labs/exa-mcp-server", "npm:figma-developer-mcp": "GLips/Figma-Context-MCP",
        "npm:firebase-tools": "firebase/firebase-tools", "npm:firecrawl-mcp": "firecrawl/firecrawl-mcp-server",
        "npm:mongodb-mcp-server": "mongodb-js/mongodb-mcp-server", "npm:next-devtools-mcp": "vercel/next-devtools-mcp",
        "npm:nx-mcp": "nrwl/nx-console", "npm:playwright": "microsoft/playwright",
        "npm:task-master-ai": "eyaltoledano/claude-task-master", "npm:tavily-mcp": "tavily-ai/tavily-mcp",
        "npm:xcodebuildmcp": "getsentry/XcodeBuildMCP", "pypi:blender-mcp": "ahujasid/blender-mcp",
        "pypi:mcp-server-git": "modelcontextprotocol/servers"}
# more places with release notes: repositories the server moved from, and changelogs
# outside the repository root
MORE_RELEASES = {"npm:@azure/mcp": ["Azure/azure-mcp"]}
CHANGELOG_PATHS = {"npm:@azure/mcp": [("Azure/azure-mcp", "CHANGELOG.md"),
                                      ("microsoft/mcp", "servers/Azure.Mcp.Server/CHANGELOG.md")]}
# repositories that release several packages: the tag must also contain this
TAG_HINT = {"npm:@azure/mcp": "azure", "npm:@mastra/mcp-docs-server": "mcp-docs-server", "npm:nx-mcp": "mcp",
            "pypi:mcp-server-git": None}
WORDS = re.compile(r"(?i)\b(remov\w*|renam\w*|deprecat\w*|breaking|replac\w*|consolidat\w*|merg\w*|drop\w*|delet\w*)\b")


def releases(repo):
    path = os.path.join(work, repo.replace("/", "__") + ".releases.json")
    if not os.path.exists(path):
        r = subprocess.run(["gh", "api", "--paginate", f"repos/{repo}/releases", "--jq",
                            ".[] | {tag: .tag_name, name: .name, body: .body}"], capture_output=True, text=True)
        rows = [json.loads(l) for l in r.stdout.splitlines() if l.strip()] if r.returncode == 0 else []
        json.dump(rows, open(path, "w"))
    return json.load(open(path))


def repo_changelog(repo, path):
    cache = os.path.join(work, (repo + "__" + path).replace("/", "__"))
    if not os.path.exists(cache):
        r = subprocess.run(["gh", "api", f"repos/{repo}/contents/{path}", "-H", "Accept: application/vnd.github.raw"],
                           capture_output=True, text=True)
        open(cache, "w").write(r.stdout if r.returncode == 0 else "")
    return open(cache).read()


def vpat(v):
    return re.compile(r"(?<![\d.])v?" + re.escape(v) + r"(?![\d.])")


def changelog(sid, v):
    kind, name = sid.split(":", 1)
    if kind != "npm":
        return ""
    d = os.path.join(work, re.sub(r"\W", "_", f"{name}_{v}"))
    if not os.path.exists(os.path.join(d, "package")):
        os.makedirs(d, exist_ok=True)
        subprocess.run(["npm", "pack", f"{name}@{v}", "--pack-destination", d, "-q"], capture_output=True)
        for t in glob.glob(d + "/*.tgz"):
            tarfile.open(t).extractall(d, filter="data")
    files = glob.glob(d + "/package/CHANGELOG*.md") + glob.glob(d + "/package/changelog*.md")
    return open(files[0], encoding="utf-8", errors="replace").read() if files else ""


def section(text, v):
    """The CHANGELOG section whose heading names version v."""
    lines, out, level = text.splitlines(), [], None
    for l in lines:
        m = re.match(r"^(#+)\s", l)
        if m and level is not None and len(m.group(1)) <= level:
            break
        if m and level is None and vpat(v).search(l):
            level = len(m.group(1))
        if level is not None:
            out.append(l)
    return "\n".join(out)


def num(v):
    # an "as of" point <server version>+<package>-<version> changes the wrapped package's version
    v = v.rpartition("-")[2] if "+" in v else v
    return tuple(int(x) for x in v.lstrip("v").split(".")[:3])


def bump(a, b):
    x, y = num(a), num(b)
    if x[0] >= 1000 or y[0] >= 1000:
        return "calver"
    if y[0] > x[0]:
        return "major"
    if y[0] == 0:
        return "0.x-minor" if y[1] > x[1] else "0.x-patch"
    return "minor" if y[1] > x[1] else "patch"


versions = json.load(open(os.path.join(data, "versions.json")))
removed = collections.OrderedDict()
for l in open(os.path.join(data, "rq1_removed.jsonl")):
    r = json.loads(l)
    removed.setdefault((r["server"], r["from"], r["to"]), []).append(r["tool"])

with open(os.path.join(data, "rq1_notice.jsonl"), "w") as f:
    for (sid, a, b), tools in removed.items():
        vs = versions[sid]
        pa = next(v["published"] for v in vs if v["version"] == a)
        pb = next(v["published"] for v in vs if v["version"] == b)
        window = sorted({v.get("install", v["version"]).lstrip("v") for v in vs if pa < v["published"] <= pb})
        notes, found = [], []
        rel = [r for repo in ([REPO[sid]] if REPO.get(sid) else []) + MORE_RELEASES.get(sid, []) for r in releases(repo)]
        hint = TAG_HINT.get(sid)
        for v in window:
            for r in rel:
                label = f"{r.get('tag') or ''} {r.get('name') or ''}"
                if vpat(v).search(label) and (not hint or hint in label.lower()):
                    notes.append(r.get("body") or "")
                    found.append(f"release {r['tag']}")
                    break
        logs = [("package", changelog(sid, b.split("+")[0].lstrip("v")) if sid.startswith("npm:") else "")]
        paths = CHANGELOG_PATHS.get(sid) or ([(REPO[sid], "CHANGELOG.md")] if REPO.get(sid) else [])
        logs += [(f"{repo}/{path}", repo_changelog(repo, path)) for repo, path in paths]
        for v in window:
            for where, log in logs:
                s = section(log, v)
                if s:
                    notes.append(s)
                    found.append(f"CHANGELOG {v} ({where})")
                    break
        text = "\n".join(notes)
        os.makedirs(os.path.join(work, "pair_notes"), exist_ok=True)  # the text, for reading by hand
        open(os.path.join(work, "pair_notes", re.sub(r"[^\w.-]+", "_", f"{sid}_{a}_{b}") + ".md"), "w").write(
            f"# {sid} {a} -> {b}\nRemoved tools: {', '.join(tools)}\nSources: {found}\n\n" + text)
        named = [t for t in tools if re.search(r"(?<![\w-])" + re.escape(t) + r"(?![\w-])", text)]
        f.write(json.dumps({"server": sid, "from": a, "to": b, "bump": bump(a, b), "window": window,
                            "sources": found, "notes_chars": len(text), "n_removed": len(tools),
                            "n_named": len(named), "named": named,
                            "words": sorted({w.lower() for w in WORDS.findall(text)})}) + "\n")
        print(sid, a, "->", b, bump(a, b), "sources", len(found), "named", len(named), "/", len(tools), flush=True)
