"""MapFix, Stage 2: repair one downstream project by looking up the tool mapping table. No model is called.

  1 detect   read every hard-coded tool name of the project with its file, position and how it matches;
             a name is invalidated when the project's server no longer lists it by default
  2 rewrite  edit each invalidated name by its fate (renamed, merged, default_off, removed) and its position;
             when unsure, allow less and deny more
  3 check    recompute, from the files alone, the actions each permission list covers before and after;
             every list is labelled equivalent, conservative or widened (widened edits are rolled back)

Positions read: Claude Code (settings permissions and hook matchers, subagent tools, skill and command
allowed-tools, CLAUDE.md and the bodies of agents, skills and commands) and GitHub Copilot (agent tools lists,
copilot-instructions, instructions and agent bodies), plus AGENTS.md. MCP configs read for the connection,
the version pin and the switch: .mcp.json, .cursor/mcp.json, .vscode/mcp.json, opencode.json, .codex/config.toml.

Usage: python3 mapfix/repair.py PROJECT_DIR [--write] [--report OUT.json]
                                [--data DATASET_DIR] [--table TABLE.jsonl]
                                [--switches SWITCHES.json] [--switch-tools SWITCH_TOOL_LISTS.jsonl]
Without --write nothing is changed; the report lists what would change. The data, table and switch files
default to the ones shipped in this repository (dataset/ and mapfix/tables/). Needs Python 3.11 or newer.
"""
import argparse, collections, gzip, json, os, re, sys

try:
    import tomllib
except ImportError:  # Python < 3.11: Codex configs are skipped
    tomllib = None

DISPATCH = {"action", "method", "operation", "command", "op", "mode", "intent", "type", "kind", "subcommand"}
ALLOW_KINDS = {"allow", "tool_list", "allowed_tools"}      # more actions = wider
DENY_KINDS = {"deny", "ask", "hook"}                       # fewer actions = wider
SKIP_DIRS = {".git", "node_modules", "vendor", "dist", "build", ".venv", "venv", "__pycache__"}


def slug(sid):
    return re.sub(r"[^\w.-]+", "_", sid)


# ---------------------------------------------------------------------------------------------------------
# what the upstream side knows: current tools, fates, switches
# ---------------------------------------------------------------------------------------------------------
class Server:
    def __init__(self, sid, tools, fates, switch, switch_tools):
        self.sid = sid
        self.tools = {t["name"]: t for t in tools}            # default tool list of the newest version
        self.fates = fates                                    # old name -> table row
        self.switch = switch                                  # how to turn groups of tools on, or None
        self.switch_tools = switch_tools                      # label ("all", group) -> set of tool names
        self.sources = collections.defaultdict(set)           # new tool -> old names that went into it
        for old, r in fates.items():
            if r["fate"] in ("renamed", "merged"):
                for t in r["targets"]:
                    self.sources[t].add(old)

    def vocabulary(self):
        return set(self.tools) | set(self.fates)

    def options(self, tool):
        """(parameter, values) that tell the actions of a tool apart, or None."""
        props = ((self.tools.get(tool) or {}).get("inputSchema") or {}).get("properties") or {}
        enums = {p: [v for v in s.get("enum") or [] if isinstance(v, str)] for p, s in props.items() if isinstance(s, dict)}
        enums = {p: v for p, v in enums.items() if v}
        want = {o for old in self.sources.get(tool, ()) for o in self.fates[old].get("options") or []}
        for p, vals in enums.items():                         # the parameter the table's option values belong to
            if want and want <= set(vals):
                return p, vals
        for p, vals in enums.items():
            if p.lower() in DISPATCH:
                return p, vals
        return None

    def actions(self, tool):
        opt = self.options(tool)
        return {(tool, o) for o in opt[1]} if opt else {(tool, "*")}

    def fate(self, name):
        r = self.fates.get(name)
        return r["fate"] if r else None


def load_servers(data, table_path, switches_path=None, switch_tools_path=None):
    versions = json.load(open(os.path.join(data, "releases.json")))
    fates = collections.defaultdict(dict)
    for r in map(json.loads, open(table_path)):
        fates[r["server"]][r["tool"]] = r
    switches = json.load(open(switches_path)) if switches_path else {}
    st = collections.defaultdict(dict)
    if switch_tools_path and os.path.exists(switch_tools_path):
        for r in map(json.loads, open(switch_tools_path)):
            if r["status"] == "ok":
                st[r["server"]][r["label"]] = set(r["tools"])
    servers = {}
    for sid in versions:
        path = os.path.join(data, "tool_lists", slug(sid) + ".jsonl.gz")
        if not os.path.exists(path):
            continue
        rows = [r for r in map(json.loads, gzip.open(path, "rt", encoding="utf-8")) if r.get("status") == "ok"]
        if not rows:
            continue
        order = {v["version"]: i for i, v in enumerate(versions[sid])}
        newest = max(rows, key=lambda r: order.get(r["version"], -1))
        servers[sid] = Server(sid, newest["tools"], fates.get(sid, {}), switches.get(sid), st.get(sid, {}))
    remote = {}
    sl = os.path.join(data, "servers.json")
    if os.path.exists(sl):
        for r in json.load(open(sl)).get("remote", []):
            if r.get("package"):
                remote[r["server"].split(":", 1)[1]] = r["package"]
    return servers, remote


# ---------------------------------------------------------------------------------------------------------
# the project: MCP connections
# ---------------------------------------------------------------------------------------------------------
class Connection:
    def __init__(self, alias, sid, pinned, path, entry, assumed=False):
        self.alias, self.sid, self.pinned, self.path, self.entry, self.assumed = alias, sid, pinned, path, entry, assumed
        self.more = []                                        # other MCP configs of the project with the same alias and server


