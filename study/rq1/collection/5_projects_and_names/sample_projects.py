"""Paper Section 3, Step 5 (sampling): sample the same number of downstream projects for every selected server.

A few servers are used by thousands of projects and would dominate any
statistic over all projects (the five largest hold about half of all
server-project pairs). So every downstream analysis uses a fixed sample of
N projects per server:

  - the projects of a server are the repositories with an entry for it in
    entries.jsonl (forks and templates already removed in step 2);
  - a project must have an agent configuration file that was fetched and
    parsed, so its tool settings can be observed (true for every project
    found in step 1; the check is kept explicit and reported);
  - one repository per owner (chosen at random), so one person's copies of
    a configuration count once;
  - N owners drawn at random with a fixed seed.

A repository can be drawn for several servers; the unit of analysis is the
(server, project) pair. Each pair records the agents whose files mention the
server and its pinning (the most locked form if its files differ:
exact > range > @latest > no version; remote servers cannot be pinned).

Writes sample_projects.jsonl (published as dataset/projects.jsonl). Usage: python3 sample_projects.py DATA_DIR
"""
import collections, json, os, random, sys

data = sys.argv[1]
N, SEED = 100, 20261028
LOCK = {"exact": 4, "range": 3, "latest-tag": 2, "no-version": 1, "remote": 0}
sel = json.load(open(os.path.join(data, "server_list.json")))
servers = [x["server"] for x in sel["local"] + sel["remote"]]
entries = collections.defaultdict(list)
for line in open(os.path.join(data, "entries.jsonl")):
    r = json.loads(line)
    if r["server"] in servers:
        entries[(r["server"], r["repo"])].append(r)

rng = random.Random(SEED)
rows, report = [], []
for sid in servers:
    repos = sorted({repo for s, repo in entries if s == sid})
    observable = [repo for repo in repos if any(e["path"] for e in entries[(sid, repo)])]
    by_owner = collections.defaultdict(list)
    for repo in observable:
        by_owner[repo.split("/")[0].lower()].append(repo)
    owners = sorted(by_owner)
    picked = rng.sample(owners, N)
    for owner in sorted(picked):
        repo = rng.choice(sorted(by_owner[owner]))
        es = entries[(sid, repo)]
        rows.append({"server": sid, "repo": repo, "owner": owner,
                     "agents": sorted({e["client"] for e in es}), "files": sorted({e["path"] for e in es}),
                     "pin": max((e["pin"] for e in es), key=lambda p: LOCK.get(p, -1)),
                     "pins": sorted({e["pin"] for e in es})})
    report.append((sid, len(repos), len(repos) - len(observable), len(owners)))

with open(os.path.join(data, "sample_projects.jsonl"), "w") as f:
    for r in rows:
        f.write(json.dumps(r) + "\n")
print(f"{len(rows)} (server, project) pairs, {len({r['repo'] for r in rows})} distinct repositories, "
      f"{len(servers)} servers x {N}")
print("projects without an observable config file:", sum(x[2] for x in report))
print("fewest owners:", min(report, key=lambda x: x[3]))
