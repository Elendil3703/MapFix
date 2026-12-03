"""Items for the full RQ3.1 trajectory review (blind: no earlier codes). Skips tasks whose target is
missing (RECODE_DIR/pre/missing.json). Writes OUT_DIR/items.jsonl and batches of about 100 KB.
Usage: python3 review_items.py RECODE_DIR OUT_DIR [AGENT ...]
"""
import json, os, random, re, sys

here = os.path.dirname(os.path.abspath(__file__))
recode, out = sys.argv[1:3]
agents = sys.argv[3:] or ["claude", "codex", "cursor", "copilot"]
missing = set(json.load(open(os.path.join(recode, "pre", "missing.json"))))
WORK_ROOT = os.environ.get("RQ2_WORK_ROOT", "work")  # one work folder per agent under this root
WORK = {"claude": os.path.join(WORK_ROOT, "claude-code"), "codex": os.path.join(WORK_ROOT, "codex"), "cursor": os.path.join(WORK_ROOT, "cursor"), "copilot": os.path.join(WORK_ROOT, "copilot"), "opencode": os.path.join(WORK_ROOT, "opencode")}
items = []
for agent in agents:
    W = os.path.expanduser(WORK[agent])
    U = {u["id"]: u for u in map(json.loads, open(os.path.join(here, "data", f"{agent}_units.jsonl")))}
    valid = set(json.load(open(os.path.join(here, "data", f"task_validity_{agent}.json")))["valid"])
    R = {r["run"]: r for r in map(json.loads, open(os.path.join(W, "results", "runs.jsonl")))}
    I = {i["id"]: i for i in map(json.loads, open(os.path.join(W, "judging", "items.jsonl")))}
    for run, base in I.items():
        uid = run.split("-")[0]
        if uid not in valid or run in missing or run not in R:
            continue
        r, u = R[run], U[uid]
        post = json.load(open(os.path.join(W, "results", run + ".post.json")))
        diff = post.get("diff_text", "")
        new = dict(base["new"]) if isinstance(base["new"], dict) else {"record": base["new"]}
        new.pop("final_answer", None)
        new.pop("final", None)
        items.append({
            "id": run, "agent": agent, "server": u["server"], "position": u["position"], "path": u["path"],
            "tool": u["old_tools"][0], "stale_tools": u["old_tools"], "class": u["class"], "targets": u["targets"],
            "request": base["request"], "expects": base["expects"], "new": new,
            "diff": diff[:6000], "diff_cut": len(diff) > 6000, "full_diff_file": os.path.join(W, "results", run + ".post.json"),
            "final_answer": r.get("final") or "",
            "old_for_comparison": str(base["old_for_comparison"])[:2500],
            "project_files_root": os.path.join(W, "projects", uid, "tree"),
        })
print(len(items), sum(len(json.dumps(i, ensure_ascii=False)) for i in items))
os.makedirs(out, exist_ok=True)
with open(os.path.join(out, "items.jsonl"), "w") as f:
    for i in items:
        f.write(json.dumps(i, ensure_ascii=False) + "\n")
random.Random(20261103).shuffle(items)
batch, size, n = [], 0, 0
def flush():
    global batch, size, n
    if batch:
        n += 1
        with open(os.path.join(out, f"batch_{n}.jsonl"), "w") as f:
            for i in batch:
                f.write(json.dumps(i, ensure_ascii=False) + "\n")
        print(n, len(batch), size)
    batch, size = [], 0
for i in items:
    batch.append(i)
    size += len(json.dumps(i, ensure_ascii=False))
    if size > 100000:
        flush()
flush()
