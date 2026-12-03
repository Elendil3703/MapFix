"""Paper Section 4.1.2 (drift categories), labeling input: write one review sheet per version pair with
removed tools, for the two LLM labelers (codebook: dataset/codebooks/removed_tools.md).

Each sheet lists the removed tools (with the naive match from rq1_removed.py
as a hint), the added tools and the unchanged ones, each with its parameters
(* = required) and the first 400 characters of its description (160 for
unchanged tools). Also writes index.json (pair number -> server and versions).

Usage: python3 rq1_sheets.py DATA_DIR OUT_DIR [--full PAIR_LIST]
  --full  sheets for adjudication: only the pairs listed in PAIR_LIST
          (one pair_NNN.md per line), full descriptions, no hint line
"""
import collections, json, os, re, sys

data, out = sys.argv[1], sys.argv[2]
full = set(open(sys.argv[sys.argv.index("--full") + 1]).read().split()) if "--full" in sys.argv else None
os.makedirs(out, exist_ok=True)


def slug(s):
    return re.sub(r"[^\w.-]+", "_", s)


rows = [json.loads(l) for l in open(os.path.join(data, "rq1_removed.jsonl"))]
pairs = collections.OrderedDict()
for r in rows:
    pairs.setdefault((r["server"], r["from"], r["to"]), []).append(r)
cache = {}


def tools(sid):
    if sid not in cache:
        best = {}
        for line in open(os.path.join(data, "tools", slug(sid) + ".jsonl")):
            r = json.loads(line)
            if r["status"] == "ok" or r["version"] not in best:
                best[r["version"]] = r
        cache[sid] = {v: {t["name"]: t for t in r.get("tools") or []} for v, r in best.items() if r["status"] == "ok"}
    return cache[sid]


def fmt(t, n=400):
    if full is not None:
        n = None
    s = t.get("inputSchema") or {}
    req = set(s.get("required") or [])
    ps = ", ".join(p + ("*" if p in req else "") for p in (s.get("properties") or {}))
    d = re.sub(r"\s+", " ", t.get("description") or "")[:n] if n else \
        "\n    ".join(l.strip() for l in (t.get("description") or "").strip().splitlines())
    return f"- `{t['name']}`  params: [{ps}]\n  desc: {d}"


index = []
for i, ((sid, a, b), rs) in enumerate(pairs.items(), 1):
    if full is not None and f"pair_{i:03d}.md" not in full:
        continue
    T = tools(sid)
    A, B = T[a], T[b]
    added, kept = sorted(set(B) - set(A)), sorted(set(A) & set(B))
    lines = [f"# Pair {i}: {sid} {a} -> {b}", "", f"## Removed ({len(rs)})"]
    for r in rs:
        lines.append(fmt(A[r["tool"]]))
        if full is None:
            lines.append(f"  hint: auto={r['kind']} targets={r['targets']} restored_later={r['restored_in']}")
    lines += ["", f"## Added ({len(added)})"] + [fmt(B[x]) for x in added]
    lines += ["", f"## Unchanged names in the new version ({len(kept)})"] + [fmt(B[x], 160) for x in kept]
    open(os.path.join(out, f"pair_{i:03d}.md"), "w").write("\n".join(lines) + "\n")
    index.append({"pair": i, "server": sid, "from": a, "to": b, "n_removed": len(rs), "n_added": len(added)})
json.dump(index, open(os.path.join(out, "index.json"), "w"), indent=0)
print(len(index), "sheets,", sum(x["n_removed"] for x in index), "removed tools")
