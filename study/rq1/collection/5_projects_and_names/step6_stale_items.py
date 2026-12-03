"""Paper Section 3, Step 5 (labeling of tool names in text, part 2): coding items for pairs whose only stale references are bare tool names.

A pair is stale when it refers to a tool that is not in the server's newest
version. With structured references this is read off directly. When the only
stale references of a pair are bare tool names (form "prose", at a position
whose item was coded "yes"), two agent coders decide whether one of those
stale names really means this server's tool. One item per pair, up to three
snippets of stale tools from different files (seed SEED).

Bare names at a position that also holds a structured reference of the pair
have no item of their own (step6_prose_items.py skips them), so their stale
names were never coded. Pairs whose only stale references are such names get
items too, numbered after the first ones.

Writes OUT_DIR/stale_items.jsonl (keep it outside the project: snippets).
Usage: python3 step6_stale_items.py DATA_DIR CODES_DIR ITEMS SNIPPETS OUT_DIR   (Python 3.10+)
"""
import collections, glob, json, os, random, re, sys

data, codes, items_path, snippets, out = sys.argv[1:6]
SEED = 20261030


def load(pattern):
    d = {}
    for p in sorted(glob.glob(os.path.join(codes, pattern))):
        for line in open(p):
            if line.strip():
                r = json.loads(line)
                d[r["id"]] = r
    return d


a, b, adj = load("a_batch_*.jsonl"), load("b_batch_*.jsonl"), load("adjudicated_prose.jsonl")
items = [json.loads(l) for l in open(items_path)]
yes = set()
for it in items:
    i = it["id"]
    code = a[i]["code"] if a[i]["code"] == b[i]["code"] and a[i]["code"] != "unclear" else adj[i]["code"]
    if code == "yes":
        yes.add((it["server"], it["repo"], it["position"]))
meta = {(it["server"], it["repo"]): it for it in items}
sel = json.load(open(os.path.join(data, "server_list.json")))
package_of = {x["server"]: x["package"] for x in sel["remote"]}
aliases = collections.defaultdict(set)
for line in open(os.path.join(data, "entries.jsonl")):
    r = json.loads(line)
    if r["server"] and r.get("alias"):
        aliases[(r["server"], r["repo"])].add(r["alias"])


def tool_names(sid):
    s = set()
    for line in open(os.path.join(data, "tools", re.sub(r"[^\w.-]+", "_", sid) + ".jsonl")):
        r = json.loads(line)
        if r["status"] == "ok":
            s |= {t["name"] for t in r["tools"]}
    return sorted(s)


snip = {}
for line in open(snippets):
    r = json.loads(line)
    snip[(r["server"], r["repo"], r["path"], r["tool"])] = r["snippet"]

rows = [json.loads(l) for l in open(os.path.join(data, "step6_positions.jsonl"))]
struct = collections.defaultdict(set)
for r in rows:
    if r["tool"] != "*" and r["form"] != "prose":
        struct[(r["server"], r["repo"])].update(r["positions"])
structured_stale, cand, cand2 = set(), collections.defaultdict(list), collections.defaultdict(list)
for r in rows:
    pair = (r["server"], r["repo"])
    if r["tool"] == "*" or r["in_latest"]:
        continue
    for p in r["positions"]:
        if p == "other":
            continue
        if r["form"] != "prose":
            structured_stale.add(pair)
        elif pair + (p,) in yes:
            cand[pair].append(r)
        elif p in struct[pair]:
            cand2[pair].append(r)
rng = random.Random(SEED)
os.makedirs(out, exist_ok=True)
n = 0
with open(os.path.join(out, "stale_items.jsonl"), "w") as f:
    first = sorted(set(cand) - structured_stale)
    for pair in first + sorted(set(cand2) - structured_stale - set(first)):
        rows = sorted({(r["path"], r["tool"]) for r in (cand[pair] if pair in cand else cand2[pair])})
        rng.shuffle(rows)
        pick, seen = [], set()
        for path, tool in rows:
            if path not in seen:
                pick.append((path, tool))
                seen.add(path)
            if len(pick) == 3:
                break
        it = meta.get(pair) or {"aliases": sorted(aliases[pair]),
                                "server_tools": tool_names(package_of.get(pair[0], pair[0]))[:40]}
        n += 1
        f.write(json.dumps({"id": f"s{n:03d}", "server": pair[0], "repo": pair[1], "aliases": it["aliases"],
                            "server_tools": it["server_tools"],
                            "snippets": [{"path": p, "tool": t, "snippet": snip[pair + (p, t)]} for p, t in pick]},
                           ensure_ascii=False) + "\n")
print(n, "stale items")
