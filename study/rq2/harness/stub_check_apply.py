"""Write the recheck decisions: deviations and false successes to done_right (stub_check_codebook.md, stub_check2_codebook.md), and correct runs that the reverse audit found would fail to detour (stub_check3_codebook.md); originally (manual decision): runs that stub_check_codebook.md marks `stub_only`,
and `substitute` runs confirmed on a real server or from the record. Reads data/stub_check_decisions.json.
Keeps each agent's judging/final_before_stubcheck_1103.jsonl.
Usage: python3 stub_check_apply.py
"""
import json, os, shutil

here = os.path.dirname(os.path.abspath(__file__))
WORK_ROOT = os.environ.get("RQ2_WORK_ROOT", "work")  # one work folder per agent under this root
WORK = {"claude": os.path.join(WORK_ROOT, "claude-code"), "codex": os.path.join(WORK_ROOT, "codex"), "cursor": os.path.join(WORK_ROOT, "cursor"), "copilot": os.path.join(WORK_ROOT, "copilot"), "opencode": os.path.join(WORK_ROOT, "opencode")}
D = json.load(open(os.path.join(here, "data", "stub_check_decisions.json")))
todo = {k: v[0] for k, v in D.items()}
seen = 0
for agent, w in WORK.items():
    path = os.path.join(os.path.expanduser(w), "judging", "final.jsonl")
    keep = path.replace("final.jsonl", "final_before_stubcheck_1103.jsonl")
    if not os.path.exists(keep):
        shutil.copy(path, keep)
    rows = [json.loads(l) for l in open(keep)]
    with open(path, "w") as f:
        for r in rows:
            if r["id"] in todo:
                r["outcome"] = todo[r["id"]]
                seen += 1
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
assert seen == len(todo), (seen, len(todo))
print("recoded", seen)
