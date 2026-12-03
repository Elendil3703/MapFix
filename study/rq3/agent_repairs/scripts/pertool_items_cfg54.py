"""Items for repair_pertool_codebook.md on the repairs made WITH the project's MCP config (phase 3).

Groups: every group with an agent repair run redone with the MCP config (WORK/results_repair_cfg, the keepcfg runs of
build_rerun_cfg.py) that is in the corrected sample (sample_exclusions.py). Two items per group:
  - the agent's run `<group>-repair_keep-new-r1` in WORK/results_repair_cfg (diff and stale_after from the post file,
    final answer read as make_repair_items.py does);
  - the method's repair with the config put back: `<agent>:<group>-method_cfg` in METHOD_DIR/items_method_cfg.jsonl.
    eval_build.py keeps a method_cfg item only where it differs from method_nocfg, so a group without one takes the
    method_nocfg item (the same repair).
`tools`, `ref`, `switch` and `how` exactly as pertool_items.py (reference_corrections.json applied); refs per tool from
the run's stale_after, read on the tree after that repair. In the agent's diff the sections of MCP config and settings
files come first, so that a written switch is never cut; a diff over LIMIT characters is cut and the whole diff is copied
to OUT/records/<id>.json. Ids are opaque (prefix c, own salt in OUT/key.json).
Usage: python3 pertool_items_cfg.py METHOD_DIR OUT_DIR CORRECTIONS_JSON

COPY for the 54 more with-config groups (unified_1117/pertool54/pertool_items_cfg54.py). Differences only:
the agent runs are read from WORK/results_repair_cfg54; only the groups of unified_1117/groups54.json are built;
sample_exclusions is imported from rq3_original_agent and the reference files are read from there.
Usage: python3.12 pertool_items_cfg54.py METHOD_DIR OUT_DIR CORRECTIONS_JSON
   METHOD_DIR holds items_method_cfg.jsonl (= unified_1117/method_cfg54/items_method_cfg54.jsonl) and items_method_nocfg.jsonl

Reference copy (replication package). WORK_ROOT stands for the folder that held the local work folders (agent run
records, coding batches); REPORTS_DIR for the folder that held the analysis scripts and their data. Neither is
released: the run records contain third-party repository files. The case-level results are in ../results/ and are
read by ../../reproduce_tables.py.
"""
import collections, glob, hashlib, json, os, random, re, secrets, sys

sys.path.insert(0, os.path.join(os.environ.get("REPORTS_DIR", "."), "rq3_original_agent"))
import sample_exclusions as sx

method_dir, out, corr_path = (os.path.expandvars(p) for p in sys.argv[1:4])
here = os.path.join(os.environ.get("REPORTS_DIR", "."), "rq3_original_agent")
SEL = {tuple(x) for x in json.load(open(os.path.expandvars("$WORK_ROOT/rq6-work/unified_1117/groups54.json")))}
fate_dir = os.path.join(here, "..", "fate_table")
WORK = {"claude": "$WORK_ROOT/rq3oa-work", "cursor": "$WORK_ROOT/rq3cu-work", "copilot": "$WORK_ROOT/rq3cp-work", "opencode": "$WORK_ROOT/rq3oc-work"}
CLASS = {"Rename": "renamed", "Merge": "merged", "Split": "split", "Regroup": "regrouped"}
LIMIT, MAX_BATCH_CHARS, MAX_BATCH_ITEMS = 30000, 150000, 12
CONFIG = re.compile(r"(^|/)(\.mcp\.json|mcp\.json|opencode\.jsonc?|settings(\.local)?\.json|config\.toml|cli\.json)$")

need = {(r["server"], r["tool"]): r for r in json.load(open(os.path.join(here, "data", "task_need_final.json")))}
for c in json.load(open(corr_path)):
    need[(c["server"], c["tool"])] = dict(need[(c["server"], c["tool"])], how=c["how"])
table = collections.defaultdict(dict)
for r in map(json.loads, open(os.path.join(fate_dir, "tool_fate_table.jsonl"))):
    table[r["server"]][r["tool"]] = r
