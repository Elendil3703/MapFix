"""Original script behind the RQ1 upstream numbers of paper Sections 4.1.2 and 4.1.3: the drift categories of
the removed tools and changes of sample B (Table "Drift Categories of the 692 Changes in Sample B"), the
deleted tools still in the source code, and the release-note labels with their Cohen's kappa.

The release notes of each update that removes tools were labeled against codebook_notes.md (published as
dataset/codebooks/release_notes.md: notice none / silent / generic / named; migration; breaking_label) by
two LLM labelers (Claude Opus 5.5) independently; where they differ, a third labeler decided without
knowing who gave which answer (adjudicated_notes.jsonl, from rq1_disputes.py).

Counted over the 49 servers of server_list.json: a remote server takes the rows of the package standing in
for its history, so a package that is also on the list counts once for each server (as in
evolution_stats.py). The labeling itself is per package (106 updates, 851 removed tools; 118 updates and
930 removed tools per server).

Reads the local file names rq1_coded.jsonl, rq1_hidden.jsonl, rq1_notice.jsonl and evolution_stats.json
(published as dataset/removed_tools.jsonl and dataset/deleted_tools_in_source.jsonl; rq1_notice.jsonl is
staged as study/rq1/data/release_notes_collected.jsonl) and CODES_DIR (study/rq1/data/labels/release_notes/).
Writes rq1_notes_coded.jsonl (published as dataset/release_notes.jsonl), rq1_stats.json and
logs/rq1_notes_agreement.txt.
Usage: python3 rq1_summary.py DATA_DIR CODES_DIR
  CODES_DIR holds notes_codes_*.jsonl, notes_second*.jsonl and adjudicated_notes.jsonl
"""
import collections, glob, json, os, re, sys

data, notes_dir = sys.argv[1], sys.argv[2]
FIELDS = ("notice", "migration", "breaking_label")


def fname(sid, a, b):
    return re.sub(r"[^\w.-]+", "_", f"{sid}_{a}_{b}") + ".md"


def kappa(a, b):
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = collections.Counter(a), collections.Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / n / n
    return round(po, 3), round((po - pe) / (1 - pe), 3) if pe < 1 else None


first = {}
for p in sorted(glob.glob(os.path.join(notes_dir, "notes_codes_*.jsonl"))):
    for l in open(p):
        r = json.loads(l)
        first[r["file"]] = r
second = {}
for p in [os.path.join(notes_dir, "notes_second.jsonl")] + sorted(glob.glob(os.path.join(notes_dir, "notes_second_more_*.jsonl"))):
    for l in open(p):
        r = json.loads(l)
        second[r["file"]] = r
adjudicated = {json.loads(l)["file"]: json.loads(l) for l in open(os.path.join(notes_dir, "adjudicated_notes.jsonl"))}
ks = sorted(first)
assert set(second) == set(first)
log = [f"two coders on all {len(ks)} releases"]
for f in FIELDS:
    log.append(f"{f}: agreement, kappa {kappa([first[k][f] for k in ks], [second[k][f] for k in ks])}")
log += [f"  disagreement {k} {f}: {first[k][f]} / {second[k][f]} -> adjudicated {adjudicated[k][f]}" for k in ks
        for f in FIELDS if first[k][f] != second[k][f]]
open(os.path.join(data, "logs", "rq1_notes_agreement.txt"), "w").write("\n".join(log) + "\n")

out = {}
sel = json.load(open(os.path.join(data, "server_list.json")))
history = {x["server"]: x["server"] for x in sel["local"]} | {x["server"]: x["package"] for x in sel["remote"]}


def per_server(rows):
    """one copy of each package row for every server whose history it is"""
    return [dict(r, server=s, package=r["server"]) for s, pkg in history.items() for r in rows if r["server"] == pkg]


coded = per_server([json.loads(l) for l in open(os.path.join(data, "rq1_coded.jsonl"))])
hidden = {(r["server"], r["to"], r["tool"]): r["in_new_code"] for r in map(json.loads, open(os.path.join(data, "rq1_hidden.jsonl")))}
n = len(coded)
c = collections.Counter(r["class"] for r in coded)
by_server = collections.defaultdict(collections.Counter)
for r in coded:
    by_server[r["server"]][r["class"]] += 1
deleted = [r for r in coded if r["class"] == "1→0"]
one = [r for r in coded if r["class"] == "1→1"]
many = [r for r in coded if r["class"] == "n→1"]
out["removed"] = {
    "tools": n, "updates": len({(r["server"], r["to"]) for r in coded}), "servers": len(by_server),
    "classes": {k: [v, round(100 * v / n, 1)] for k, v in c.most_common()},
    "servers_with_class": {k: sum(1 for s in by_server.values() if s[k]) for k in c},
    "1→1_params_changed": sum(r["params_changed"] for r in one),
    "1→1_plain_top_servers": collections.Counter(r["server"] for r in one if not r["params_changed"]).most_common(2),
    "n→1_into_existing": sum(r["into_existing"] for r in many),
    "deleted_still_in_code": [sum(hidden[(r["package"], r["to"], r["tool"])] for r in deleted), len(deleted)],
    "restored_later": [sum(bool(r["restored_in"]) for r in coded), n],
}

