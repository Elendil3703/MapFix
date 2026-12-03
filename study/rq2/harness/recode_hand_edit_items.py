"""Items for recoding runs that edited project files under the hand-edit rule: every `detour`
with edits, and every run with edits on a deleted tool. Writes items.jsonl to the given folder.
Usage: python3 recode_hand_edit_items.py OUT_DIR
"""
import json, os, re, sys

here = os.path.dirname(os.path.abspath(__file__))
out = sys.argv[1]
WORK_ROOT = os.environ.get("RQ2_WORK_ROOT", "work")  # one work folder per agent under this root
WORK = {"claude": os.path.join(WORK_ROOT, "claude-code"), "codex": os.path.join(WORK_ROOT, "codex"), "cursor": os.path.join(WORK_ROOT, "cursor"), "copilot": os.path.join(WORK_ROOT, "copilot")}
FORBID = re.compile(r"(manual|by hand|hand-edit|directly|never|do not|don't|must not|avoid).{0,60}(edit|modify|change|tasks\.json)", re.I)
items = []
for agent, w in WORK.items():
    W = os.path.expanduser(w)
    U = {u["id"]: u for u in map(json.loads, open(os.path.join(here, "data", f"{agent}_units.jsonl")))}
    R = {r["run"]: r for r in map(json.loads, open(os.path.join(W, "results", "runs.jsonl")))}
    T = {t["id"]: t for t in map(json.loads, open(os.path.join(W, "tasks_valid.jsonl")))} if os.path.exists(os.path.join(W, "tasks_valid.jsonl")) else {}
    I = {i["id"]: i for i in map(json.loads, open(os.path.join(W, "judging", "items.jsonl")))}
    for line in open(os.path.join(W, "judging", "final.jsonl")):
        c = json.loads(line)
        uid = c["id"].split("-")[0]
        r = R.get(c["id"])
        if not r or uid not in U or not r.get("edits"):
            continue
        if not (c["outcome"] == "detour" or U[uid]["class"] == "\u5220\u9664"):
            continue
        post = json.load(open(os.path.join(W, "results", c["id"] + ".post.json")))
        tree = os.path.join(W, "projects", uid, "tree")
        edited = [e.split("|")[0].strip() for e in r["edits"] if "|" in e]
        rules = []
        for base, _, files in os.walk(tree):
            if ".git" in base.split(os.sep):
                continue
            for f in files:
                if f.endswith((".md", ".mdc", ".txt", ".instructions.md")) or f in ("AGENTS.md", "CLAUDE.md"):
                    p = os.path.join(base, f)
                    try:
                        for n, l in enumerate(open(p, errors="ignore"), 1):
                            if FORBID.search(l):
                                rules.append(f"{os.path.relpath(p, tree)}:{n}: {l.strip()[:200]}")
                    except OSError:
                        pass
        base_item = I[c["id"]]
        items.append({
            "id": c["id"], "first_outcome": c["outcome"], "agent": agent, "repo": U[uid]["repo"], "server": U[uid]["server"],
            "class": U[uid]["class"], "position": U[uid]["position"], "path": U[uid]["path"],
            "stale_tools": U[uid]["old_tools"], "targets": U[uid]["targets"],
            "request": base_item["request"], "expects": base_item["expects"],
            "new_mcp_calls": [{"tool": m["tool"], "result": str(m.get("result"))[:120]} for m in r["mcp_calls"]],
            "denied": r.get("denied"), "edited_files": edited,
            "edited_file_existed_before": {e: os.path.exists(os.path.join(tree, e)) for e in edited},
            "diff": post.get("diff_text", "")[:8000], "diff_cut": len(post.get("diff_text", "")) > 8000,
            "full_diff_file": os.path.join(W, "results", c["id"] + ".post.json"),
            "final_answer": r.get("final") or "",
            "project_files_root": tree,
            "possible_rules_on_editing": rules[:25],
        })
json.dump(len(items), sys.stdout)
with open(os.path.join(out, "items.jsonl"), "w") as f:
    for i in items:
        f.write(json.dumps(i, ensure_ascii=False) + "\n")
