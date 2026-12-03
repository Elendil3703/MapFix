"""RQ3.2: items for coding the unconfirmed bare names (bare_codebook.md).

One item per (server, project) of analyze.py's bare_candidates.jsonl, like
step 6 Part A (which coded per project and position): up to four of its files
(random, seed 20261030, distinct file names first) with up to two snippets of
one tool each, from scan_history.py's bare_snippets.jsonl; the project's
aliases for the server and some of the server's tool names. A "yes" accepts
all the pair's candidate files.

Writes OUT (outside the project: snippets quote third-party files).
Usage: python3 make_bare_items.py DATASET_DIR CANDIDATES SNIPPETS OUT

Reference copy (replication package). It reads the dataset under its local file names: sample_projects.jsonl =
dataset/projects.jsonl, rq1_coded.jsonl = dataset/removed_tools.jsonl, server_list.json = dataset/servers.json,
version_pairs.jsonl = dataset/updates.jsonl, tools/<package>.jsonl = dataset/tool_lists/<package>.jsonl.gz. The
history scan clones public repositories; its intermediate outputs (timelines, snippets, coding items) hold repository
text and are not released. The case-level results are in ../results/ and are read by ../../reproduce_tables.py.
"""
import collections, json, os, random, re, sys

ds, cand_path, snip_path, out = sys.argv[1:5]


def slug(sid):
    return re.sub(r"[^\w.-]+", "_", sid)


sel = json.load(open(os.path.join(ds, "server_list.json")))
package_of = {x["server"]: x["server"] for x in sel["local"]} | {x["server"]: x["package"] for x in sel["remote"]}
aliases = collections.defaultdict(set)
for line in open(os.path.join(ds, "entries.jsonl")):
    e = json.loads(line)
    if e.get("server") and e.get("alias"):
        aliases[(e["server"], e["repo"])].add(e["alias"])
snips = {}
for line in open(snip_path):
    r = json.loads(line)
    snips[(r["server"], r["repo"], r["path"], r["tool"])] = r["snippets"]
names = {}
pairs = collections.defaultdict(list)
for line in open(cand_path):
    c = json.loads(line)
    pairs[(c["server"], c["repo"])].append(c)
rng = random.Random(20261030)
with open(out, "w") as f:
    for i, ((server, repo), cs) in enumerate(sorted(pairs.items())):
        pkg = package_of[server]
        if pkg not in names:
            seen = []
            for l in open(os.path.join(ds, "tools", slug(pkg) + ".jsonl")):
                for t in json.loads(l).get("tools") or []:
                    if t["name"] not in seen:
                        seen.append(t["name"])
            names[pkg] = seen
        rng.shuffle(cs)
        seen, pick = set(), []
        for c in cs:  # distinct file names first
            if os.path.basename(c["path"]) not in seen and len(pick) < 4:
                seen.add(os.path.basename(c["path"]))
                pick.append(c)
        pick += [c for c in cs if c not in pick][:4 - len(pick)]
        files = []
        for c in pick:
            t = rng.choice(c["tools"])
            files.append({"path": c["path"], "tools": c["tools"][:8], "snippet_tool": t,
                          "snippets": snips.get((server, repo, c["path"], t), [])[:2]})
        f.write(json.dumps({"id": f"b{i + 1:04d}", "server": server, "repo": repo, "files_total": len(cs),
                            "aliases": sorted(aliases[(server, repo)]), "server_tools": names[pkg][:40],
                            "files": files}, ensure_ascii=False) + "\n")
print(i + 1, "items")