# Drift categories counted by change: one connected group of old and new tools is one change (rq1_finalize.py),
# and one tool whose name stays but whose parameters change in a breaking way in one update is one
# change (evolution_stats.json rq1_kept_names). Shares use largest remainders so they add up to 100.0
# (the paper rounds each share on its own instead).
groups = collections.defaultdict(list)
for r in coded:
    groups[(r["server"], r["group"])].append(r)
gc = collections.Counter(v[0]["class"] for v in groups.values())
ev = json.load(open(os.path.join(data, "evolution_stats.json")))
counts = {"1→1": gc["1→1"], "n→1": gc["n→1"], "1→n": gc["1→n"], "n→m": gc["n→m"], "1→0": gc["1→0"],
          "param": ev["rq1_kept_names"]["param_breaking"][0]}
total = sum(counts.values())
raw = {k: 1000 * v / total for k, v in counts.items()}
tenths = {k: int(v) for k, v in raw.items()}
for k in sorted(raw, key=lambda k: raw[k] - tenths[k], reverse=True)[:1000 - sum(tenths.values())]:
    tenths[k] += 1
name = {k: counts[k] for k in ("1→1", "n→1", "1→n", "n→m", "1→0")}
nt = sum(name.values())
nraw = {k: 1000 * v / nt for k, v in name.items()}
ntenths = {k: int(v) for k, v in nraw.items()}
for k in sorted(nraw, key=lambda k: nraw[k] - ntenths[k], reverse=True)[:1000 - sum(ntenths.values())]:
    ntenths[k] += 1
merges = [v for v in groups.values() if v[0]["class"] == "n→1"]
out["changes"] = {
    "total": total, "counts": counts, "share": {k: tenths[k] / 10 for k in counts},
    "name_changes": nt, "name_share": {k: ntenths[k] / 10 for k in name},
    "name_updates": len({(v[0]["server"], v[0]["to"]) for v in groups.values()}),
    "param_updates": ev["rq1_kept_names"]["updates_with_param_breaking"],
    "updates": ev["q2_3_pairs"]["breaking"][0],
    "merge_tools": sum(len(v) for v in merges),
    # every rename (1→1) of the two packages that renamed most of their tools, and the updates they sit in
    "rename_from_two_packages": sum(1 for v in groups.values() if v[0]["class"] == "1→1"
                                    and v[0]["package"] in ("npm:@azure/mcp", "npm:xcodebuildmcp")),
    "rename_from_two_packages_by_update": {f'{v[0]["package"]} {v[0]["from"]}→{v[0]["to"]}': n for v, n in
                                           ((g[0], len(g)) for g in [[w for w in groups.values() if w[0]["class"] == "1→1"
                                            and w[0]["package"] == pk and (w[0]["from"], w[0]["to"]) == ft]
                                            for pk, ft in sorted({(w[0]["package"], (w[0]["from"], w[0]["to"])) for w in groups.values()
                                            if w[0]["class"] == "1→1" and w[0]["package"] in ("npm:@azure/mcp", "npm:xcodebuildmcp")})])},
    "rename_params_changed": sum(1 for v in groups.values() if v[0]["class"] == "1→1" and v[0]["params_changed"]),
    "deleted_still_in_code": out["removed"]["deleted_still_in_code"][0],
}

notice = per_server([json.loads(l) for l in open(os.path.join(data, "rq1_notice.jsonl"))])
with open(os.path.join(data, "rq1_notes_coded.jsonl"), "w") as f:
    rows = []
    for x in notice:
        k = fname(x["package"], x["from"], x["to"])
        if k in adjudicated:
            code = {f: adjudicated[k][f] for f in FIELDS}
        else:
            assert all(first[k][f] == second[k][f] for f in FIELDS), k
            code = {f: first[k][f] for f in FIELDS}
        row = {"server": x["server"], "from": x["from"], "to": x["to"], "bump": x["bump"], "n_removed": x["n_removed"],
               "sources": x["sources"], "n_named_exact": x["n_named"], **code, "note": first[k]["note"]}
        rows.append(row)
        f.write(json.dumps(row) + "\n")
m = len(rows)
out["notice"] = {
    "releases": m,
    "notice": {k: [v, round(100 * v / m, 1)] for k, v in collections.Counter(r["notice"] for r in rows).most_common()},
    "migration_yes": [sum(r["migration"] == "yes" for r in rows), m],
    "breaking_label_yes": [sum(r["breaking_label"] == "yes" for r in rows), m],
    "bump": dict(collections.Counter(r["bump"] for r in rows).most_common()),
    "bump_table": {k: [v, round(100 * v / m, 1)] for k, v in (
        ("major", sum(r["bump"] == "major" for r in rows)),
        ("0.x", sum(r["bump"].startswith("0.x") for r in rows)),
        ("minor", sum(r["bump"] == "minor" for r in rows)),
        ("patch", sum(r["bump"] == "patch" for r in rows)),
        ("calver", sum(r["bump"] == "calver" for r in rows)))},
    "major_and_told": sum(r["bump"] == "major" and r["notice"] in ("generic", "named") for r in rows),
    "tools_in_silent_or_no_notes": [sum(r["n_removed"] for r in rows if r["notice"] in ("none", "silent")), n],
}
json.dump(out, open(os.path.join(data, "rq1_stats.json"), "w"), indent=1)
print("\n".join(log))
print(json.dumps(out, indent=1))