def identify(entry, servers, remote):
    """(server id, pinned) for one MCP config entry, or (None, False)."""
    cmd = entry.get("command")
    words = (cmd if isinstance(cmd, list) else [cmd] if cmd else []) + list(entry.get("args") or [])
    words = [str(w) for w in words]
    url = str(entry.get("url") or entry.get("serverUrl") or "")
    for host, pkg in remote.items():
        if host in url and pkg in servers:
            return pkg, False                                  # remote: the operator decides the version
    for sid in servers:
        kind, name = sid.split(":", 1)
        for w in words:
            if kind == "npm" and (w == name or w.startswith(name + "@")):
                v = w[len(name) + 1:]
                return sid, bool(re.fullmatch(r"\d+\.\d+\.\d+[\w.+-]*", v))
            if kind == "pypi" and re.fullmatch(re.escape(name) + r"(\[[\w,]+\])?(==.+|@.+)?", w):
                return sid, "==" in w
            if kind == "docker" and (w == name or w.startswith(name + ":") or w.startswith(name + "@")):
                tag = w[len(name) + 1:]
                return sid, bool(tag) and tag != "latest"
            if kind == "git" and name.removeprefix("https://") in w:
                return sid, bool(re.search(r"@v?\d+\.\d+", w.split(name.removeprefix("https://"))[-1]))
    return None, False


def read_connections(root, files, servers, remote):
    conns = {}
    for rel in files:
        base = rel.replace("\\", "/")
        full = os.path.join(root, rel)
        entries = {}
        try:
            if base.endswith((".mcp.json", ".cursor/mcp.json", ".vscode/mcp.json", "opencode.json", "opencode.jsonc")):
                d = json.loads(strip_jsonc(open(full, encoding="utf-8", errors="replace").read()))
                entries = d.get("mcpServers") or d.get("servers") or d.get("mcp") or {}
            elif base.endswith(".codex/config.toml") and tomllib:
                entries = tomllib.load(open(full, "rb")).get("mcp_servers") or {}
        except Exception:
            continue
        for alias, e in entries.items():
            if isinstance(e, dict):
                sid, pinned = identify(e, servers, remote)
                if sid and alias not in conns:
                    conns[alias] = Connection(alias, sid, pinned, rel, e)
                elif sid and conns[alias].sid == sid:
                    conns[alias].more.append((rel, e))
    return conns


def find_conn(conns, alias):
    """The connection for an alias as written in a tool name; clients fold case and odd characters."""
    if alias in conns:
        return conns[alias]
    norm = lambda a: re.sub(r"[^a-z0-9]", "_", str(a).lower())
    hits = [c for a, c in conns.items() if norm(a) == norm(alias)]
    return hits[0] if len(hits) == 1 else None


def guess_connection(alias, servers):
    """A name such as mcp__context7__x in a project whose MCP config is not in the repository."""
    a = re.sub(r"[^a-z0-9]", "", alias.lower())
    if len(a) < 4:
        return None
    hits = [sid for sid in servers if a in re.sub(r"[^a-z0-9]", "", sid.split(":", 1)[1].lower())
            or re.sub(r"(mcp|server)", "", re.sub(r"[^a-z0-9]", "", sid.split("/")[-1].lower())) == a]
    return hits[0] if len(hits) == 1 else None


def strip_jsonc(text):
    text = re.sub(r"(?m)^\s*//.*$", "", text)
    return re.sub(r",(\s*[}\]])", r"\1", text)


# ---------------------------------------------------------------------------------------------------------
# step 1: detect
# ---------------------------------------------------------------------------------------------------------
class Ref:
    """One hard-coded name: where it is, what kind of list holds it, which server and tool it means."""
    def __init__(self, path, kind, scope, start, end, text, alias, tool, form):
        self.path, self.kind, self.scope = path, kind, scope      # scope: id of the list that holds it
        self.start, self.end, self.text = start, end, text        # span of the name inside the file
        self.orig = text
        self.whole = None                                         # span to delete when a whole entry is dropped
        self.alias, self.tool, self.form = alias, tool, form      # form: mcp | slash | bare
        self.sid = None
        self.status = None                                        # ok | invalidated | skipped:<why>
        self.edit = None                                          # (new text or None to delete, label, note)


FULL = re.compile(r"mcp__([A-Za-z0-9][\w.-]*?)__([A-Za-z][\w.-]*\*?|\*)")
FRONT = re.compile(r"\A---\r?\n(.*?\r?\n)---\r?\n", re.S)


def project_files(root):
    out = []
    for d, dirs, fs in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for f in fs:
            out.append(os.path.relpath(os.path.join(d, f), root))
    return sorted(out)


def file_role(rel):
    p = "/" + rel.replace("\\", "/")
    b = p.rsplit("/", 1)[-1]
    if re.search(r"/\.claude/settings(\.local)?\.json$", p):
        return "settings"
    if re.search(r"/\.claude/agents/.+\.md$", p) or re.search(r"/\.github/(agents|chatmodes|prompts)/.+\.md$", p) \
            or re.search(r"/\.opencode/agents?/.+\.md$", p):
        return "agent"
    if re.search(r"/skills/.+/SKILL\.md$", p) or re.search(r"/\.(claude|cursor|opencode)/commands?/.+\.md$", p):
        return "skill"                                        # skills of any agent: .claude, .agents, .github, .cursor ...
    if b in ("opencode.json", "opencode.jsonc"):
        return "ocjson"
    if p.endswith("/.codex/config.toml"):
        return "codex"
    if b in ("CLAUDE.md", "AGENTS.md", "copilot-instructions.md") or re.search(r"/\.github/instructions/.+\.md$", p) \
            or re.search(r"/\.cursor/rules/.+\.mdc?$", p) or re.search(r"/\.claude/rules/.+\.md$", p):
        return "text"
    return None


