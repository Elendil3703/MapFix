"""Items for repair_pertool_codebook.md: every invalidated tool of every repair group, for both repairs.

For each of the 218 groups (sample_exclusions.py applied: excluded groups and names dropped) two items are built:
  - the agent's repair with the complete prompt: the run `<group>-repair_keep-new-r1` in WORK/judging_repair/items.jsonl
    (Copilot also WORK/judging_keep32/items.jsonl), the same run data/repair_bytool.json and recount_repair.py use;
  - the method's repair: `<agent>:<group>-method_nocfg` in METHOD_DIR/items_method_nocfg.jsonl.
`tools` gives each invalidated tool its reference (`ref`):
  Rename renamed, Merge merged, Split split, Regroup regrouped, with `targets` from data/<agent>_groups.jsonl;
  Deletion from data/task_need_final.json keyed by (package or server, tool): default_off / other_tool / gone / automatic
  with `how` (Serena's `how` corrected by CORRECTIONS, the server check);
  merged tools that fate_table/tool_fate_table.jsonl marks default_off (the newest server still lists them with a
  switch, fate_table/switch_tools.jsonl) get `switch`, built from fate_table/switches.json.
`refs` per tool from the item's `stale_after` (path, position, still). Item ids are opaque (salted hash); the key
(id -> agent, group, repair) is written to OUT/key.json, which coders never see. No field names the repair kind; a
cut or filtered diff points to a neutral copy of the whole diff in OUT/records/.
Writes OUT/items.jsonl (input order), OUT/key.json, OUT/records/, OUT/batches/batch_NN.jsonl (shuffled, seed 20261113).
Usage: python3 pertool_items.py METHOD_DIR OUT_DIR CORRECTIONS_JSON

Reference copy (replication package). WORK_ROOT stands for the folder that held the local work folders (agent run
records, coding batches); REPORTS_DIR for the folder that held the analysis scripts and their data. Neither is
released: the run records contain third-party repository files. The case-level results are in ../results/ and are
read by ../../reproduce_tables.py.
"""
import collections, hashlib, json, os, random, re, secrets, sys

import sample_exclusions as sx

method_dir, out, corr_path = (os.path.expandvars(p) for p in sys.argv[1:4])
here = os.path.dirname(os.path.abspath(__file__))
fate_dir = os.path.join(here, "..", "fate_table")
WORK = {"claude": "$WORK_ROOT/rq3oa-work", "codex": "$WORK_ROOT/rq3cx-work", "cursor": "$WORK_ROOT/rq3cu-work", "copilot": "$WORK_ROOT/rq3cp-work", "opencode": "$WORK_ROOT/rq3oc-work"}
CLASS = {"Rename": "renamed", "Merge": "merged", "Split": "split", "Regroup": "regrouped"}
EXPECT = {"groups": 218, "tools": 1682, "Deletion": 1281, "Merge": 292, "Rename": 95, "Regroup": 14}
MAX_BATCH_CHARS, MAX_BATCH_ITEMS = 150000, 12

need = {(r["server"], r["tool"]): r for r in json.load(open(os.path.join(here, "data", "task_need_final.json")))}
for c in json.load(open(corr_path)):
    assert need[(c["server"], c["tool"])]["fate"] == c["fate"], c
    need[(c["server"], c["tool"])] = dict(need[(c["server"], c["tool"])], how=c["how"])
table = collections.defaultdict(dict)
for r in map(json.loads, open(os.path.join(fate_dir, "tool_fate_table.jsonl"))):
    table[r["server"]][r["tool"]] = r
listed = collections.defaultdict(set)  # tools a non-default start of the newest version lists
for r in map(json.loads, open(os.path.join(fate_dir, "switch_tools.jsonl"))):
    if r["label"] != "default" and r["status"] == "ok":
        listed[r["server"]] |= set(r["tools"])
switches = json.load(open(os.path.join(fate_dir, "switches.json")))