switches = json.load(open(os.path.join(fate_dir, "switches.json")))


def switch_text(pkg, tool, sw):  # as pertool_items.py
    s = switches[pkg]
    assert sw["values"] == ["all"], (pkg, tool, sw)
    if s["kind"] == "arg":
        arg = " ".join(a.replace("{value}", s["all"]) for a in s["args"])
        return f"{arg} (or agent_interface: {s['all']} in serena_config.yml)" if "serena" in pkg else arg
    if s.get("per_tool"):
        if "exa" in pkg:
            return f"tools={tool} (MCP URL tools parameter or the local {s['key']} selection)"
        return f"{s['key']} including {tool}"
    return f"{s['key']}={s['all']}"


def ref_of(g, s):  # as pertool_items.py
    pkg = g.get("package") or g["server"]
    if s["class"] == "Deletion":
        n = need[(pkg, s["tool"])]
        r = {"tool": s["tool"], "ref": n["fate"]}
        if n["how"]:
            r["how"] = n["how"]
        return r
    r = {"tool": s["tool"], "ref": CLASS[s["class"]], "targets": s["targets"]}
    if s["class"] == "Merge":
        t = table[g["server"]].get(s["tool"]) or table[pkg].get(s["tool"]) or {}
        if t.get("fate") == "default_off":
            r["switch"] = switch_text(pkg, s["tool"], t["switch"])
    return r


def unquote(p):
    if p.startswith('"') and p.endswith('"'):
        p = p[1:-1].encode("latin1").decode("unicode_escape").encode("latin1").decode("utf-8", "replace")
    return p


def sections(text):
    """[(path, section text)] of a git diff"""
    parts = re.split(r"(?m)^(?=diff --git )", text)
    res = []
    for s in parts:
        if not s.strip():
            continue
        m = re.match(r'diff --git ("a/.*"|a/.*) ("b/.*"|b/.*)$', s.splitlines()[0])
        p = (unquote(m.group(2)).replace("b/", "", 1) if m.group(2).startswith('"') else m.group(2)[2:]) if m else ""
        res.append((p, s))
    return res


def final_answer(results, run):  # as make_repair_items.py
    final = None
    parts = os.path.join(results, run + ".parts.jsonl")
    if os.path.exists(parts):
        for line in open(parts, errors="replace"):
            x = json.loads(line)
            if x["part"].get("type") == "text" and not x["parent"] and (x["part"].get("text") or "").strip():
                final = x["part"]["text"]
    for line in open(os.path.join(results, run + ".jsonl"), errors="replace"):
        d = json.loads(line) if line.strip().startswith("{") else {}
        if d.get("type") == "result" and "result" in d:
            final = d["result"]
        elif d.get("type") == "item.completed" and d["item"].get("type") == "agent_message":
            final = d["item"]["text"]
        elif d.get("type") == "assistant.message" and (d["data"].get("content") or "").strip() and not d["data"].get("parentToolCallId"):
            final = d["data"]["content"]
    return (final or "")[-15000:]