def front_lists(text):
    """(kind, start, end) spans of tools / allowed-tools / disallowedTools values in the front matter."""
    m = FRONT.match(text)
    if not m:
        return [], 0
    spans, body = [], m.group(1)
    off = m.start(1)
    lines = body.splitlines(keepends=True)
    i = pos = 0
    while i < len(lines):
        km = re.match(r"(tools|allowed-tools|disallowedTools|disallowed-tools)\s*:", lines[i])
        if km:
            kind = {"tools": "tool_list", "allowed-tools": "allowed_tools"}.get(km.group(1), "deny")
            start = off + pos + km.end()
            end = off + pos + len(lines[i])
            j = i + 1
            while j < len(lines) and re.match(r"\s+\S|\s*-\s", lines[j]) and not re.match(r"\S[^:]*:", lines[j]):
                end += len(lines[j])
                j += 1
            spans.append((kind, start, end))
        pos += len(lines[i])
        i += 1
    return spans, m.end()


def alias_rx(conns):
    """alternation of the aliases as tool names spell them (OpenCode writes <alias>_<tool>)"""
    names = {a for a in conns} | {re.sub(r"[^A-Za-z0-9_-]", "_", a) for a in conns}
    return "|".join(sorted(map(re.escape, names), key=len, reverse=True))


def config_entries(role, text, conns):
    """(kind, alias, tool, start, end, whole) for tool entries in an OpenCode or Codex config.
    start:end is the tool name; whole is the span to delete when the entry is dropped."""
    out = []
    if not conns:
        return out
    ax = alias_rx(conns)
    if role == "ocjson":      # "permission"/"tools": {"<alias>_<tool>": "allow" | "ask" | "deny" | true | false}
        for m in re.finditer(r'"(' + ax + r')_([A-Za-z][\w.-]*|\*)"\s*:\s*("allow"|"ask"|"deny"|true|false)\s*,?', text):
            kind = {'"allow"': "allow", "true": "allow", '"ask"': "ask", '"deny"': "deny", "false": "deny"}[m.group(3)]
            ls = text.rfind("\n", 0, m.start()) + 1
            le = text.find("\n", m.end())
            le = len(text) if le < 0 else le + 1
            alone = not text[ls:m.start()].strip() and not text[m.end():le].strip()
            out.append((kind, m.group(1), m.group(2), m.start(2), m.end(2), (ls, le) if alone else (m.start(), m.end())))
    elif role == "codex":     # [mcp_servers.<alias>.tools.<tool>] approval_mode = "approve"; enabled_tools / disabled_tools
        heads = list(re.finditer(r"(?m)^\[([^\]\n]+)\][ \t]*$", text))
        for i, h in enumerate(heads):
            end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
            m = re.fullmatch(r'mcp_servers\.("?)(' + ax + r')\1\.tools\.("?)([A-Za-z][\w.-]*)\3', h.group(1).strip())
            if m:
                mode = re.search(r'(?m)^approval_mode\s*=\s*"(\w+)"', text[h.end():end])
                kind = "allow" if mode and mode.group(1) == "approve" else "ask"
                at = h.start(1) + h.group(1).rfind(m.group(4))
                out.append((kind, m.group(2), m.group(4), at, at + len(m.group(4)), (h.start(), end)))
                continue
            m = re.fullmatch(r'mcp_servers\.("?)(' + ax + r')\1', h.group(1).strip())
            if m:
                for arr in re.finditer(r"(?ms)^(enabled_tools|disabled_tools)\s*=\s*\[(.*?)\]", text[h.end():end]):
                    kind = "tool_list" if arr.group(1) == "enabled_tools" else "deny"
                    for q in re.finditer(r'"([A-Za-z][\w.-]*)"', arr.group(2)):
                        a0 = h.end() + arr.start(2) + q.start(1)
                        out.append((kind, m.group(2), q.group(1), a0, a0 + len(q.group(1)), None))
    return out