def switch_text(pkg, tool, sw):
    """the setting that loads a merged tool again, from switches.json, worded like task_need_final.json's `how`"""
    s = switches[pkg]
    vals = sw["values"]
    assert vals == ["all"], (pkg, tool, sw)
    if s["kind"] == "arg":
        arg = " ".join(a.replace("{value}", s["all"]) for a in s["args"])
        if "serena" in pkg:
            return f"{arg} (or agent_interface: {s['all']} in serena_config.yml)"
        return arg
    if s.get("per_tool"):
        if "exa" in pkg:  # same wording as the Exa rows of task_need_final.json
            return f"tools={tool} (MCP URL tools parameter or the local {s['key']} selection)"
        return f"{s['key']} including {tool}"
    return f"{s['key']}={s['all']}"


def ref_of(g, s):
    pkg = g.get("package") or g["server"]
    if s["class"] == "Deletion":
        n = need.get((pkg, s["tool"]))
        if n is None:
            raise SystemExit(f"no task_need_final record for {pkg} {s['tool']} (group {g['agent']} {g['id']})")
        r = {"tool": s["tool"], "ref": n["fate"]}
        if n["how"]:
            r["how"] = n["how"]
        return r
    r = {"tool": s["tool"], "ref": CLASS[s["class"]], "targets": s["targets"]}
    if s["class"] == "Merge":
        t = table[g["server"]].get(s["tool"]) or table[pkg].get(s["tool"]) or {}
        if t.get("fate") == "default_off":
            assert s["tool"] in listed[pkg] | listed[g["server"]], (pkg, s["tool"])
            r["switch"] = switch_text(pkg, s["tool"], t["switch"])
    return r


def unquote(p):
    """git quotes paths with non-ASCII bytes as octal escapes"""
    if p.startswith('"') and p.endswith('"'):
        p = p[1:-1].encode("latin1").decode("unicode_escape").encode("latin1").decode("utf-8", "replace")
    return p


def files_from_diff(text):
    res = []
    for l in text.splitlines():
        m = re.match(r'diff --git ("a/.*"|a/.*) ("b/.*"|b/.*)$', l)
        if m:
            p = unquote(m.group(2)).replace("b/", "", 1) if m.group(2).startswith('"') else m.group(2)[2:]
            if p not in res:
                res.append(p)
    return res


def complete(stat_paths, header_paths):
    """replace `.../tail` abbreviations of a diffstat by the full path from the diff headers where one matches"""
    res = []
    for p in stat_paths:
        if p.startswith(".../") or p.startswith('"...'):
            tail = unquote(p.strip('"').replace("...", "", 1) if p.startswith('"') else p[3:])
            hit = [h for h in header_paths if h.endswith(tail)]
            p = hit[0] if len(hit) == 1 else p
        res.append(p)
    return res


def stat_files(stat):
    """paths of a `git diff --stat` text, and the number of files it says changed"""
    lines = [l for l in stat.splitlines() if " | " in l]
    m = re.search(r"(\d+) files? changed", stat)
    return [l.split(" | ")[0].strip() for l in lines], int(m.group(1)) if m else len(lines)


key_path = os.path.join(out, "key.json")
salt = json.load(open(key_path))["salt"] if os.path.exists(key_path) else secrets.token_hex(16)
opaque = lambda s: "p" + hashlib.sha256((salt + s).encode()).hexdigest()[:6]
os.makedirs(os.path.join(out, "records"), exist_ok=True)
os.makedirs(os.path.join(out, "batches"), exist_ok=True)

