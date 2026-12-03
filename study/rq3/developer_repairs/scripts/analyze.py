"""RQ3.2 / RQ3.3 numbers from the history scan (scan_history.py).

Unit: the (server, project) pair, as everywhere downstream; also counted per
(pair, removed tool) reference.

For one removed tool in one pair, "present" at time t = some file at a step 6
location names it in its latest version up to t: in a structured form, or as a
bare name that is confirmed: the (pair, file, tool) is a stale reference of
step 6 (coded there), or the (pair, file) was coded "yes" here
(bare_codebook.md). Without ACCEPTED every bare match counts, and the
unconfirmed ones that make a reference exposed are written to
OUT_DIR/bare_candidates.jsonl for coding.
  exposed        present on the day the server removed it (d), or named later
                 ("written after removal": the reference was already stale when written)
  dropped early  present before d but no longer on d (not a repair)
  repaired       after exposure, the first commit at which no file names it;
                 time to repair = that commit's time minus the exposure start
                 (d, or the commit that wrote it after d); still named at the
                 repository's latest commit = still open on the scan date
                 (censored there)
  active         the repository has a commit after exposure began (otherwise
                 nobody could have repaired it)
  how            at the repairing commit, per file that stopped naming it: the
                 file was deleted; it now names a tool that took the removed one
                 over (RQ1 targets); it now allows the whole server; or the
                 reference was just removed
A pair is exposed if any of its removed tools is; it counts as repaired when
all of them are, at the latest of their repair times.
Kaplan-Meier estimates of the share repaired within 30, 90 and 180 days.
RQ3.3: commits at which a pair's MCP configuration changed from no version /
latest / a range to an exact version; after_exposure marks those made after
the pair's exposure to a removed tool began.

Writes OUT_DIR/repairs.json and OUT_DIR/repair_refs.jsonl (one line per
exposed reference, for coding the repairs).
Usage: python3 analyze.py TIMELINES OUT_DIR SCAN_DATE STEP6_STALE_REFS [ACCEPTED]   (SCAN_DATE YYYY-MM-DD)

Reference copy (replication package). It reads the dataset under its local file names: sample_projects.jsonl =
dataset/projects.jsonl, rq1_coded.jsonl = dataset/removed_tools.jsonl, server_list.json = dataset/servers.json,
version_pairs.jsonl = dataset/updates.jsonl, tools/<package>.jsonl = dataset/tool_lists/<package>.jsonl.gz. The
history scan clones public repositories; its intermediate outputs (timelines, snippets, coding items) hold repository
text and are not released. The case-level results are in ../results/ and are read by ../../reproduce_tables.py.
"""
import collections, datetime, json, os, re, sys

timelines, outdir, scan_date, step6 = sys.argv[1:5]
accepted_path = sys.argv[5] if len(sys.argv) > 5 else None
confirmed = {(r["server"], r["repo"], r["path"], r["tool"]) for r in map(json.loads, open(step6))}
accepted = {(r["server"], r["repo"], r["path"]) for r in map(json.loads, open(accepted_path)) if r["code"] == "yes"} \
    if accepted_path else None
DAY = 86400


def day_ts(s):
    return int(datetime.datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=datetime.timezone.utc).timestamp())


refs, pins = collections.defaultdict(list), collections.defaultdict(list)
for line in open(timelines):
    r = json.loads(line)
    if r.get("kind") == "pin":
        pins[(r["server"], r["repo"])].append(r)
    else:
        key = (r["server"], r["repo"], r["path"], r["tool"])
        ok = key in confirmed or accepted is None or key[:3] in accepted
        r["unconfirmed_bare"] = not (key in confirmed) and any(e.get("bare") and not e.get("structured") for e in r["events"])
        for e in r["events"]:
            if e["present"] is not None and "bare" in e:
                e["present"] = e["structured"] or (e["bare"] and ok)
        refs[(r["server"], r["repo"], r["tool"])].append(r)


def present_at(files, t):
    """does any file name the tool in its latest version at or before t?"""
    for f in files:
        state = False
        for e in f["events"]:
            if e["t"] <= t:
                state = bool(e["present"])
        if state:
            return True
    return False


rows, candidates = [], collections.defaultdict(set)
for (server, repo, tool), files in refs.items():
    info = files[0]["removed"]
    d = day_ts(info["date"])
    head = max(f["head_time"] for f in files)
    times = sorted({e["t"] for f in files for e in f["events"]})
    was_before = any(present_at(files, t) for t in times if t < d)
    if present_at(files, d):
        start, kind = d, "present_at_removal"
    else:
        later = [t for t in times if t > d and present_at(files, t)]
        if not later:
            rows.append({"server": server, "repo": repo, "tool": tool, "status": "dropped_early" if was_before else "never"})
            continue
        start, kind = later[0], "written_after_removal"
    gone = [t for t in times if t > start and not present_at(files, t)]
    rec = {"server": server, "repo": repo, "tool": tool, "class": info["class"], "removed_on": info["date"],
           "removed_in": info["version"], "start": start, "exposure": kind,
           "files": sorted({f["path"] for f in files if any(e["present"] for e in f["events"])}),
           "form": "structured" if any(e.get("structured", e["present"]) for f in files for e in f["events"]) else "bare"}
    if accepted is None:
        for f in files:
            if f["unconfirmed_bare"] and any(e["present"] for e in f["events"]):
                candidates[(server, repo, f["path"])].add(tool)
    if gone:
        r = gone[0]
        how = set()
        for f in files:
            before = [e for e in f["events"] if e["t"] < r]
            at = [e for e in f["events"] if e["t"] == r]
            if before and before[-1]["present"] and at:
                e = at[-1]
                how.add("file_deleted" if e["present"] is None else "new_tool" if e["target"] else
                        "server_wildcard" if e["wildcard"] else "removed")
        rec.update(status="repaired", repaired_at=r, days=round((r - start) / DAY, 1), how=sorted(how),
                   commit=next(e["commit"] for f in files for e in f["events"] if e["t"] == r))
    else:
        rec.update(status="open", censored_at=day_ts(scan_date), days=round((day_ts(scan_date) - start) / DAY, 1))
    rec["active"] = head > start
    rows.append(rec)

