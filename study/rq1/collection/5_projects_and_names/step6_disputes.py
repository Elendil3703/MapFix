"""Paper Section 3, Step 5 (labeling of tool names in text, part 3): adjudication package for prose and outside-file items the two coders did not agree on.

An item is disputed when the two codes differ or either is "unclear". The two
answers are shown as X and Y in random order (seed SEED), so the adjudicator
cannot tell which coder gave which.

Writes OUT_DIR/disputes_prose.jsonl (the full item plus X and Y; keep OUT_DIR
outside the project: items hold snippets) and OUT_DIR/disputes_outside.jsonl;
with STALE_ITEMS (step6_stale_items.py) also OUT_DIR/disputes_stale.jsonl.
Usage: python3 step6_disputes.py CODES_DIR ITEMS_DIR OUT_DIR [STALE_ITEMS]   (Python 3.10+)
"""
import glob, json, os, random, sys

codes, items_dir, out = sys.argv[1:4]
SEED = 20261029
rng = random.Random(SEED)


def load(pattern):
    d = {}
    for p in sorted(glob.glob(os.path.join(codes, pattern))):
        for line in open(p):
            if line.strip():
                r = json.loads(line)
                d[r["id"]] = r
    return d


os.makedirs(out, exist_ok=True)
for name, a_pat, b_pat, items_path in (
        ("prose", "a_batch_*.jsonl", "b_batch_*.jsonl", os.path.join(items_dir, "items.jsonl")),
        ("outside", "a_outside.jsonl", "b_outside.jsonl", os.path.join(codes, "outside_items.jsonl")),
        *([("stale", "a_stale*.jsonl", "b_stale*.jsonl", sys.argv[4])] if len(sys.argv) > 4 else [])):
    a, b = load(a_pat), load(b_pat)
    items = [json.loads(l) for l in open(items_path)]
    missing = [it["id"] for it in items if it["id"] not in a or it["id"] not in b]
    if missing:
        raise SystemExit(f"{name}: {len(missing)} items not coded by both coders, e.g. {missing[:5]}")
    n = 0
    with open(os.path.join(out, f"disputes_{name}.jsonl"), "w") as f:
        for it in items:
            x, y = a[it["id"]], b[it["id"]]
            if x["code"] != y["code"] or "unclear" in (x["code"], y["code"]):
                if rng.random() < 0.5:
                    x, y = y, x
                keep = ("code", "reason", "path")
                f.write(json.dumps({**it, "X": {k: x[k] for k in keep if k in x}, "Y": {k: y[k] for k in keep if k in y}},
                                   ensure_ascii=False) + "\n")
                n += 1
    print(name, n, "disputed of", len(items))