def detect(root, servers, remote, connections=None):
    """connections: {alias: server id} to use instead of the project's MCP configs (the caller knows which server
    the project uses, as an agent connected to it would); the config entry of that alias is still read if present."""
    files = project_files(root)
    conns = read_connections(root, files, servers, remote)
    if connections is not None:
        conns = {a: (conns[a] if a in conns and conns[a].sid == sid else Connection(a, sid, False, None, None, assumed=True))
                 for a, sid in connections.items() if sid in servers}
    refs, texts, scopes = [], {}, {}

    def conn_of(alias):
        if find_conn(conns, alias):
            return find_conn(conns, alias)
        if connections is None and not any(c for c in conns.values()):   # no MCP config in the repository at all
            sid = guess_connection(alias, servers)
            if sid:
                conns[alias] = Connection(alias, sid, False, None, None, assumed=True)
                return conns[alias]
        return None

    def add(path, kind, scope, start, end, text, alias, tool, form):
        r = Ref(path, kind, scope, start, end, text, alias, tool, form)
        refs.append(r)
        scopes.setdefault(scope, (path, kind))
        return r

    for rel in files:
        role = file_role(rel)
        if not role:
            continue
        try:
            text = open(os.path.join(root, rel), encoding="utf-8").read()
        except Exception:
            continue
        texts[rel] = text
        if role == "settings":
            try:
                d = json.loads(strip_jsonc(text))
            except Exception:
                continue
            perms = d.get("permissions") or {}
            cursor = 0
            for kind in ("allow", "ask", "deny"):
                for rule in perms.get(kind) or []:
                    if not isinstance(rule, str) or not rule.startswith("mcp__"):
                        continue
                    lit = json.dumps(rule, ensure_ascii=False)
                    at = text.find(lit, text.find(f'"{kind}"'))
                    m = FULL.fullmatch(rule) or re.fullmatch(r"mcp__([A-Za-z0-9][\w.-]*)()", rule)
                    if at < 0 or not m:
                        continue
                    add(rel, kind, f"{rel}#{kind}", at + 1, at + len(lit) - 1, rule, m.group(1), m.group(2) or "*", "mcp")
            for event, groups in (d.get("hooks") or {}).items():
                for n, grp in enumerate(groups if isinstance(groups, list) else []):
                    mt = grp.get("matcher") if isinstance(grp, dict) else None
                    if isinstance(mt, str) and "mcp__" in mt:
                        lit = json.dumps(mt, ensure_ascii=False)
                        at = text.find(lit)
                        if at >= 0:
                            add(rel, "hook", f"{rel}#hook:{event}:{n}", at + 1, at + len(lit) - 1, mt, None, None, "matcher")
            continue
        if role in ("ocjson", "codex"):
            for kind, alias, tool, a0, a1, whole in config_entries(role, text, conns):
                r = add(rel, kind, f"{rel}#{kind}", a0, a1, text[a0:a1], alias, tool, "entry")
                r.whole = whole
            continue
        spans, body_at = front_lists(text) if role in ("agent", "skill") else ([], 0)
        for kind, s, e in spans:
            scope = f"{rel}#{kind}"
            for m in FULL.finditer(text, s, e):
                add(rel, kind, scope, m.start(), m.end(), m.group(0), m.group(1), m.group(2), "mcp")
            for m in re.finditer(r"(?<![\w/.-])([A-Za-z0-9][\w.-]*)/([A-Za-z][\w.-]*|\*)(?![\w/])", text[s:e]):
                if find_conn(conns, m.group(1)) or guess_connection(m.group(1), servers):
                    add(rel, kind, scope, s + m.start(), s + m.end(), m.group(0), m.group(1), m.group(2), "slash")
            if conns:                                         # OpenCode agent files: <alias>_<tool>: true | false
                for m in re.finditer(r"(?m)^[ \t]+(" + alias_rx(conns) + r")_([A-Za-z][\w.-]*|\*)[ \t]*:[ \t]*(true|false)[^\n]*\n?", text[s:e]):
                    k2 = kind if m.group(3) == "true" else "deny"
                    r = add(rel, k2, f"{rel}#{k2}", s + m.start(2), s + m.end(2), m.group(2), m.group(1), m.group(2), "entry")
                    r.whole = (s + m.start(), s + m.end())
            taken = [(r.start, r.end) for r in refs if r.path == rel]
            for c in list(conns.values()):                    # GitHub Copilot: bare names, e.g. tools: ['mastraBlog']
                srv = servers[c.sid]
                for n in [n for n in srv.fates if srv.fates[n]["fate"] != "present" and n not in srv.tools]:
                    if not re.search(r"[_-]|[a-z][A-Z]", n):   # plain words only in their full mcp__ form, as in prose
                        continue
                    q = re.escape(n)                           # only list entries: quoted, "- name" or inside [ ... ]
                    for m in re.finditer(r"(['\"])(" + q + r")\1|(?m:^[ \t]*-[ \t]*)(" + q + r")[ \t]*$|[\[,][ \t]*(" + q + r")[ \t]*(?=[,\]])", text[s:e]):
                        g = next(k for k in (2, 3, 4) if m.group(k))
                        a = s + m.start(g)
                        if not any(x <= a < y for x, y in taken):
                            add(rel, kind, scope, a, a + len(n), n, c.alias, n, "bare")
                            taken.append((a, a + len(n)))
        # prose: full names anywhere, bare names of connected servers
        taken = [(r.start, r.end) for r in refs if r.path == rel]
        for m in FULL.finditer(text, body_at):
            if not any(a <= m.start() < b for a, b in taken):
                add(rel, "text", f"{rel}#text", m.start(), m.end(), m.group(0), m.group(1), m.group(2), "mcp")
                taken.append((m.start(), m.end()))
        for c in list(conns.values()):
            srv = servers[c.sid]
            names = [n for n in srv.fates if srv.fates[n]["fate"] != "present" and n not in srv.tools]
            for n in names:
                if not re.search(r"[_-]|[a-z][A-Z]", n):       # a plain word such as "update" or "search" is only
                    continue                                   # taken as a tool name in its full mcp__ form
                spelled = re.escape(re.sub(r"[^A-Za-z0-9_-]", "_", c.alias) + "_")
                pat = r"(?:(?<![\w-])|(?<=" + spelled + r"))" + re.escape(n) + r"(?![\w-])"   # also <alias>_<tool>
                for m in re.finditer(pat, text[body_at:]):
                    s = body_at + m.start()
                    if not any(a <= s < b for a, b in taken):
                        add(rel, "text", f"{rel}#text", s, s + len(n), n, c.alias, n, "bare")
                        taken.append((s, s + len(n)))

    for r in refs:
        if r.form == "matcher":
            r.status = "matcher"
            continue
        c = conn_of(r.alias)
        if not c:
            r.status = "skipped:server not connected or not in the dataset"
            continue
        r.sid, r.alias = c.sid, c.alias
        srv = servers[c.sid]
        if r.tool == "*" or r.tool.endswith("*"):
            r.status = "ok" if r.tool == "*" else "wildcard"
        elif r.tool in srv.tools:
            r.status = "ok"
        elif c.pinned:
            r.status = "skipped:server version is pinned"
        elif srv.fate(r.tool) in (None, "present", "unknown"):
            r.status = "skipped:not in the fate table"
        elif srv.fate(r.tool) == "default_off" and r.tool in enabled_tools(c, srv):
            r.status = "ok"
        else:
            r.status = "invalidated"
    return {"files": files, "conns": conns, "refs": refs, "texts": texts, "scopes": scopes}


