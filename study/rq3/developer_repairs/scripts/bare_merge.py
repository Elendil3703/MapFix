"""RQ3.2: final codes of the bare-name items (bare_codebook.md) and the files they accept.

Final code = the two coders' code where they agree, else the adjudicator's.
A "yes" accepts every candidate file of the (server, project) pair.
Writes OUT (one line per accepted file: server, repo, path, code) and prints
agreement and Cohen's kappa.
Usage: python3 bare_merge.py CODING_DIR CANDIDATES OUT

Reference copy (replication package). It reads the dataset under its local file names: sample_projects.jsonl =
dataset/projects.jsonl, rq1_coded.jsonl = dataset/removed_tools.jsonl, server_list.json = dataset/servers.json,
version_pairs.jsonl = dataset/updates.jsonl, tools/<package>.jsonl = dataset/tool_lists/<package>.jsonl.gz. The
history scan clones public repositories; its intermediate outputs (timelines, snippets, coding items) hold repository
text and are not released. The case-level results are in ../results/ and are read by ../../reproduce_tables.py.
"""
import collections, json, os, sys

coding, cand_path, out = sys.argv[1:4]
load = lambda name: {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(coding, name))}
items, A, B, adj = load("bare_items.jsonl"), load("bare_a.jsonl"), load("bare_b.jsonl"), load("bare_adjudicated.jsonl")
final = {i: A[i]["code"] if A[i]["code"] == B[i]["code"] else adj[i]["code"] for i in items}
n = len(items)
pa, pb = collections.Counter(A[i]["code"] for i in items), collections.Counter(B[i]["code"] for i in items)
po = sum(A[i]["code"] == B[i]["code"] for i in items) / n
pe = sum(pa[c] * pb[c] for c in set(pa) | set(pb)) / n / n
yes = {(items[i]["server"], items[i]["repo"]) for i in items if final[i] == "yes"}
with open(out, "w") as f:
    for line in open(cand_path):
        c = json.loads(line)
        if (c["server"], c["repo"]) in yes:
            f.write(json.dumps({"server": c["server"], "repo": c["repo"], "path": c["path"], "code": "yes"}) + "\n")
print(json.dumps({"items": n, "final": dict(collections.Counter(final.values())), "agreement": round(po, 3),
                  "kappa": round((po - pe) / (1 - pe), 3), "disputes": n - round(po * n)}))
