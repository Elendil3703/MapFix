"""Paper Section 4.1.2 (drift categories): classify every removed tool by the correspondence between
old and new tools. Output published as dataset/removed_tools.jsonl; labels staged in
study/rq1/data/labels/removed_tools/ (CODES_DIR).

What the coders decided (rq1_codes/, codebook_removed.md) is, for each tool
that disappeared from the list, which tools of the new version now provide
its function (its targets), or that none does (deleted), or that the sheet
cannot tell (unclear). The class is then computed from these
correspondences, not taken from the coder's label, so the classes are
mutually exclusive and cover every case:

  In one update, join each removed tool to its targets; a target whose name
  already existed in the old version also counts as an old tool (its old
  self maps to its new self). In each connected group, with a old tools and
  b new tools:
    1→1   a = 1, b = 1   rename (params_changed: names or required set differ)
    n→1   a ≥ 2, b = 1   merge (into_existing: the new tool kept an old name)
    1→n   a = 1, b ≥ 2   split
    n→m   a ≥ 2, b ≥ 2   regrouping
    1→0   no target      deleted
  Each connected group is one change (group: <update>/<n>); a merge of three
  tools into one is one change, not three.
  dispatch: the target has a parameter (DISPATCH) that the removed tool did
  not have, i.e. the old tool became one operation of a router.

Two LLM labelers (Claude Opus 5.5) coded every removed tool independently
(codes_*.jsonl and second*.jsonl). Agreement is computed on the derived
class and on the target sets: logs/rq1_agreement.txt. Where they disagree,
or either marked a tool unclear, a third LLM labeler decided from sheets with
full descriptions, seeing both answers in random order without knowing who
gave which (rq1_disputes.py; adjudicated_tools.jsonl). The final targets are
the agreed ones or the adjudicated ones.

Writes rq1_coded.jsonl. Usage: python3 rq1_finalize.py DATA_DIR CODES_DIR   (also imported by rq1_disputes.py)
"""
import collections, glob, json, os, re, sys

DISPATCH = {"command", "commands", "action", "operation", "method", "subcommand"}
data, idx = None, None


def setup(data_dir, codes_dir):
    """Point the module at a data directory and a coding directory (index.json)."""
    global data, idx
    data = data_dir
    idx = {x["pair"]: x for x in json.load(open(os.path.join(codes_dir, "index.json")))}


def slug(sid):
    return re.sub(r"[^\w.-]+", "_", sid)


cache = {}


def tools(sid, v):
    if sid not in cache:
        best = {}
        for line in open(os.path.join(data, "tools", slug(sid) + ".jsonl")):
            r = json.loads(line)
            if r["status"] == "ok" or r["version"] not in best:
                best[r["version"]] = r
        cache[sid] = {v: {t["name"]: t for t in r.get("tools") or []} for v, r in best.items() if r["status"] == "ok"}
    return cache[sid][v]


def schema(t):
    s = t.get("inputSchema") or {}
    return set(s.get("properties") or {}), set(s.get("required") or [])


def load(paths):
    out = collections.defaultdict(dict)
    for p in paths:
        for l in open(p):
            r = json.loads(l)
            if "code" in r:
                out[r["pair"]][r["tool"]] = r
    return out


def classify(pair, codes):
    """{removed tool: (class, targets, flags)} for one set of codes of one update; flags["group"]
    numbers the change (connected group) the tool belongs to within the update."""
    p = idx[pair]
    A, B = tools(p["server"], p["from"]), tools(p["server"], p["to"])
    targets, unclear = {}, set()
    for tool, c in codes.items():
        t = [x for x in c["targets"] if x in B]
        if c["code"] == "unclear":
            unclear.add(tool)
        targets[tool] = t
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for tool, ts in targets.items():
        for t in ts:
            parent[find(("old", tool))] = find(("new", t))
            if t in A:  # a surviving tool: its old self is one more old tool in the group
                parent[find(("old", t))] = find(("new", t))
    groups = collections.defaultdict(set)
    for node in list(parent):
        groups[find(node)].add(node)
    out, number = {}, {}
    for tool in sorted(targets):
        key = find(("old", tool)) if targets[tool] and tool not in unclear else ("alone", tool)
        number.setdefault(key, len(number) + 1)
    for tool, ts in targets.items():
        gid = {"group": number[find(("old", tool)) if ts and tool not in unclear else ("alone", tool)]}
        if tool in unclear:
            out[tool] = ("unclear", ts, gid)
            continue
        if not ts:
            out[tool] = ("1→0", ts, gid)
            continue
        g = groups[find(("old", tool))]
        a, b = sum(k == "old" for k, _ in g), sum(k == "new" for k, _ in g)
        cls = "1→1" if a == 1 and b == 1 else "n→1" if b == 1 else "1→n" if a == 1 else "n→m"
        old = schema(A[tool])
        flags = {**gid, "dispatch": any((schema(B[t])[0] - old[0]) & DISPATCH for t in ts)}
        if cls == "1→1":
            flags["params_changed"] = schema(B[ts[0]]) != old
        if cls == "n→1":
            flags["into_existing"] = ts[0] in A
        out[tool] = (cls, ts, flags)
    return out


