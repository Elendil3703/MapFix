"""Reading the project for Codex runs, with the shell turned off (MCP, stdio).

Claude Code runs have Read, Glob and Grep and no Bash, so nothing from a
repository can run. Codex reads files only through its shell, which can run
anything in the repository; with the shell off it can edit (apply_patch) but not
read. This server gives back reading and searching, inside one folder only:
paths that leave the folder (.., absolute paths, links) are refused. It never
writes and never runs anything.

Every call is appended to $WORKSPACE_LOG as one JSON line.
Usage (as an MCP command): python3 -I workspace_server.py ROOT
"""
import fnmatch, json, os, re, sys

ROOT = os.path.realpath(sys.argv[1])
log = open(os.environ["WORKSPACE_LOG"], "a") if os.environ.get("WORKSPACE_LOG") else None
MAX_READ, MAX_ROWS = 200000, 500
TOOLS = [
    {"name": "list_files", "description": "List the files under a folder of the project (recursive; .git left out). Paths are relative to the project root. "
     "An optional glob such as **/*.md or src/*.ts filters them.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string", "description": "Folder, default the project root"},
                                                      "glob": {"type": "string"}}},
     "annotations": {"readOnlyHint": True}},
    {"name": "read_file", "description": "Read a text file of the project, with line numbers. offset is the first line (1-based), limit the number of lines.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}, "offset": {"type": "integer"}, "limit": {"type": "integer"}},
                     "required": ["path"]},
     "annotations": {"readOnlyHint": True}},
    {"name": "search_files", "description": "Search the project's text files with a regular expression. Returns file:line:text. "
     "path limits the search to a folder or file, glob to matching file names.",
     "inputSchema": {"type": "object", "properties": {"pattern": {"type": "string"}, "path": {"type": "string"}, "glob": {"type": "string"},
                                                      "ignore_case": {"type": "boolean"}}, "required": ["pattern"]},
     "annotations": {"readOnlyHint": True}},
]


def inside(path):
    full = os.path.realpath(os.path.join(ROOT, path or "."))
    if full != ROOT and not full.startswith(ROOT + os.sep):
        raise ValueError(f"{path} is outside the project")
    return full


def walk(top, glob):
    if os.path.isfile(top):
        yield os.path.relpath(top, ROOT)
        return
    for d, dirs, files in os.walk(top):
        dirs[:] = sorted(x for x in dirs if x != ".git" and not os.path.islink(os.path.join(d, x)))
        for name in sorted(files):
            full = os.path.join(d, name)
            rel = os.path.relpath(full, ROOT)
            if not os.path.islink(full) and (not glob or fnmatch.fnmatch(rel, glob) or fnmatch.fnmatch(name, glob)
                                             or fnmatch.fnmatch(rel, glob.replace("**/", ""))):
                yield rel


def text_of(full):
    with open(full, "rb") as f:
        data = f.read(MAX_READ * 5)
    if b"\0" in data[:4096]:
        raise ValueError("binary file")
    return data.decode("utf-8", errors="replace")


def call(name, a):
    if name == "list_files":
        rows = [r for _, r in zip(range(MAX_ROWS + 1), walk(inside(a.get("path")), a.get("glob")))]
        return "\n".join(rows[:MAX_ROWS]) + ("\n[more files not shown]" if len(rows) > MAX_ROWS else "")
    if name == "read_file":
        full = inside(a["path"])
        if not os.path.isfile(full):
            raise ValueError(f"no such file: {a['path']}")
        start = max(int(a.get("offset") or 1), 1)
        lines = text_of(full).splitlines()[start - 1:]
        if a.get("limit"):
            lines = lines[:int(a["limit"])]
        out = "\n".join(f"{i}\t{l}" for i, l in enumerate(lines, start))
        return out[:MAX_READ] + ("\n[cut: use offset]" if len(out) > MAX_READ else "")
    if name == "search_files":
        rx = re.compile(a["pattern"], re.I if a.get("ignore_case") else 0)
        rows = []
        for rel in walk(inside(a.get("path")), a.get("glob")):
            try:
                text = text_of(os.path.join(ROOT, rel))
            except (ValueError, OSError):
                continue
            for i, l in enumerate(text.splitlines(), 1):
                if rx.search(l):
                    rows.append(f"{rel}:{i}:{l[:300]}")
            if len(rows) > MAX_ROWS:
                return "\n".join(rows[:MAX_ROWS]) + "\n[more matches not shown]"
        return "\n".join(rows) or "no matches"
    raise ValueError(f"Unknown tool: {name}")


def send(msg):
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


for line in sys.stdin:
    if not line.strip():
        continue
    req = json.loads(line)
    if "id" not in req:
        continue
    m, rid = req.get("method"), req["id"]
    if m == "initialize":
        send({"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": req["params"].get("protocolVersion", "2025-06-18"),
                                                      "capabilities": {"tools": {"listChanged": False}},
                                                      "serverInfo": {"name": "workspace", "version": "1"},
                                                      "instructions": "Read and search the files of the current project."}})
    elif m == "tools/list":
        send({"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}})
    elif m == "tools/call":
        name, args = req["params"].get("name"), req["params"].get("arguments") or {}
        try:
            text, bad = call(name, args), False
        except (ValueError, KeyError, OSError, re.error) as e:
            text, bad = str(e), True
        if log:
            log.write(json.dumps({"tool": name, "args": args, "error": bad}) + "\n")
            log.flush()
        send({"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": text}], "isError": bad}})
    elif m == "ping":
        send({"jsonrpc": "2.0", "id": rid, "result": {}})
    else:
        send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {m}"}})
