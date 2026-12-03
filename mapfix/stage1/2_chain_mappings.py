"""MapFix Stage 1, Step 4: mapping chaining.

1_match_tools.py decides, for one update (two consecutive releases), where each removed tool went. A downstream
project may hold a name from any older release, and the client always gets the newest tool list, so the table a
project looks up must give the result in the newest release. This script follows each removed name through later
updates: if a replacement tool is still in the newest release the chain stops there; if the replacement tool
disappears in a later update, the chain continues from that update.

Composition: rename then rename = rename; a regroup step, or a merge together with several final replacement tools,
gives regrouped; several final replacement tools without a merge give split; one final replacement tool after a
merge (also a split whose parts were merged again) gives merged. The option value of the last step that has one is
kept. A deletion at any step ends the chain as a deletion ("removed"). A name that is back in the newest release is
not stale and gets "present". A replacement tool that vanishes in an update with no mapping is "unknown" (the gap
cannot be followed).

Inputs: dataset/releases.json (release order), dataset/tool_lists/*.jsonl.gz (the newest release with a tool list),
and the mappings of 1_match_tools.py. Output: one JSON line per removed name (server, tool, fate, targets, options),
sorted by server and name. study/rq4/table_accuracy/evaluate_chaining.py applies the same chaining to the labels.

Usage (from the repo root): python3 mapfix/stage1/2_chain_mappings.py dataset mapfix/stage1/data/mappings.jsonl \
    mapfix/stage1/data/chained_mappings.jsonl
"""
import collections, gzip, json, os, re, sys

slug = lambda s: re.sub(r"[^\w.-]+", "_", s)


def step(r, side):
    """One update's mapping of a row: the matcher's ("pred") or the labelers' ("coded")."""
    if side == "pred":
        return r["pred"], r["targets"], r.get("options") or []
    return r["coded"], r["coded_targets"], []


def make_chainer(data, rows):
    """Returns (events, latest, final): final(server, name, side) is the fate of an old name in the newest release."""
    versions = json.load(open(os.path.join(data, "releases.json")))
    order = {s: {v["version"]: i for i, v in enumerate(vs)} for s, vs in versions.items()}

    # newest release with a tool list, per server
    ok = {}
    tdir = os.path.join(data, "tool_lists")
    for f in sorted(os.listdir(tdir)):
        if f.endswith(".jsonl.gz"):
            with gzip.open(os.path.join(tdir, f), "rt") as fh:
                for line in fh:
                    r = json.loads(line)
                    if r.get("status") == "ok":
                        ok.setdefault(f[:-len(".jsonl.gz")], {})[r["version"]] = {t["name"] for t in r.get("tools") or []}
    latest = {}
    for s in {r["server"] for r in rows}:
        have = ok[slug(s)]
        v = max(have, key=lambda x: order[s].get(x, -1))
        latest[s] = have[v]

    # removal events per server and name, in release order
    events = collections.defaultdict(list)
    for r in rows:
        events[(r["server"], r["tool"])].append(r)
    for k in events:
        events[k].sort(key=lambda r: order[k[0]][r["to"]])

    def chain(server, row, side, depth=0):
        """Final fate of the name removed in `row`: (class, sorted final targets, options) in the newest release."""
        cls, targets, opts = step(row, side)
        if cls == "1→0" or not targets:
            return ("removed", (), ())
        merge = cls == "n→1"
        split = cls == "1→n"
        regroup = cls == "n→m"
        finals, options = set(), list(opts)
        for t in targets:
            if t in latest[server]:
                finals.add(t)
                continue
            later = [e for e in events.get((server, t), []) if order[server][e["to"]] > order[server][row["from"]]]
            if not later or depth > 20:
                return ("unknown", (), ())
            c, tg, op = chain(server, later[0], side, depth + 1)
            if c in ("removed", "unknown"):
                return (c, (), ())
            merge |= c == "merged"
            split |= c == "split"
            regroup |= c == "regrouped"
            finals |= set(tg)
            options = list(op) or options
        # A regroup step, or a merge together with several final targets, gives regrouped; several final targets
        # without a merge give split; one final target after a merge (also a split whose parts were merged again)
        # gives merged; renames only give renamed.
        many = len(finals) > 1
        if regroup or (merge and many):
            fate = "regrouped"
        elif many:
            fate = "split"
        elif merge or split:
            fate = "merged"
        else:
            fate = "renamed"
        return (fate, tuple(sorted(finals)), tuple(options))

    def final(server, name, side):
        """Fate of an old name in the newest release, starting from its last disappearance."""
        if name in latest[server]:
            return ("present", (), ())
        ev = events.get((server, name))
        if not ev:
            return None
        return chain(server, ev[-1], side)

    return events, latest, final


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    data, mappings, out = sys.argv[1:4]
    rows = [json.loads(l) for l in open(mappings)]
    events, _, final = make_chainer(data, rows)
    n = collections.Counter()
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w") as f:
        for s, name in sorted(events):
            c, tg, op = final(s, name, "pred")
            n[c] += 1
            f.write(json.dumps({"server": s, "tool": name, "fate": c, "targets": list(tg), "options": list(op)},
                               ensure_ascii=False) + "\n")
    print(f"{sum(n.values())} removed names:", dict(n), "->", out)


if __name__ == "__main__":
    main()
