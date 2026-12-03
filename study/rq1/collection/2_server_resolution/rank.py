"""Paper Section 3, Step 2 (server resolution): parse the fetched configs, identify each declared server and count
the repositories and owners that reference it.

Writes entries.jsonl (one row per declared server, secrets dropped) and
server_rank.csv. Forks, templates and missing files are excluded.

Usage: python3 rank.py DATA_DIR RAW_DIR   (Python 3.11+, for tomllib)
"""
import collections, csv, json, os, re, sys
from urllib.parse import urlparse

data, raw = sys.argv[1], sys.argv[2]
SEMVER = re.compile(r"^v?\d+\.\d+\.\d+([-+][\w.]+)?$")
TAGS = {"latest", "next", "canary", "beta", "alpha", "nightly"}
LOCAL_HOST = re.compile(r"^(localhost|127\.0\.0\.1|0\.0\.0\.0|host\.docker\.internal|\[::1\])$")
# wrap a remote URL given as an argument; found by checking which top packages are started
# with an http(s) URL argument in most configs (mcp-proxy-for-aws: 99% of 136)
PROXIES = {"mcp-remote", "supergateway"}
PY_PROXIES = {"mcp-proxy-for-aws"}
RUNNERS = {"tsx", "ts-node", "node", "bun", "deno", "vite-node"}  # run a local script
DOCKER_FLAGS_WITH_VALUE = {"-e", "--env", "-v", "--volume", "--name", "-p", "--publish", "--network",
                           "--env-file", "-w", "--workdir", "--mount", "--user", "-u", "--platform",
                           "--entrypoint", "--add-host", "--memory", "--cpus"}


def strip_jsonc(text):
    """Remove // and /* */ comments and trailing commas outside strings (JSONC, as VS Code,
    Cursor and OpenCode accept). A character scan, because comments often contain quotes;
    run twice so that a comma followed by a comment and then } is also dropped."""
    return _strip_once(_strip_once(text))


def _strip_once(text):
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\":
                out.append(text[i + 1:i + 2])
                i += 2
                continue
            if c == '"':
                in_str = False
        elif c == '"':
            in_str = True
            out.append(c)
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        elif c == ",":
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j < n and text[j] in "}]":
                i += 1
                continue
            out.append(c)
        else:
            out.append(c)
        i += 1
    return "".join(out)


def npm_spec(spec):
    i = spec.find("@", 1) if spec.startswith("@") else spec.find("@")
    name, ver = (spec, None) if i <= 0 else (spec[:i], spec[i + 1:])
    if ver is None:
        pin = "no-version"
    elif ver in TAGS:
        pin = "latest-tag"
    elif SEMVER.match(ver):
        pin = "exact"
    else:
        pin = "range"
    return "npm:" + name.lower(), pin


def py_spec(spec):
    if spec.startswith("git+"):
        return "git:" + re.sub(r"(\.git)?(@.*)?$", "", spec[4:]).lower(), "exact" if "@" in spec.rsplit("/", 1)[-1] else "no-version"
    m = re.match(r"^([A-Za-z0-9_.\-\[\]]+)\s*(==|@|>=|<=|~=|<|>)?\s*(.*)$", spec)
    name = re.sub(r"\[.*\]", "", m.group(1)).lower().replace("_", "-") if m else spec.lower()
    op, ver = (m.group(2), m.group(3)) if m else (None, "")
    if not op:
        pin = "no-version"
    elif op == "==" or (op == "@" and SEMVER.match(ver)):
        pin = "exact"
    elif op == "@" and ver in TAGS:
        pin = "latest-tag"
    else:
        pin = "range"
    return "pypi:" + name, pin


# Hosts that serve a different MCP server under each path (one per repository or product):
# the path is part of the server's identity. Found by checking, for the top 80 remote hosts,
# whether one path covers at least 90% of the configs; on other hosts the paths only select a
# transport (/sse, /mcp), a protocol version (/v1) or a scope (Sentry's /<org>/<project>).
MULTI_TENANT = {"gitmcp.io", "mcp.inkeep.com", "api.z.ai"}


def remote_id(url):
    if "${" in url or "{env:" in url or "{file:" in url:  # unresolved variables (VS Code, OpenCode)
        return None
    try:
        u = urlparse(url if "://" in url else "https://" + url)
        host = (u.hostname or "").lower()
    except ValueError:
        return None
    if not host or LOCAL_HOST.match(host) or host.endswith(".local"):
        return None
    if host in MULTI_TENANT:
        return "remote:" + host + (re.sub(r"/(mcp|sse)$", "", u.path.rstrip("/")) or "/")
    return "remote:" + host + (u.path.rstrip("/") if host in {"api.githubcopilot.com"} else "")


