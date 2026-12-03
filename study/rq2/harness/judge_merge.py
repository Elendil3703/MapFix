"""Two-coder annotation: disputes for the blind adjudicator, then final codes and agreement.

  disputes  items where coders A and B differ on any field go to OUT, with the two
            answers shown as X and Y in a random order (seed SEED), so the adjudicator
            cannot tell who gave which.
  final     final code per item and field = the coders' common answer, else the
            adjudicator's; writes OUT (one line per item) and prints agreement and
            Cohen's kappa per field.
Usage: python3 judge_merge.py disputes ITEMS_GLOB A_GLOB B_GLOB FIELDS OUT
       python3 judge_merge.py final    ITEMS_GLOB A_GLOB B_GLOB FIELDS ADJUDICATED OUT
  FIELDS: comma-separated, e.g. outcome,noticed
"""
import collections, glob, json, random, sys

SEED = 20261029
mode, items_glob, a_glob, b_glob, fields = sys.argv[1:6]
fields = fields.split(",")


def load(pattern):
    d = {}
    for p in sorted(glob.glob(pattern)):
        for line in open(p):
            if line.strip():
                r = json.loads(line)
                d[r["id"]] = r
    return d


def kappa(x, y):
    n = len(x)
    po = sum(i == j for i, j in zip(x, y)) / n
    cx, cy = collections.Counter(x), collections.Counter(y)
    pe = sum(cx[k] * cy[k] for k in set(cx) | set(cy)) / n / n
    return round(po, 3), (round((po - pe) / (1 - pe), 3) if pe < 1 else None)


items, a, b = load(items_glob), load(a_glob), load(b_glob)
ids = sorted(items)
assert set(a) == set(items) == set(b), "coders must cover every item"
if mode == "disputes":
    rng = random.Random(SEED)
    with open(sys.argv[6], "w") as f:
        for i in ids:
            diff = [k for k in fields if a[i][k] != b[i][k]]
            if diff:
                x, y = (a[i], b[i]) if rng.random() < .5 else (b[i], a[i])
                f.write(json.dumps({**items[i], "disputed_fields": diff,
                                    "answer_X": {k: x[k] for k in fields + ["reason"]},
                                    "answer_Y": {k: y[k] for k in fields + ["reason"]}}, ensure_ascii=False) + "\n")
    print(sum(any(a[i][k] != b[i][k] for k in fields) for i in ids), "disputed items of", len(ids))
else:
    adj = load(sys.argv[6])
    with open(sys.argv[7], "w") as f:
        for i in ids:
            f.write(json.dumps({"id": i, **{k: a[i][k] if a[i][k] == b[i][k] else adj[i][k] for k in fields}}) + "\n")
    for k in fields:
        po, kp = kappa([a[i][k] for i in ids], [b[i][k] for i in ids])
        print(f"{k}: agreement {po}, kappa {kp}, disputed {sum(a[i][k] != b[i][k] for i in ids)}")