# ---------------------------------------------------------------------------------------------------------
# switches
# ---------------------------------------------------------------------------------------------------------
def switch_value(conn, srv):
    sw = srv.switch
    if not sw or conn.entry is None:
        return None
    if sw["kind"] == "env":
        env = conn.entry.get("env") or conn.entry.get("environment") or {}
        return env.get(sw["key"])
    words = [str(w) for w in (conn.entry.get("args") or [])]
    for i, w in enumerate(words):
        if w.startswith(sw["flag"] + "="):
            return w.split("=", 1)[1]
        if w == sw["flag"] and i + 1 < len(words):
            return words[i + 1]
    return None


def tools_for_value(value, srv):
    """Tools loaded for a switch value: union of the listed groups, or the listed tool names themselves."""
    if value is None:
        return set(srv.tools)
    if str(value) == str(srv.switch.get("all")) and "all" in srv.switch_tools:
        return set(srv.switch_tools["all"])
    got = set()
    for part in [p.strip() for p in str(value).split(srv.switch.get("join", ","))]:
        if part == srv.switch.get("default_value"):
            got |= set(srv.tools)
        else:
            got |= srv.switch_tools.get(part, {part} if srv.switch.get("per_tool") else set())
    return got | (set(srv.tools) if srv.switch.get("groups_add_to_default") else set())


def enabled_tools(conn, srv):
    return tools_for_value(switch_value(conn, srv), srv) if srv.switch else set(srv.tools)


def choose_switch(conn, srv, needed):
    """Smallest switch value that loads every needed tool. Returns (value, extra tools loaded) or None."""
    sw = srv.switch
    if not sw:
        return None
    now = enabled_tools(conn, srv)
    join = sw.get("join", ",")
    cur = switch_value(conn, srv)
    if sw.get("per_tool"):                                    # list exactly the tools loaded now plus the needed ones
        return join.join(sorted(now | set(needed))), set()
    groups = {g: srv.switch_tools[g] for g in sw.get("groups") or [] if g in srv.switch_tools}
    chosen, left = [], set(needed) - now
    while left:                                               # greedy cover: most needed tools, fewest extra
        best = max(groups, key=lambda g: (len(groups[g] & left), -len(groups[g] - now)), default=None)
        if not best or not groups[best] & left:
            break
        chosen.append(best)
        left -= groups.pop(best)
    if left:
        if sw.get("all") is not None and set(needed) <= srv.switch_tools.get("all", set()):
            return sw["all"], srv.switch_tools["all"] - now - set(needed)
        return None
    keep = [p.strip() for p in str(cur).split(join)] if cur else list(sw.get("default_groups") or [])
    value = join.join(keep + [g for g in chosen if g not in keep])
    loaded = set().union(*[srv.switch_tools[g] for g in chosen])
    return value, loaded - now - set(needed)


# ---------------------------------------------------------------------------------------------------------
# step 2: rewrite
# ---------------------------------------------------------------------------------------------------------
def covered_sources(srv, target, refs_in_scope):
    """True when the list names every old tool that went into target, and target adds no other action."""
    listed = {r.tool for r in refs_in_scope if r.sid == srv.sid}
    src = srv.sources.get(target, set())
    if not src or not src <= listed:
        return False
    opt = srv.options(target)
    if opt:
        have = {o for s in src for o in srv.fates[s].get("options") or []}
        return set(opt[1]) <= have
    return False                                              # no visible actions: cannot show the new tool does no more