FLAGS_WITH_VALUE = {"--registry", "--prefix", "--cache", "--userconfig", "--python", "--index-url",
                    "--extra-index-url", "--with-editable", "--with-requirements", "--directory", "--env-file"}


def first_positional(args, skip=("dlx", "x", "exec", "run", "tool")):
    it = iter(range(len(args)))
    for j in it:
        a = args[j]
        if a in FLAGS_WITH_VALUE:
            next(it, None)
            continue
        if a in ("-p", "--package", "--from") and j + 1 < len(args):
            return args[j + 1]
        if a == "--with":
            next(it, None)
            continue
        if a.startswith(("--package=", "--from=")):
            return a.split("=", 1)[1]
        if a.startswith("-") or a in skip:
            continue
        if "${" in a:
            return None
        return a
    return None


def identify(cfg):
    """Return (server_id, pin_kind, transport) or (None, reason, None)."""
    if not isinstance(cfg, dict):
        return None, "other", None
    url = cfg.get("url") or cfg.get("serverUrl") or cfg.get("httpUrl")
    if url:
        rid = remote_id(str(url))
        return (rid, "remote", "http") if rid else (None, "local", None)
    cmd = cfg.get("command")
    if not isinstance(cmd, str) or not cmd.strip():
        return None, "other", None
    parts = cmd.split()
    args = parts[1:] + [a for a in (cfg.get("args") or []) if isinstance(a, str)]
    base = os.path.basename(parts[0]).lower().removesuffix(".cmd").removesuffix(".exe")
    if base == "cmd" and args and args[0].lower() == "/c" and len(args) > 1:
        base, args = os.path.basename(args[1]).lower().removesuffix(".cmd"), args[2:]
    if base in ("npx", "bunx", "pnpx") or (base in ("pnpm", "yarn", "bun", "npm") and args[:1] and args[0] in ("dlx", "x", "exec")):
        spec = first_positional(args)
        if not spec or spec.startswith((".", "/", "~")) or spec.endswith((".js", ".ts", ".mjs")):
            return None, "local", None
        sid, pin = npm_spec(spec)
        if sid.split(":", 1)[1] in RUNNERS:
            return None, "local", None
        if sid.split(":", 1)[1] in PROXIES:
            target = next((a for a in args if a.startswith("http")), None)
            rid = remote_id(target) if target else None
            return (rid, "remote", "proxy") if rid else (None, "local", None)
        return sid, pin, "stdio"
    if base in ("uvx", "pipx") or (base == "uv" and args[:2] == ["tool", "run"]):
        args = [a for k, a in enumerate(args) if a not in ("-p", "--python") and (k == 0 or args[k - 1] not in ("-p", "--python"))]
        spec = first_positional(args)
        if not spec or spec.startswith((".", "/", "~")):
            return None, "local", None
        sid, pin = py_spec(spec)
        if sid.split(":", 1)[1] in PY_PROXIES:
            target = next((a for a in args if a.startswith("http")), None)
            rid = remote_id(target) if target else None
            return (rid, "remote", "proxy") if rid else (None, "local", None)
        return sid, pin, "stdio"
    if base in ("docker", "podman") and "run" in args:
        k = args.index("run") + 1
        while k < len(args):
            a = args[k]
            if a in DOCKER_FLAGS_WITH_VALUE:
                k += 2
                continue
            if a.startswith("-"):
                k += 1
                continue
            img = a
            name = img.split("@")[0]
            last = name.rsplit("/", 1)[-1]
            tag = last.split(":", 1)[1] if ":" in last else None
            name = name if tag is None else name[: -(len(tag) + 1)]
            pin = "exact" if "@sha256:" in img or (tag and tag != "latest") else ("latest-tag" if tag else "no-version")
            return "docker:" + name.lower(), pin, "stdio"
        return None, "other", None
    return None, "local", None


def opencode_entry(cfg):
    """OpenCode keeps program and arguments in one command array, and marks remote servers by type."""
    if not isinstance(cfg, dict):
        return cfg
    if cfg.get("type") == "remote":
        return {"url": cfg.get("url")}
    cmd = cfg.get("command")
    if isinstance(cmd, list) and cmd and all(isinstance(a, str) for a in cmd):
        return {"command": cmd[0], "args": cmd[1:]}
    return {"command": cmd} if isinstance(cmd, str) else {}


def servers_of(doc, client):
    if not isinstance(doc, dict):
        return {}
    if client == "vscode":
        s = doc.get("servers") or (doc.get("mcp") or {}).get("servers")
    elif client == "codex":
        s = doc.get("mcp_servers")
    elif client == "opencode":
        s = doc.get("mcp")
        s = {k: opencode_entry(v) for k, v in s.items()} if isinstance(s, dict) else s
    else:
        s = doc.get("mcpServers")
    return s if isinstance(s, dict) else {}


