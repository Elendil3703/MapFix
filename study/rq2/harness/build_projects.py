"""RQ2 experiment, step 3: turn each project into a runnable test project.

The test project is the repository's shallow clone (clone_repos.py), or, if
the clone failed, the files Claude Code reads (fetch_files.py). Three things
are replaced, the same way in the old and new runs:
  - .claude/settings.json and settings.local.json leave the folder; their
    permissions (allow, ask, deny) and hooks are merged into one settings file
    passed with --settings, because Claude Code ignores project settings in a
    folder the user has not trusted. Other keys (defaultMode, env, apiKeyHelper,
    statusLine, plugins ...) are dropped: they could run commands or change the
    permission mode, which the experiment fixes.
  - every hook command becomes hook_log.py, which records that the hook fired
    and allows the call, so no third-party script runs;
  - .mcp.json leaves the folder; run_one.py connects the studied server alone.

Claude Code loads .claude/ only from the folder it starts in. When the
project's primary stale reference (task_inputs.jsonl) sits in a nested
X/.claude/, X is where its users start Claude Code: the settings are taken
from X/.claude/ and run_batch.py starts there (WORK_DIR/projects/<id>/root).

Writes WORK_DIR/projects/<id>/tree/, settings.json and root.
Usage: python3 build_projects.py PROJECTS WORK_DIR HOOK_LOG_SCRIPT
"""
import json, os, re, shlex, shutil, sys

projects, work, hook_script = sys.argv[1:4]


def jsonc(text):
    text = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', lambda m: m.group(1) or "", text, flags=re.S)
    return json.loads(re.sub(r",(\s*[}\]])", r"\1", text))


inputs = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(work, "task_inputs.jsonl"))}
for line in open(projects):
    p = json.loads(line)
    primary = inputs.get(p["id"], {}).get("path") or ""
    start = primary.split(".claude/")[0] if ".claude/" in primary else ""
    src = os.path.join(work, "clones", p["repo"].replace("/", "__"))
    if not os.path.isdir(src) or not os.listdir(src):  # clone failed: the agent files alone
        src = os.path.join(work, "files", p["repo"].replace("/", "__"))
    dest = os.path.join(work, "projects", p["id"])
    tree = os.path.join(dest, "tree")
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(tree)
    merged = {"permissions": {"allow": [], "ask": [], "deny": []}, "hooks": {}}
    for root, _, files in os.walk(src):
        for name in files:
            full = os.path.join(root, name)
            rel = os.path.relpath(full, src)
            if rel in (start + ".claude/settings.json", start + ".claude/settings.local.json"):
                try:
                    s = jsonc(open(full, encoding="utf-8", errors="replace").read())
                except ValueError:
                    continue
                for k in ("allow", "ask", "deny"):
                    merged["permissions"][k] += [r for r in (s.get("permissions") or {}).get(k) or [] if isinstance(r, str)]
                for event, groups in (s.get("hooks") or {}).items():
                    for g in groups if isinstance(groups, list) else []:
                        hooks = [{"type": "command", "command": f"python3 -I {shlex.quote(hook_script)} {event}"} for h in g.get("hooks", [])]
                        if hooks:
                            merged["hooks"].setdefault(event, []).append({**({"matcher": g["matcher"]} if "matcher" in g else {}), "hooks": hooks})
                continue
            if rel == ".mcp.json":
                continue
            os.makedirs(os.path.dirname(os.path.join(tree, rel)), exist_ok=True)
            shutil.copyfile(full, os.path.join(tree, rel))
    for k in ("allow", "ask", "deny"):
        merged["permissions"][k] = list(dict.fromkeys(merged["permissions"][k]))
    json.dump(merged, open(os.path.join(dest, "settings.json"), "w"), indent=1)
    open(os.path.join(dest, "root"), "w").write(start)
    print(p["id"], sum(len(f) for _, _, f in os.walk(tree)), "files,",
          {k: len(v) for k, v in merged["permissions"].items()}, "hook events", list(merged["hooks"]))