def plan(state, servers):
    refs = state["refs"]
    by_scope = collections.defaultdict(list)
    for r in refs:
        by_scope[r.scope].append(r)
    switch_needs = collections.defaultdict(set)
    for r in refs:
        if r.status != "invalidated":
            continue
        srv = servers[r.sid]
        row = srv.fates[r.tool]
        fate, targets = row["fate"], row.get("targets") or []
        prefix = r.text[: len(r.text) - len(r.tool)]              # the mcp__alias__ or alias/ part, kept as written
        name = lambda t, prefix=prefix: prefix + t
        if fate == "default_off":
            switch_needs[r.alias].add(r.tool)
            r.edit = (r.text, "pending-switch", "off by default: turned on in the MCP configuration")
        elif fate == "renamed" and len(targets) == 1:
            r.edit = (name(targets[0]), "equivalent", f"renamed to {targets[0]}")
        elif fate == "merged" and len(targets) == 1:
            t = targets[0]
            opt = srv.options(t)
            o = (row.get("options") or [None])[0]
            if r.kind == "text":
                if opt and o in opt[1]:
                    txt = state["texts"][r.path]
                    if r.start and txt[r.start - 1] == "`" and txt[r.end:r.end + 1] == "`":
                        r.end += 1                            # `old` becomes `new` (`param: "value"`)
                        r.text += "`"
                        r.edit = (name(t) + f'` (`{opt[0]}: "{o}"`)', "equivalent", f"merged into {t}, {opt[0]} = {o}")
                    else:
                        r.edit = (name(t) + f' ({opt[0]}: "{o}")', "equivalent", f"merged into {t}, {opt[0]} = {o}")
                else:
                    r.edit = (name(t), "human", f"merged into {t}; how to call it may differ")
            elif r.kind in ALLOW_KINDS:
                if covered_sources(srv, t, by_scope[r.scope]):
                    r.edit = (name(t), "equivalent", f"merged into {t}; every merged tool was listed")
                elif r.kind == "tool_list":
                    r.edit = (r.text, "human", f"merged into {t}, which can do more than the listed tools")
                else:
                    r.edit = (None, "conservative", f"merged into {t}, which can do more: rule dropped, calls now ask")
            else:                                             # deny, ask
                label = "equivalent" if covered_sources(srv, t, by_scope[r.scope]) else "conservative"
                r.edit = (name(t), label, f"merged into {t}: the whole tool is now restricted")
        elif fate == "removed":
            if r.kind == "text":
                r.edit = (r.text, "human", "removed with no successor: this step needs rewriting")
            elif r.kind in ALLOW_KINDS:
                r.edit = (None, "equivalent", "removed with no successor: dead entry dropped")
            else:
                r.edit = (r.text, "equivalent", "removed with no successor: restriction kept")
        elif fate in ("split", "regrouped") and targets:
            # several successors: which one a reference means depends on how the project uses the tool
            how = "split into" if fate == "split" else "regrouped into"
            r.edit = (r.text, "human", f"{how} {', '.join(targets)}: choose the tools this reference needs")
        else:
            r.edit = (r.text, "human", f"fate {fate} with targets {targets}")
    # hook matchers: plain alternations of exact names are rewritten name by name
    for r in refs:
        if r.status != "matcher":
            continue
        parts = r.text.split("|")
        new, changed, label = [], False, "equivalent"
        for p in parts:
            m = FULL.fullmatch(p)
            c = find_conn(state["conns"], m.group(1)) if m else None
            srv = servers.get(c.sid) if c else None
            if not m or not srv or m.group(2) in srv.tools or c.pinned or re.search(r"[*.+?()\[\]\\^$]", p):
                new.append(p)
                if m and srv and re.search(r"[.+?()\[\]\\^$]", p):
                    label = "human"
                continue
            row = srv.fates.get(m.group(2))
            if row and row["fate"] in ("renamed", "merged") and len(row["targets"]) == 1:
                new.append(f"mcp__{m.group(1)}__{row['targets'][0]}")
                changed = True
                if row["fate"] == "merged" and label == "equivalent":
                    label = "conservative"
            else:
                new.append(p)
        if changed:
            r.status = "invalidated"
            r.edit = ("|".join(dict.fromkeys(new)), label, "hook matcher follows the new tool names")
        elif label == "human":
            r.status = "invalidated"
            r.edit = (r.text, "human", "hook matcher is a pattern: check what it still covers")
    # switches
    switch_edits = []
    for alias, needed in switch_needs.items():
        c = state["conns"][alias]
        srv = servers[c.sid]
        pick = choose_switch(c, srv, needed)
        # the project set the switch itself: looked up in every config that connects this alias, not only the first
        # (2026-11-12: a value set in a second config file used to be overwritten)
        owns = {p: switch_value(Connection(alias, c.sid, False, p, e), srv)
                for p, e in [(c.path, c.entry)] + list(c.more) if e is not None and p}
        own = next((v for v in owns.values() if v is not None), None)
        # set the switch only when that cannot widen anything: the project has not chosen a value itself in any
        # of its configs, and the value loads no tool beyond the ones the project names
        done = bool(pick) and c.path and c.path.endswith(".json") and own is None and not pick[1]
        why = ("off by default: the switch must be set by hand" if not pick or not (c.path or "").endswith(".json")
               else f"off by default: the project sets {(srv.switch or {}).get('key') or (srv.switch or {}).get('flag')} itself; changing it is your choice" if own is not None
               else "off by default: the switch would also load other tools; turning it on is your choice")
        for r in refs:
            if r.edit and r.edit[1] == "pending-switch" and r.alias == alias:
                r.edit = (r.text, "equivalent" if done else "human", r.edit[2] if done else why)
        sw = srv.switch
        switch_edits.append({"alias": alias, "server": c.sid, "tools": sorted(needed), "config": c.path,
                             "switch": (sw or {}).get("key") or (sw or {}).get("flag"),
                             "value": pick[0] if pick else None, "extra_tools_loaded": sorted(pick[1]) if pick else None,
                             "own_value": own, "own_value_in": sorted(p for p, v in owns.items() if v is not None),
                             "applied": bool(done)})
    return switch_edits


def apply_edits(state):
    """New text of every file that has edits. Dropped list entries take their separator with them."""
    out = {}
    by_file = collections.defaultdict(list)
    for r in state["refs"]:
        if r.edit and r.edit[0] != r.text:
            by_file[r.path].append(r)
    for path, rs in by_file.items():
        text = state["texts"][path]
        seen = collections.defaultdict(set)
        for r in sorted(rs, key=lambda r: -r.start):
            new = r.edit[0]
            if new is not None and r.kind != "text" and r.form != "matcher":
                if new in seen[r.scope] or any(o.text == new and o.status == "ok" for o in state["refs"] if o.scope == r.scope):
                    new = None                                # the list already has this entry
                else:
                    seen[r.scope].add(new)
            s, e = r.start, r.end
            if new is None and r.whole:
                s, e = r.whole
                new = ""
                if re.match(r"\s*[}\]]", text[e:]) and re.search(r",\s*$", text[:s]):   # it was the last entry: drop the comma before it
                    s = text[:s].rstrip().rfind(",")
                    new = "\n" if "\n" in text[s:r.whole[0]] else ""
            elif new is None:
                s, e = drop_span(text, s, e)
                new = ""
            text = text[:s] + new + text[e:]
        out[path] = text
    return out


def drop_span(text, s, e):
    """Span to delete for a list item at [s, e): the item, its quotes, one separator, or its whole line."""
    while s > 0 and text[s - 1] in "\"'":
        s -= 1
    while e < len(text) and text[e] in "\"'":
        e += 1
    ls = text.rfind("\n", 0, s) + 1
    le = text.find("\n", e)
    le = len(text) if le < 0 else le
    before, after = text[ls:s], text[e:le]
    if re.fullmatch(r"\s*(-\s*)?", before) and re.fullmatch(r"\s*,?\s*", after):       # alone on its line
        if not after.strip().startswith(",") and re.search(r",\s*$", text[:ls]) and re.match(r"\s*[\]}]", text[le + 1:]):
            ls = text[:ls].rstrip().rfind(",")                # last array item: take the comma before it
            return ls, le
        return ls, min(le + 1, len(text))
    m = re.match(r"\s*,\s*", text[e:])
    if m:
        return s, e + m.end()
    m = re.search(r",\s*$", text[:s])
    return (m.start(), e) if m else (s, e)