exposed = [x for x in rows if x["status"] in ("repaired", "open")]
pairs = collections.defaultdict(list)
for x in exposed:
    pairs[(x["server"], x["repo"])].append(x)
pair_rows = []
for k, xs in pairs.items():
    rep = all(x["status"] == "repaired" for x in xs)
    start = min(x["start"] for x in xs)
    end = max(x["repaired_at"] if x["status"] == "repaired" else x["censored_at"] for x in xs)
    pair_rows.append({"server": k[0], "repo": k[1], "repaired": rep, "days": round((end - start) / DAY, 1),
                      "written_after_removal": all(x["exposure"] == "written_after_removal" for x in xs),
                      "active": any(x["active"] for x in xs)})


def km(items, horizons=(30, 90, 180, 365)):
    """Kaplan-Meier: share repaired within each horizon; items = (days, repaired?)"""
    s, out, at_risk = 1.0, {}, len(items)
    for t in sorted({d for d, ev in items if ev}):
        died = sum(1 for d, ev in items if d == t and ev)
        at_risk = sum(1 for d, _ in items if d >= t)
        s *= 1 - died / at_risk
        for h in horizons:
            if t <= h:
                out[h] = 1 - s
    for h in horizons:
        out.setdefault(h, 0.0)
    med = None
    s2 = 1.0
    for t in sorted({d for d, ev in items if ev}):
        died = sum(1 for d, ev in items if d == t and ev)
        s2 *= 1 - died / sum(1 for d, _ in items if d >= t)
        if s2 <= 0.5:
            med = t
            break
    return {str(h): round(100 * v, 1) for h, v in sorted(out.items())}, med


exact = re.compile(r"[@:=]=?v?\d+\.\d+(\.\d+)?$")


def floating(spec):
    return not exact.search(spec)


pinned_back = []
start_of = {(p["server"], p["repo"]): min(x["start"] for x in pairs[(p["server"], p["repo"])]) for p in pair_rows}
for (server, repo), ps in pins.items():
    ps = sorted(ps, key=lambda p: p["t"])
    for prev, cur in zip(ps, ps[1:]):
        if prev["path"] == cur["path"] and prev["specs"] and cur["specs"] and \
                all(floating(s) for s in prev["specs"]) and not all(floating(s) for s in cur["specs"]):
            pinned_back.append({"server": server, "repo": repo, "path": cur["path"], "commit": cur["commit"],
                                "from": prev["specs"], "to": cur["specs"],
                                "date": datetime.datetime.fromtimestamp(cur["t"], datetime.timezone.utc).date().isoformat(),
                                "after_exposure": (server, repo) in start_of and cur["t"] >= start_of[(server, repo)]})

how = collections.Counter(h for x in exposed if x["status"] == "repaired" for h in x["how"])
res = {
    "references": {"exposed": len(exposed), "bare_only": sum(x["form"] == "bare" for x in exposed), "repaired": sum(x["status"] == "repaired" for x in exposed),
                   "written_after_removal": sum(x["exposure"] == "written_after_removal" for x in exposed),
                   "dropped_early": sum(x["status"] == "dropped_early" for x in rows),
                   "how": dict(how),
                   "by_class": {c: [sum(1 for x in exposed if x["class"] == c and x["status"] == "repaired"),
                                    sum(1 for x in exposed if x["class"] == c)] for c in sorted({x["class"] for x in exposed})}},
    "pairs": {"exposed": len(pair_rows), "repaired": sum(p["repaired"] for p in pair_rows),
              "servers": len({p["server"] for p in pair_rows}),
              "structured": len({(x["server"], x["repo"]) for x in exposed if x["form"] == "structured"}),
              "all_written_after_removal": sum(p["written_after_removal"] for p in pair_rows),
              "active": sum(p["active"] for p in pair_rows),
              "open_active": sum(p["active"] and not p["repaired"] for p in pair_rows)},
    "km_pairs": km([(p["days"], p["repaired"]) for p in pair_rows]),
    "km_pairs_active": km([(p["days"], p["repaired"]) for p in pair_rows if p["active"]]),
    "at_risk_pairs": {h: sum(p["days"] >= h for p in pair_rows) for h in (30, 90, 180, 365)},
    "open_days": sorted(p["days"] for p in pair_rows if not p["repaired"]),
    "km_refs": km([(x["days"], x["status"] == "repaired") for x in exposed]),
    "repair_days_observed": sorted(p["days"] for p in pair_rows if p["repaired"]),
    "pinned_exact_after_removal": pinned_back,
}
os.makedirs(outdir, exist_ok=True)
json.dump(res, open(os.path.join(outdir, "repairs.json"), "w"), indent=1)
if accepted is None:
    with open(os.path.join(outdir, "bare_candidates.jsonl"), "w") as f:
        for (server, repo, path), tools in sorted(candidates.items()):
            f.write(json.dumps({"server": server, "repo": repo, "path": path, "tools": sorted(tools)}) + "\n")
with open(os.path.join(outdir, "repair_refs.jsonl"), "w") as f:
    for x in exposed:
        f.write(json.dumps(x) + "\n")
print(json.dumps({k: v for k, v in res.items() if k not in ("repair_days_observed", "open_days")}, indent=1)[:4000])