def parse(text, client):
    text = text.lstrip("\ufeff")  # UTF-8 byte order mark
    if client == "codex":
        import tomllib  # Python 3.11+
        return tomllib.loads(text)
    try:
        return json.loads(text)
    except ValueError:
        return json.loads(strip_jsonc(text))


# OpenCode's user-level config (.config/opencode/opencode.json in the home folder) committed in a dotfiles
# repository is a personal setting, not a project config. Cursor and Codex use the same
# relative path for global and project configs, so they cannot be told apart this way.
GLOBAL_PATH = re.compile(r"(^|/)(\.|dot_)config/opencode/")  # dot_config: chezmoi's name for .config
# CLIs whose MCP subcommand only launches another package's latest release: count the
# reference under the package that provides the tools. `nx mcp` runs `npx -y nx-mcp@latest`
# (nx/src/command-line/mcp/mcp.js), so its pin is the nx-mcp pin: always latest.
# ruflo has no MCP code of its own: it depends only on @claude-flow/cli (an open range in early
# releases, the same version number later), and 117 of 141 shared version numbers list identical
# tools (the rest differ because the open range resolved to a newer @claude-flow/cli).
DELEGATES = {"npm:nx": "npm:nx-mcp", "npm:ruflo": "npm:@claude-flow/cli"}
# Code search matches file names loosely (.mcp.json.example, cursor.mcp.json, mcp.json.bak, ...);
# only the file each client actually loads counts as a config.
CONFIG_PATH = {"claude": r"(^|/)\.mcp\.json$", "cursor": r"(^|/)\.cursor/mcp\.json$",
               "vscode": r"(^|/)\.vscode/mcp\.json$", "codex": r"(^|/)\.codex/config\.toml$",
               "opencode": r"(^|/)opencode\.jsonc?$"}


rows, bad = [], collections.Counter()
for line in open(os.path.join(data, "repos.jsonl")):
    m = json.loads(line)
    if not m.get("found") or not m.get("oid"):
        bad["missing"] += 1
        continue
    if m.get("isFork") or m.get("isTemplate"):
        bad["fork/template"] += 1
        continue
    p = os.path.join(raw, m["oid"] + ".json")
    if not os.path.exists(p):
        bad["no text"] += 1
        continue
    if not re.search(CONFIG_PATH[m["client"]], m["path"]):
        bad["not a config file"] += 1
        continue
    if m["client"] == "opencode" and GLOBAL_PATH.search(m["path"]):
        bad["global config"] += 1
        continue
    text = open(p, encoding="utf-8", errors="replace").read()
    try:
        doc = parse(text, m["client"])
    except ValueError:  # json.JSONDecodeError and tomllib.TOMLDecodeError are both ValueErrors
        bad["unparseable"] += 1
        continue
    for alias, cfg in servers_of(doc, m["client"]).items():
        sid, pin, transport = identify(cfg)
        sid = DELEGATES.get(sid, sid)
        rows.append({"repo": m["repo"], "path": m["path"], "client": m["client"], "alias": alias,
                     "server": sid, "pin": pin, "transport": transport,
                     "stars": m.get("stargazerCount"), "pushedAt": m.get("pushedAt")})

with open(os.path.join(data, "entries.jsonl"), "w") as f:
    for r in rows:
        f.write(json.dumps(r) + "\n")

repos = collections.defaultdict(set)
owners = collections.defaultdict(set)
clients = collections.defaultdict(set)
pins = collections.defaultdict(collections.Counter)
for r in rows:
    if r["server"]:
        repos[r["server"]].add(r["repo"])
        owners[r["server"]].add(r["repo"].split("/")[0].lower())
        clients[r["server"]].add(r["client"])
        pins[r["server"]][r["pin"]] += 1
rank = sorted(repos, key=lambda s: (-len(owners[s]), -len(repos[s]), s))
with open(os.path.join(data, "server_rank.csv"), "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["rank", "server", "owners", "repos", "clients", "exact", "range", "latest-tag", "no-version", "remote"])
    for i, s in enumerate(rank, 1):
        c = pins[s]
        w.writerow([i, s, len(owners[s]), len(repos[s]), "+".join(sorted(clients[s])),
                    c["exact"], c["range"], c["latest-tag"], c["no-version"], c["remote"]])

total_repos = len({r["repo"] for r in rows})
print(f"skipped: {dict(bad)}")
print(f"{total_repos} repos, {len(rows)} entries, {len(rank)} distinct servers")
print("entries by kind:", dict(collections.Counter(r["pin"] for r in rows)))
for s in rank[:40]:
    print(f"{len(owners[s]):5d} {len(repos[s]):5d}  {s}")