def kappa(a, b):
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = collections.Counter(a), collections.Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / n / n
    return round(po, 3), round((po - pe) / (1 - pe), 3) if pe < 1 else None


def main(codes_dir):
    first = load(sorted(glob.glob(os.path.join(codes_dir, "codes_*.jsonl"))))
    second = load([os.path.join(codes_dir, "second.jsonl")] + sorted(glob.glob(os.path.join(codes_dir, "second_more_*.jsonl"))))
    adjudicated = {(r["pair"], r["tool"]): r for r in map(json.loads, open(os.path.join(codes_dir, "adjudicated_tools.jsonl")))}
    summary = {}
    for p in sorted(glob.glob(os.path.join(codes_dir, "codes_*.jsonl"))):
        for l in open(p):
            r = json.loads(l)
            if "summary" in r:
                summary[r["pair"]] = r["summary"]

    # agreement on the coders' own codes, classes derived the same way
    fa, fb, ta, lines = [], [], [], []
    for pair in sorted(first):
        c1, c2 = classify(pair, first[pair]), classify(pair, second[pair])
        for tool in sorted(first[pair]):
            fa.append(c1[tool][0])
            fb.append(c2[tool][0])
            ta.append(set(c1[tool][1]) == set(c2[tool][1]))
            if c1[tool][0] != c2[tool][0] or set(c1[tool][1]) != set(c2[tool][1]):
                lines.append(f"  pair {pair} {tool}: {c1[tool][0]} {c1[tool][1]} / {c2[tool][0]} {c2[tool][1]}")
    head = [f"two coders on all {len(first)} updates, {len(fa)} removed tools",
            f"derived class: agreement {kappa(fa, fb)[0]}, Cohen's kappa {kappa(fa, fb)[1]}",
            f"same target set: {sum(ta)} of {len(ta)} ({round(100 * sum(ta) / len(ta), 1)}%)",
            f"sent to adjudication (targets differ or either unclear): {len(adjudicated)}",
            "differences (class and targets, first / second):"]
    open(os.path.join(data, "logs", "rq1_agreement.txt"), "w").write("\n".join(head + lines) + "\n")
    print("\n".join(head[:4]))

    rows = []
    for pair in sorted(first):
        p = idx[pair]
        final = {}
        for tool in first[pair]:
            a, b = first[pair][tool], second[pair][tool]
            if (pair, tool) in adjudicated:
                d = adjudicated[(pair, tool)]
                final[tool] = {"code": "unclear" if d["unclear"] else "mapped", "targets": d["targets"]}
            else:
                assert set(a["targets"]) == set(b["targets"]) and "unclear" not in (a["code"], b["code"]), (pair, tool)
                final[tool] = {"code": "mapped", "targets": a["targets"]}
        for tool, (c, ts, flags) in classify(pair, final).items():
            d = adjudicated.get((pair, tool))
            flags["group"] = f"{pair}/{flags['group']}"
            rows.append({"server": p["server"], "from": p["from"], "to": p["to"], "tool": tool, "class": c,
                         "targets": ts, **flags, "adjudicated": d["reason"] if d else None,
                         "note": first[pair][tool].get("note"), "pair_summary": summary.get(pair)})
    removed = {(json.loads(l)["server"], json.loads(l)["to"], json.loads(l)["tool"]): json.loads(l)
               for l in open(os.path.join(data, "rq1_removed.jsonl"))}
    assert len(rows) == len(removed) and all((r["server"], r["to"], r["tool"]) in removed for r in rows)
    for r in rows:
        m = removed[(r["server"], r["to"], r["tool"])]
        r["to_date"], r["restored_in"] = m["to_date"], m["restored_in"]
    with open(os.path.join(data, "rq1_coded.jsonl"), "w") as f:
        for r in sorted(rows, key=lambda r: (r["server"], r["to_date"], r["tool"])):
            f.write(json.dumps(r) + "\n")
    c = collections.Counter(r["class"] for r in rows)
    print(len(rows), dict(c.most_common()))
    print("1→1 with changed params:", sum(r.get("params_changed", False) for r in rows if r["class"] == "1→1"),
          "| n→1 into an existing tool:", sum(r.get("into_existing", False) for r in rows if r["class"] == "n→1"),
          "| dispatch:", sum(r.get("dispatch", False) for r in rows))


if __name__ == "__main__":
    setup(sys.argv[1], sys.argv[2])
    main(sys.argv[2])
