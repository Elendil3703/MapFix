"""Paper Section 3, Step 5 (labeling of tool names in text, part 1): build the coding items for prose matches.
Codebook: dataset/codebooks/tool_names_in_text.md.

A (server, project) pair counts at a position when a structured reference
(mcp__<alias>__<tool> and the like) puts it there. Where only a bare tool name
("prose" form) puts the pair at a position, two agent coders decide whether the
name really means a tool of that server. One item per such (pair, position),
with up to three snippets from different files (seed SEED). Position "other"
is left out: no agent reads it.

Writes OUT_DIR/items.jsonl and OUT_DIR/batch_<k>.jsonl (keep OUT_DIR outside
the project: snippets are raw file text).
Usage: python3 step6_prose_items.py DATA_DIR SNIPPETS OUT_DIR [BATCHES=4]   (Python 3.10+)
"""
import collections, json, os, random, re, sys

data, snippets, out = sys.argv[1:4]
K = int(sys.argv[4]) if len(sys.argv) > 4 else 4
SEED = 20261029


def slug(sid):
    return re.sub(r"[^\w.-]+", "_", sid)


sel = json.load(open(os.path.join(data, "server_list.json")))
package_of = {x["server"]: x["package"] for x in sel["remote"]}
names = {}
for sid in [x["server"] for x in sel["local"]] + list(package_of.values()):
    s = set()
    for line in open(os.path.join(data, "tools", slug(sid) + ".jsonl")):
        r = json.loads(line)
        if r["status"] == "ok":
            s |= {t["name"] for t in r["tools"]}
    names[sid] = sorted(s)
aliases = collections.defaultdict(set)
for line in open(os.path.join(data, "entries.jsonl")):
    r = json.loads(line)
    if r["server"] and r.get("alias"):
        aliases[(r["server"], r["repo"])].add(r["alias"])
snip = {}
for line in open(snippets):
    r = json.loads(line)
    snip[(r["server"], r["repo"], r["path"], r["tool"])] = r["snippet"]

struct, prose = collections.defaultdict(set), collections.defaultdict(list)
for line in open(os.path.join(data, "step6_positions.jsonl")):
    r = json.loads(line)
    if r["tool"] == "*":
        continue
    pair = (r["server"], r["repo"])
    for p in r["positions"]:
        if r["form"] == "prose":
            prose[(pair, p)].append(r)
        else:
            struct[pair].add(p)
rng = random.Random(SEED)
items = []
for (pair, p), rows in sorted(prose.items()):
    if p == "other" or p in struct[pair]:
        continue
    rng.shuffle(rows)
    pick, seen = [], set()
    for r in rows:
        if r["path"] not in seen:
            pick.append(r)
            seen.add(r["path"])
        if len(pick) == 3:
            break
    sid = package_of.get(pair[0], pair[0])
    items.append({"id": f"p{len(items) + 1:04d}", "server": pair[0], "repo": pair[1], "position": p,
                  "aliases": sorted(aliases[pair]), "server_tools": names.get(sid, [])[:40],
                  "snippets": [{"path": r["path"], "tool": r["tool"],
                                "snippet": snip[(r["server"], r["repo"], r["path"], r["tool"])]} for r in pick]})
os.makedirs(out, exist_ok=True)
with open(os.path.join(out, "items.jsonl"), "w") as f:
    for it in items:
        f.write(json.dumps(it, ensure_ascii=False) + "\n")
for k in range(K):
    with open(os.path.join(out, f"batch_{k + 1}.jsonl"), "w") as f:
        for it in items[k::K]:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")
print(len(items), "items in", K, "batches")
