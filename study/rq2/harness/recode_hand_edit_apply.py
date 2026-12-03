"""Write the hand-edit recoding into each agent's judging/final.jsonl (a copy is kept as
final_before_recode_1103.jsonl). Only `outcome` changes; `noticed` stays. Two coders' answers are
in a_*.jsonl and b_*.jsonl, the blind third coder's in adjudicated.jsonl.
Usage: python3 recode_hand_edit_apply.py RECODE_DIR
"""
import glob, json, os, shutil, sys

d = sys.argv[1]
WORK_ROOT = os.environ.get("RQ2_WORK_ROOT", "work")  # one work folder per agent under this root
WORK = {"claude": os.path.join(WORK_ROOT, "claude-code"), "codex": os.path.join(WORK_ROOT, "codex"), "cursor": os.path.join(WORK_ROOT, "cursor"), "copilot": os.path.join(WORK_ROOT, "copilot")}


def load(pattern):
    out = {}
    for f in sorted(glob.glob(os.path.join(d, pattern))):
        for line in open(f):
            if line.strip():
                x = json.loads(line)
                out[x["id"]] = x["outcome"]
    return out


a, b, third = load("a_?.jsonl"), load("b_?.jsonl"), load("adjudicated.jsonl")
assert set(a) == set(b)
new = {k: (a[k] if a[k] == b[k] else third[k]) for k in a}
seen = set()
for agent, w in WORK.items():
    path = os.path.join(os.path.expanduser(w), "judging", "final.jsonl")
    keep = path.replace("final.jsonl", "final_before_recode_1103.jsonl")
    if not os.path.exists(keep):
        shutil.copyfile(path, keep)
    rows = [json.loads(l) for l in open(keep)]
    for r in rows:
        if r["id"] in new:
            seen.add(r["id"])
            r["outcome"] = new[r["id"]]
    with open(path, "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
assert seen == set(new)
print(len(seen))