os.makedirs(os.path.join(out, "records"), exist_ok=True)
os.makedirs(os.path.join(out, "batches"), exist_ok=True)
key_path = os.path.join(out, "key.json")
salt = json.load(open(key_path))["salt"] if os.path.exists(key_path) else secrets.token_hex(16)
opaque = lambda s: "c" + hashlib.sha256((salt + s).encode()).hexdigest()[:6]
MC = {r["id"]: r for r in map(json.loads, open(os.path.join(method_dir, "items_method_cfg.jsonl")))}
MN = {r["id"]: r for r in map(json.loads, open(os.path.join(method_dir, "items_method_nocfg.jsonl")))}
items, key, stats, groups = [], {}, collections.Counter(), []
for agent, w in WORK.items():
    W = os.path.expandvars(w)
    res_dir = os.path.join(W, "results_repair_cfg54")
    G = {g["id"]: g for g in sx.trim(agent, [json.loads(l) for l in open(os.path.join(here, "data", f"{agent}_groups.jsonl"))])}
    for p in sorted(glob.glob(os.path.join(res_dir, "*-repair_keep-new-r1.post.json"))):
        gid = os.path.basename(p).split("-")[0]
        if (agent, gid) not in SEL:
            continue
        if gid not in G:
            stats["keepcfg runs outside the corrected sample"] += 1
            continue
        g = G[gid]
        groups.append(f"{agent}:{gid}")
        tools = [ref_of(g, s) for s in g["stale"]]
        names = [t["tool"] for t in tools]
        run = f"{gid}-repair_keep-new-r1"
        post = json.load(open(p))
        mk = f"{agent}:{gid}-method_cfg"
        m = MC.get(mk)
        if m is None:
            m = MN[f"{agent}:{gid}-method_nocfg"]
            stats["method_cfg taken from method_nocfg (no difference)"] += 1
        for kind, src in (("agent_keepcfg", post), ("method_cfg", m)):
            oid = opaque(f"{agent}:{gid}:{kind}")
            refs = collections.OrderedDict((n, []) for n in names)
            for r in src["stale_after"]:
                if r["tool"] in refs:
                    refs[r["tool"]].append({"path": r["path"], "position": r["position"], "still": r["still"]})
            assert all(refs.values()), (agent, gid, kind, [n for n, v in refs.items() if not v])
            if kind == "agent_keepcfg":
                full = post["diff_text"]
                secs = sections(full)
                ordered = [s for p_, s in secs if CONFIG.search(p_)] + [s for p_, s in secs if not CONFIG.search(p_)]
                text = "".join(ordered)
                files = [p_ for p_, _ in secs]
                diff, cut = text[:LIMIT], len(text) > LIMIT or len(full) >= 200000
                answer = final_answer(res_dir, run)
                stats["agent config sections"] += sum(bool(CONFIG.search(p_)) for p_, _ in secs)
            else:
                diff, cut, files, answer = m["diff"], bool(m.get("diff_truncated")), list(m["files_changed"]), m["final_answer"]
                assert not cut
            item = {"id": oid, "server_alias": g["alias"], "tools": tools, "refs": refs, "new_tools": m["new_tools"],
                    "diff": diff, "diff_truncated": cut}
            if cut:
                rec = os.path.join(out, "records", oid + ".json")
                json.dump({"diff_text": full}, open(rec, "w"), ensure_ascii=False)
                item["full_record_file"] = rec
                stats["items with full_record_file"] += 1
            item["files_changed"] = files
            item["final_answer"] = answer
            key[oid] = {"agent": agent, "group": gid, "repair": kind,
                        "source": os.path.join(res_dir, run) if kind == "agent_keepcfg" else (mk if mk in MC else f"{agent}:{gid}-method_nocfg")}
            stats["items"] += 1
            stats["tools"] += len(tools)
            for t in tools:
                stats["ref " + t["ref"] + (" +switch" if "switch" in t else "")] += 1
            items.append(item)
stats["groups"] = len(groups)
print(json.dumps(dict(sorted(stats.items())), ensure_ascii=False, indent=1))
for it in items:
    flat = json.dumps({k: v for k, v in it.items() if k not in ("diff", "final_answer", "new_tools", "refs", "tools")})
    assert not re.search(r"method|repair_keep|keepcfg|request|nocfg", flat), it["id"]
with open(os.path.join(out, "items.jsonl"), "w") as f:
    for i in items:
        f.write(json.dumps(i, ensure_ascii=False) + "\n")
json.dump({"salt": salt, "note": "opaque id -> agent, group, repair; never give this file to coders", "groups": groups, "items": key},
          open(key_path, "w"), ensure_ascii=False, indent=1)
order = items[:]
random.Random(20261115).shuffle(order)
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
print("batches", len(batches), [len(p) for p in batches], "largest item", max(len(json.dumps(i, ensure_ascii=False)) for i in items))