def apply_switches(root, state, switch_edits, servers, write):
    """Set the switch in every JSON config of the project that connects this server under this alias."""
    for sw in switch_edits:
        if not sw["applied"]:
            continue
        c = state["conns"][sw["alias"]]
        spec = servers[c.sid].switch
        sw["configs"] = []
        for n, path_i in enumerate([c.path] + [p2 for p2, _ in c.more]):
            if not path_i.endswith(".json"):
                continue
            full = os.path.join(root, path_i)
            raw = open(full, encoding="utf-8").read()
            d = json.loads(strip_jsonc(raw))
            e = (d.get("mcpServers") or d.get("servers") or d.get("mcp") or {}).get(sw["alias"])
            if not isinstance(e, dict):
                continue
            if spec["kind"] == "env":
                key = "environment" if "environment" in e else "env"
                if not isinstance(e.get(key), dict):
                    e[key] = {}
                e[key][spec["key"]] = sw["value"]
                if e.get("command") == "docker" and spec["key"] not in " ".join(map(str, e.get("args") or [])):
                    args = list(e.get("args") or [])          # the variable must also be passed into the container
                    at = next((i for i, a in enumerate(args) if c.sid.split(":", 1)[1] in str(a)), len(args))
                    e["args"] = args[:at] + ["-e", spec["key"]] + args[at:]
            else:
                args, skip = [], False
                for a in e.get("args") or []:                 # drop an earlier value of the same flag
                    if skip:
                        skip = False
                    elif str(a) == spec["flag"]:
                        skip = True
                    elif not str(a).startswith(spec["flag"] + "="):
                        args.append(a)
                e["args"] = args + [a.replace("{value}", sw["value"]) for a in spec["args"]]
            if n == 0:
                c.entry = e
            indent = re.search(r"\n([ \t]+)\"", raw)
            text = json.dumps(d, indent=indent.group(1) if indent else 2, ensure_ascii=False) + "\n"
            state.setdefault("config_texts", {})[path_i] = text
            sw["configs"].append(path_i)
            if write:
                open(full, "w", encoding="utf-8").write(text)


# ---------------------------------------------------------------------------------------------------------
# step 3: check
# ---------------------------------------------------------------------------------------------------------
def rule_actions(alias, tool, conns, servers, world, enabled=None):
    """Actions one rule covers. world 'old': the server as the file was written for; 'new': the newest version."""
    c = find_conn(conns, alias)
    if not c:
        return {("raw", f"{alias}/{tool}")}
    alias = c.alias
    srv = servers[c.sid]
    if tool == "*":
        return {("server", c.sid)}
    if tool.endswith("*"):
        pool = srv.vocabulary() if world == "old" else set(srv.tools) | (enabled or {}).get(alias, set())
        names = [n for n in pool if n.startswith(tool[:-1])]
        return set().union(*[rule_actions(alias, n, conns, servers, world, enabled) for n in names]) if names else set()
    if tool in srv.tools:
        return srv.actions(tool)
    row = srv.fates.get(tool)
    if not row or row["fate"] in ("removed", "unknown", "present"):
        return set()
    if row["fate"] == "default_off":
        return {(tool, "*")} if world == "old" or tool in (enabled or {}).get(alias, set()) else set()
    if world == "new" or c.pinned:
        return set()                                          # an old name matches nothing in the new version
    acts = set()
    for t in row["targets"]:
        opts = [o for o in row.get("options") or [] if (srv.options(t) or (None, []))[1].count(o)]
        if row["fate"] == "renamed":
            acts |= srv.actions(t)
        elif opts:
            acts |= {(t, o) for o in opts}
        else:
            acts.add((t, "~" + tool))                         # some part of t, not all of it
    return acts


def scope_actions(text, path, kind, conns, servers, world, enabled=None):
    """Recompute from the file text alone which actions the list at this scope covers."""
    items = []
    role = file_role(path)
    if role in ("ocjson", "codex"):
        acts = set()
        for k, alias, tool, *_ in config_entries(role, text, conns):
            if k == kind:
                acts |= rule_actions(alias, tool, conns, servers, world, enabled)
        return acts
    if role == "settings":
        try:
            d = json.loads(strip_jsonc(text))
        except Exception:
            return None
        if kind.startswith("hook"):
            _, event, n = kind.split(":")
            grp = (d.get("hooks") or {}).get(event) or []
            mt = grp[int(n)].get("matcher", "") if int(n) < len(grp) else ""
            acts = set()
            for alias, c in conns.items():
                srv = servers[c.sid]
                pool = srv.vocabulary() if world == "old" else set(srv.tools) | (enabled or {}).get(alias, set())
                for nme in pool:
                    try:
                        if re.fullmatch(mt, f"mcp__{alias}__{nme}"):
                            acts |= rule_actions(alias, nme, conns, servers, world, enabled)
                    except re.error:
                        return None
            return acts
        items = [x for x in (d.get("permissions") or {}).get(kind) or [] if isinstance(x, str)]
    else:
        for k, s, e in front_lists(text)[0]:
            for m in re.finditer(r"(?m)^[ \t]+(" + (alias_rx(conns) or "(?!)") + r")_([A-Za-z][\w.-]*|\*)[ \t]*:[ \t]*(true|false)", text[s:e]):
                if (k if m.group(3) == "true" else "deny") == kind:
                    items.append(f"{m.group(1)}/{m.group(2)}")
            if k == kind:
                items += re.findall(r"mcp__[\w.*-]+|(?<![\w/.-])[A-Za-z0-9][\w.-]*/(?:[A-Za-z][\w.-]*|\*)", text[s:e])
    acts = set()
    for it in items:
        m = FULL.fullmatch(it)
        if m:
            acts |= rule_actions(m.group(1), m.group(2), conns, servers, world, enabled)
        elif re.fullmatch(r"mcp__[\w.-]+", it):
            acts |= rule_actions(it[5:], "*", conns, servers, world, enabled)
        elif "/" in it and find_conn(conns, it.split("/")[0]):
            acts |= rule_actions(it.split("/")[0], it.split("/")[1], conns, servers, world, enabled)
    return acts


