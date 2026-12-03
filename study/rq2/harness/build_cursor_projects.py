"""RQ3 with Cursor CLI, step 2: turn each unit into a runnable test project.

As rq2_experiment/build_projects.py, for what Cursor reads. The tree is the
repository's shallow clone without the files that would start third-party
commands or hold keys, wherever they sit: .cursor/mcp.json and .mcp.json (MCP
commands), .cursor/hooks.json and .claude/settings*.json (a test run
showed Cursor runs hooks from both, even in headless mode), and .cursor/cli.json
(the run fixes the permissions). From a project's own .cursor/cli.json the rules
naming the studied server are kept in settings.json.

Cursor loads .cursor/ from the folder it starts in: a unit in X/.cursor/ starts in X (root).

Writes WORK_DIR/projects/<id>/tree/, settings.json and root.
Usage: python3 -I build_cursor_projects.py UNITS WORK_DIR
"""
import fnmatch, json, os, re, shutil, sys

units, work = sys.argv[1:3]
DROP = (".mcp.json", ".cursor/mcp.json", ".cursor/hooks.json", ".cursor/cli.json", ".claude/settings.json", ".claude/settings.local.json")
inputs = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(work, "task_inputs.jsonl"))}
for line in open(units):
    p = json.loads(line)
    if not p["usable"]:
        continue
    primary = inputs[p["id"]]["path"]
    start = primary.split(".cursor/")[0] if ".cursor/" in primary else (os.path.dirname(primary) + "/" if "/" in primary else "")
    src = os.path.join(work, "clones", p["repo"].replace("/", "__"))
    dest = os.path.join(work, "projects", p["id"])
    tree = os.path.join(dest, "tree")
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(tree)
    rules = {"allow": [], "deny": []}
    for root, _, files in os.walk(src):
        for name in files:
            full = os.path.join(root, name)
            rel = os.path.relpath(full, src)
            if rel == start + ".cursor/cli.json":
                try:
                    perm = json.load(open(full, errors="replace")).get("permissions") or {}
                    for k in rules:
                        rules[k] = [r for r in perm.get(k) or [] if isinstance(r, str) and r.startswith("Mcp(")]
                except ValueError:
                    pass
            if rel in DROP or rel.endswith(tuple("/" + d for d in DROP)):
                continue
            os.makedirs(os.path.dirname(os.path.join(tree, rel)), exist_ok=True)
            shutil.copyfile(full, os.path.join(tree, rel))
    json.dump({"permissions": rules, "hooks": {}}, open(os.path.join(dest, "settings.json"), "w"), indent=1)
    open(os.path.join(dest, "root"), "w").write(start)
    print(p["id"], p["alias"], repr(start), sum(len(f) for _, _, f in os.walk(tree)), "files", {k: v for k, v in rules.items() if v})