M = {r["id"]: r for r in map(json.loads, open(os.path.join(method_dir, "items_method_nocfg.jsonl")))}
items, key, stats = [], {}, collections.Counter()
for agent, w in WORK.items():
    W = os.path.expandvars(w)
    G = sx.trim(agent, [dict(json.loads(l), agent=agent) for l in open(os.path.join(here, "data", f"{agent}_groups.jsonl"))])
    I = {i["id"]: i for i in map(json.loads, open(os.path.join(W, "judging_repair", "items.jsonl")))}
    extra = os.path.join(W, "judging_keep32", "items.jsonl")
    if os.path.exists(extra):
        I.update({i["id"]: i for i in map(json.loads, open(extra))})
    for g in G:
        stats["groups"] += 1
        tools = [ref_of(g, s) for s in g["stale"]]
        for s in g["stale"]:
            stats[s["class"]] += 1
        names = [t["tool"] for t in tools]
        run = f"{g['id']}-repair_keep-new-r1"
        mkey = f"{agent}:{g['id']}-method_nocfg"
        if run not in I or mkey not in M:
            raise SystemExit(f"missing run: {agent} {run if run not in I else mkey}")
        for kind, it in (("agent_keep", I[run]), ("method_nocfg", M[mkey])):
            oid = opaque(f"{agent}:{g['id']}:{kind}")
            assert oid not in key, "id collision"
            refs = collections.OrderedDict((n, []) for n in names)
            for r in it["stale_after"]:
                if r["tool"] in refs:
                    refs[r["tool"]].append({"path": r["path"], "position": r["position"], "still": r["still"]})
            assert all(refs.values()), (agent, g["id"], kind, [n for n, v in refs.items() if not v])
            res = {"id": oid, "server_alias": it["server_alias"], "tools": tools, "refs": refs, "new_tools": it["new_tools"],
                   "diff": it["diff"], "diff_truncated": bool(it.get("diff_truncated"))}
            if kind == "agent_keep":
                post = json.load(open(os.path.join(W, "results_repair", run + ".post.json")))
                full = post["diff_text"]
                f_diff = files_from_diff(full)
                f_stat, n_stat = stat_files(it["files_changed"])
                files = f_diff if len(full) < 200000 and len(f_diff) == n_stat else complete(f_stat, f_diff)
                stats["agent files_changed from diff headers" if files is f_diff else "agent files_changed from stat"] += 1
                if it.get("diff_note"):
                    res["diff_note"] = it["diff_note"]
                if res["diff_truncated"] or it.get("diff_note"):
                    rec = os.path.join(out, "records", oid + ".json")
                    json.dump({"diff_text": full}, open(rec, "w"), ensure_ascii=False)
                    res["full_record_file"] = rec
                    stats["agent items with full_record_file"] += 1
            else:
                assert not res["diff_truncated"], mkey
                files = list(it["files_changed"])
            res["files_changed"] = files
            res["final_answer"] = it["final_answer"]
            key[oid] = {"agent": agent, "group": g["id"], "repair": kind, "source": run if kind == "agent_keep" else mkey}
            stats["items"] += 1
            stats["tools"] += len(tools)
            for t in tools:
                stats["ref " + t["ref"] + (" +switch" if "switch" in t else "")] += 1
            items.append(res)

print(json.dumps(dict(sorted(stats.items())), ensure_ascii=False, indent=1))
per_side = dict(stats, tools=stats["tools"] / 2)  # groups and classes are counted once per group, tools once per item
bad = {k: (per_side[k], v) for k, v in EXPECT.items() if per_side[k] != v}
if bad or stats["items"] != 2 * EXPECT["groups"] or stats["tools"] != 2 * EXPECT["tools"]:
    raise SystemExit(f"totals differ from the brief: {bad}, items {stats['items']}, tools {stats['tools']}")
for it in items:  # nothing may name the repair kind
    flat = json.dumps({k: v for k, v in it.items() if k not in ("diff", "final_answer", "new_tools", "refs", "tools")})
    assert not re.search(r"method|repair_keep|request|nocfg", flat), it["id"]

with open(os.path.join(out, "items.jsonl"), "w") as f:
    for i in items:
        f.write(json.dumps(i, ensure_ascii=False) + "\n")
json.dump({"salt": salt, "note": "opaque id -> agent, group, repair; never give this file to coders", "items": key},
          open(key_path, "w"), ensure_ascii=False, indent=1)
order = items[:]
random.Random(20261113).shuffle(order)
batches, cur, size = [], [], 0
for i in order:
    n = len(json.dumps(i, ensure_ascii=False))
    if cur and (len(cur) >= MAX_BATCH_ITEMS or size + n > MAX_BATCH_CHARS):
        batches.append(cur)
        cur, size = [], 0
    cur.append(i)
    size += n
batches.append(cur)
for b, part in enumerate(batches, 1):
    with open(os.path.join(out, "batches", f"batch_{b:02d}.jsonl"), "w") as f:
        for i in part:
            f.write(json.dumps(i, ensure_ascii=False) + "\n")
sizes = sorted(((len(json.dumps(i, ensure_ascii=False)), i["id"]) for i in items), reverse=True)
print("batches", len(batches), "items per batch", min(map(len, batches)), "-", max(map(len, batches)),
      "largest batch chars", max(sum(len(json.dumps(i, ensure_ascii=False)) for i in p) for p in batches))
print("largest items", sizes[:3])