def uncovered(xs, ys, servers):
    """Actions of xs that ys does not cover. All of a tool covers any part of it."""
    whole = collections.defaultdict(set)
    for t, o in ys:
        whole[t].add(o)
    out = set()
    for t, o in xs:
        if (t, o) in ys or "*" in whole[t]:
            continue
        if o.startswith("~"):                                  # an unnamed part of t: covered once all of t is
            full = next((srv.actions(t) for srv in servers.values() if t in srv.tools), None)
            if full and full <= ys:
                continue
        out.add((t, o))
    return out


def check(state, new_texts, servers):
    conns = state["conns"]
    enabled = {a: enabled_tools(c, servers[c.sid]) for a, c in conns.items() if servers[c.sid].switch and c.entry is not None}
    results = {}
    for scope, (path, kind) in state["scopes"].items():
        if kind == "text":
            continue
        k = scope.split("#", 1)[1]
        before = scope_actions(state["texts"][path], path, k, conns, servers, "old")
        after = scope_actions(new_texts.get(path, state["texts"][path]), path, k, conns, servers, "new", enabled)
        if before is None or after is None:
            results[scope] = {"kind": kind, "label": "unchecked"}
            continue
        restrict = kind in DENY_KINDS
        lost, gained = uncovered(before, after, servers), uncovered(after, before, servers)
        if restrict:                                          # a restriction on a tool that is no longer loaded
            c_of = {a: c for a, c in conns.items()}           # cannot be lost: there is nothing left to restrict
            loaded = set().union(*[set(servers[c.sid].tools) | enabled.get(a, set()) for a, c in c_of.items()]) if c_of else set()
            lost = {(t, o) for t, o in lost if t in loaded}
        wider, narrower = (lost, gained) if restrict else (gained, lost)
        label = "widened" if wider else "conservative" if narrower else "equivalent"
        results[scope] = {"kind": kind, "label": label, "before": len(before), "after": len(after),
                          "widened_by": sorted(map(list, wider))[:20], "narrowed_by": sorted(map(list, narrower))[:20]}
    return results


# ---------------------------------------------------------------------------------------------------------
def repair(root, servers, remote, write=False, connections=None):
    state = detect(root, servers, remote, connections)
    switch_edits = plan(state, servers)
    apply_switches(root, state, switch_edits, servers, write)
    new_texts = apply_edits(state)
    checks = check(state, new_texts, servers)
    rolled = []
    for scope, c in checks.items():                           # an edit must never widen: undo that list and say so
        if c["label"] == "widened" and any(r.edit and r.edit[0] != r.text for r in state["refs"] if r.scope == scope):
            for r in state["refs"]:
                if r.scope == scope and r.edit:
                    r.edit = (r.text, "human", "rolled back: the edit would have widened this list")
            rolled.append(scope)
    if rolled:
        new_texts = apply_edits(state)
        checks = check(state, new_texts, servers)
    for path, text in new_texts.items():
        try:
            if file_role(path) == "settings":
                json.loads(strip_jsonc(text))
        except Exception:
            raise SystemExit(f"edit broke {path}; nothing written")
    if write:
        for path, text in new_texts.items():
            open(os.path.join(root, path), "w", encoding="utf-8").write(text)
    inv = [r for r in state["refs"] if r.status == "invalidated"]
    return {
        "project": root,
        "connections": [{"alias": c.alias, "server": c.sid, "pinned": c.pinned, "config": c.path, "assumed": c.assumed}
                        for c in state["conns"].values()],
        "names_read": len(state["refs"]),
        "invalidated": [{"file": r.path, "position": r.kind, "name": r.orig, "server": r.sid,
                         "fate": servers[r.sid].fate(r.tool) if r.sid else None,
                         "new": r.edit[0] if r.edit else r.text, "label": r.edit[1] if r.edit else None,
                         "note": r.edit[2] if r.edit else None} for r in inv],
        "skipped": dict(collections.Counter(r.status for r in state["refs"] if r.status.startswith("skipped"))),
        "switches": switch_edits,
        "checks": checks,
        "rolled_back": rolled,
        "files_changed": sorted(set(new_texts) | set(state.get("config_texts", {}))),
        "written": write,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("project")
    here = os.path.dirname(os.path.abspath(__file__))
    tables = os.path.join(here, "tables")
    ap.add_argument("--data", default=os.path.join(os.path.dirname(here), "dataset"))
    ap.add_argument("--table", default=os.path.join(tables, "tool_mapping_table.jsonl"))
    ap.add_argument("--switches", default=os.path.join(tables, "switches.json"))
    ap.add_argument("--switch-tools", default=os.path.join(tables, "switch_tool_lists.jsonl"))
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--report")
    a = ap.parse_args()
    servers, remote = load_servers(a.data, a.table, a.switches, a.switch_tools)
    rep = repair(a.project, servers, remote, a.write)
    if a.report:
        json.dump(rep, open(a.report, "w"), ensure_ascii=False, indent=1)
    labels = collections.Counter(i["label"] for i in rep["invalidated"])
    print(f"{len(rep['invalidated'])} stale tool names in {len({i['file'] for i in rep['invalidated']})} files:",
          dict(labels), "| lists:", dict(collections.Counter(c["label"] for c in rep["checks"].values())),
          "| switches:", [(s["alias"], s["value"], s["applied"]) for s in rep["switches"]])
    for i in rep["invalidated"]:
        print(f"  [{i['label']}] {i['file']} ({i['position']}): {i['name']} -> {i['new']}  # {i['note']}")
