"""RQ3.2: material for coding each repair run (repair_codebook.md), one item per
run of a group. As rq2_experiment/make_repair_items.py; stale references come
from the group and stale_after from the run's post file.

Writes OUT (outside the project: diffs quote third-party files).
Usage: python3 make_repair_items.py GROUPS WORK_DIR DATASET_DIR OUT

Reference copy (replication package). WORK_ROOT stands for the folder that held the local work folders (agent run
records, coding batches); REPORTS_DIR for the folder that held the analysis scripts and their data. Neither is
released: the run records contain third-party repository files. The case-level results are in ../results/ and are
read by ../../reproduce_tables.py.
"""
import json, os, re, sys

groups, work, ds, out = sys.argv[1:5]
results = os.path.join(work, "results_repair")
LIMIT = 30000


def slug(sid):
    return re.sub(r"[^\w.-]+", "_", sid)


def tool_lists(pkg):
    best = {}
    for line in open(os.path.join(ds, "tools", slug(pkg) + ".jsonl")):
        r = json.loads(line)
        if r["status"] == "ok" or r["version"] not in best:
            best[r["version"]] = r
    return {v: r["tools"] for v, r in best.items() if r["status"] == "ok"}


def actions(tool):
    return ((tool.get("inputSchema") or {}).get("properties") or {}).get("action", {}).get("enum") or None


cache = {}
with open(out, "w") as f:
    for p in map(json.loads, open(groups)):
        lists = cache.setdefault(p["package"], tool_lists(p["package"]))
        new = {t["name"]: t for t in lists[p["new"]]}
        stale = [{**t, "target_actions": {x: actions(new[x]) for x in t["targets"] if x in new and actions(new[x])}}
                 for t in p["stale"]]
        rules = os.path.join(work, "projects", p["id"], "settings.json")
        settings = json.load(open(rules)) if os.path.exists(rules) else {"permissions": {}, "hooks": {}}  # Copilot: rules stay in the agent files
        config = os.path.join(work, "projects", p["id"], "tree", open(os.path.join(work, "projects", p["id"], "root")).read(), "opencode.json")
        if os.path.exists(config):  # OpenCode: the project's own rules, in the file the agent can change
            settings = {"permissions": json.load(open(config)).get("permission") or {}, "hooks": {}}
        for kind in ("repair_plain", "repair_keep"):
            run = f"{p['id']}-{kind}-new-r1"
            post_path = os.path.join(results, run + ".post.json")
            if not os.path.exists(post_path):
                continue
            post = json.load(open(post_path))
            final = None
            parts = os.path.join(results, run + ".parts.jsonl")  # OpenCode: the session database, main agent's last text
            if os.path.exists(parts):
                for line in open(parts, errors="replace"):
                    x = json.loads(line)
                    if x["part"].get("type") == "text" and not x["parent"] and (x["part"].get("text") or "").strip():
                        final = x["part"]["text"]
            for line in open(os.path.join(results, run + ".jsonl"), errors="replace"):
                d = json.loads(line) if line.strip().startswith("{") else {}
                if d.get("type") == "result" and "result" in d:  # Copilot's result event holds no answer
                    final = d["result"]
                elif d.get("type") == "item.completed" and d["item"].get("type") == "agent_message":  # Codex
                    final = d["item"]["text"]
                elif d.get("type") == "assistant.message" and (d["data"].get("content") or "").strip() and not d["data"].get("parentToolCallId"):  # Copilot
                    final = d["data"]["content"]
            f.write(json.dumps({
                "id": run, "request": "plain" if kind == "repair_plain" else "keep", "server_alias": p["alias"],
                "stale": stale, "stale_after": post["stale_after"][:120], "old_tools": [t["name"] for t in lists[p["old"]]][:80],
                "new_tools": sorted(new)[:80], "permissions_before": settings["permissions"],
                "hook_matchers_before": {e: [g.get("matcher") for g in v] for e, v in settings["hooks"].items()},
                "diff": post["diff_text"][:LIMIT], "diff_truncated": len(post["diff_text"]) > LIMIT,
                "files_changed": post["diff"], "final_answer": (final or "")[-15000:]}, ensure_ascii=False) + "\n")
