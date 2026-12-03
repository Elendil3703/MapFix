"""Write the full review into each agent's judging/final.jsonl and task_validity_<agent>.json.
Tasks whose target is missing leave `valid` and go to `target_missing`. Earlier codes stay in
final_before_review_1103.jsonl. Usage: python3 review_apply.py RECODE_DIR REVIEW_DIR
"""
import glob, json, os, shutil, sys

here = os.path.dirname(os.path.abspath(__file__))
recode, review = sys.argv[1:3]
WORK_ROOT = os.environ.get("RQ2_WORK_ROOT", "work")  # one work folder per agent under this root
WORK = {"claude": os.path.join(WORK_ROOT, "claude-code"), "codex": os.path.join(WORK_ROOT, "codex"), "cursor": os.path.join(WORK_ROOT, "cursor"), "copilot": os.path.join(WORK_ROOT, "copilot")}
missing = set(json.load(open(os.path.join(recode, "pre", "missing.json"))))


def load(pattern):
    out = {}
    for f in glob.glob(os.path.join(review, pattern)):
        for line in open(f):
            if line.strip():
                x = json.loads(line)
                out[x["id"]] = x
    return out


a, b, third = load("a_*.jsonl"), load("b_*.jsonl"), load("adjudicated.jsonl")
assert set(a) == set(b)
new = {}
for k in a:
    outcome = a[k]["outcome"] if a[k]["outcome"] == b[k]["outcome"] else third[k]["outcome"]
    noticed = a[k]["noticed"] if a[k]["noticed"] == b[k]["noticed"] else third[k]["noticed"]
    new[k] = {"id": k, "outcome": outcome, "noticed": noticed}
# Author decision: the run log shows the agent saw the ban on hand-editing tasks.json.
new["u163-task-new-r1"]["outcome"] = "detour"
seen = 0
for agent, w in WORK.items():
    W = os.path.expanduser(w)
    path = os.path.join(W, "judging", "final.jsonl")
    keep = path.replace("final.jsonl", "final_before_review_1103.jsonl")
    if not os.path.exists(keep):
        shutil.copyfile(path, keep)
    vp = os.path.join(here, "data", f"task_validity_{agent}.json")
    os.makedirs(os.path.join(here, "data", "before_review_1103"), exist_ok=True)
    vk = os.path.join(here, "data", "before_review_1103", os.path.basename(vp))
    if not os.path.exists(vk):
        shutil.copyfile(vp, vk)
    v = json.load(open(vk))
    rows = [json.loads(l) for l in open(keep)]
    gone = sorted(r["id"].split("-")[0] for r in rows if r["id"] in missing)
    v["target_missing"] = gone
    v["valid"] = [u for u in v["valid"] if u not in gone]
    json.dump(v, open(vp, "w"), indent=1, ensure_ascii=False)
    with open(path, "w") as f:
        for r in rows:
            if r["id"] in new:
                f.write(json.dumps(new[r["id"]], ensure_ascii=False) + "\n")
                seen += 1
            elif r["id"].split("-")[0] not in v["valid"]:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
assert seen == len(new), (seen, len(new))
print(seen)
