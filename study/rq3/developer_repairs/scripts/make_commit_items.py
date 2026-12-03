"""RQ3.2: material for coding the commits at which stale references disappeared
(repair_commit_codebook.md).

One item per (repository, commit) among analyze.py's repaired references: the
removed tools, the commit message, all files it touched and the diff of the
files that held the reference (GitHub API, via gh). Commits already in
EARLIER (an earlier items file) keep their id, so their codes can be reused.

Writes OUT (outside the project: messages and diffs are third-party text).
Usage: python3 make_commit_items.py REPAIR_REFS OUT [EARLIER]

Reference copy (replication package). It reads the dataset under its local file names: sample_projects.jsonl =
dataset/projects.jsonl, rq1_coded.jsonl = dataset/removed_tools.jsonl, server_list.json = dataset/servers.json,
version_pairs.jsonl = dataset/updates.jsonl, tools/<package>.jsonl = dataset/tool_lists/<package>.jsonl.gz. The
history scan clones public repositories; its intermediate outputs (timelines, snippets, coding items) hold repository
text and are not released. The case-level results are in ../results/ and are read by ../../reproduce_tables.py.
"""
import collections, json, subprocess, sys

refs_path, out = sys.argv[1:3]
earlier = {(x["repo"], x["commit"]): x for x in map(json.loads, open(sys.argv[3]))} if len(sys.argv) > 3 else {}
by = collections.defaultdict(list)
for line in open(refs_path):
    x = json.loads(line)
    if x["status"] == "repaired":
        by[(x["repo"], x["commit"])].append(x)
n = max([int(x["id"][1:]) for x in earlier.values()] + [0])
with open(out, "w") as f:
    for (repo, c), xs in sorted(by.items()):
        tools = [{"tool": x["tool"], "class": x["class"], "removed_on": x["removed_on"], "exposure": x["exposure"],
                  "form": x["form"]} for x in xs]
        if (repo, c) in earlier:
            f.write(json.dumps(dict(earlier[(repo, c)], removed_tools=tools), ensure_ascii=False) + "\n")
            continue
        n += 1
        d = json.loads(subprocess.run(["gh", "api", f"repos/{repo}/commits/{c}"], capture_output=True, text=True).stdout)
        files = {p for x in xs for p in x["files"]}
        f.write(json.dumps({
            "id": f"c{n:02d}", "repo": repo, "commit": c, "server": xs[0]["server"], "removed_tools": tools,
            "message": d["commit"]["message"][:1500], "files_in_commit": len(d["files"]),
            "all_files": [x["status"] + " " + x["filename"] for x in d["files"]][:60],
            "patches_of_referring_files": {x["filename"]: (x.get("patch") or "")[:5000] for x in d["files"] if x["filename"] in files}},
            ensure_ascii=False) + "\n")
