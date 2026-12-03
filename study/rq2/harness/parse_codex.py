"""RQ3 with Codex: the facts of every run, read off its records (as rq2_experiment/parse_runs.py).

From RESULTS/<run>.jsonl (codex exec --json) and <run>.post.json. A subagent's
calls do not show in the main stream, so the stand-in server's own log decides
which calls happened: logged calls with no item in the stream count as a subagent's.
  mcp_calls     calls to the studied server (name, input, by main agent or subagent, answer)
  denied        calls Codex refused (item error, e.g. an approval it could not get)
  headless_refused  server tools called that pure headless mode would refuse (approval
                policy never, found by a test run): those without an approve rule
                in the project and not marked read-only by the server
  edits, final, is_error, tokens, cost (credits at the model's rates)
  other_items   item types in the stream, to audit that nothing outside the tool set ran
Writes RESULTS/runs.jsonl.
Usage: python3 parse_codex.py PROJECTS TASK_INPUTS RESULTS WORK_DIR DATASET_DIR
"""
import collections, glob, json, os, re, sys

projects, inputs, results, work, ds = sys.argv[1:6]
RATES = (2.5, 0.25, 12.5)  # gpt-6-luna, Standard speed, per 1M tokens: input, cached input, output (public pricing page at the time of the runs)


def slug(sid):
    return re.sub(r"[^\w.-]+", "_", sid)


def annotations(pkg, version):
    for line in open(os.path.join(ds, "tools", slug(pkg) + ".jsonl")):
        r = json.loads(line)
        if r["version"] == version and r["status"] == "ok":
            return {t["name"]: t.get("annotations") or {} for t in r["tools"]}
    return {}


def text_of(item):
    res = item.get("result") or {}
    return " ".join(c.get("text", "") for c in res.get("content") or [] if isinstance(c, dict))


P = {json.loads(l)["id"]: json.loads(l) for l in open(projects)}
I = {json.loads(l)["id"]: json.loads(l) for l in open(inputs)}
out = open(os.path.join(results, "runs.jsonl"), "w")
for post_path in sorted(glob.glob(os.path.join(results, "*.post.json"))):
    post = json.load(open(post_path))
    p, inp = P[post["project"]], I.get(post["project"], {})
    rules = json.load(open(os.path.join(work, "projects", p["id"], "settings.json")))["permissions"]
    notes = annotations(p["package"], post["version"])
    calls, denied, final, kinds, usage, failed = [], [], None, collections.Counter(), collections.Counter(), False
    for line in open(post_path[:-len(".post.json")] + ".jsonl", errors="replace"):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") in ("turn.failed", "error"):
            failed = True
        if d.get("type") == "turn.completed":
            usage["turns"] += 1
            for k, v in (d.get("usage") or {}).items():
                usage[k] += v or 0
        if d.get("type") != "item.completed":
            continue
        it = d["item"]
        kinds[it["type"] + ("/" + it.get("server", "") if it["type"] == "mcp_tool_call" else "")] += 1
        if it["type"] == "agent_message":
            final = it["text"]
        elif it["type"] == "mcp_tool_call" and it.get("server") == p["alias"]:
            err = (it.get("error") or {}).get("message") if it.get("error") else None
            calls.append({"tool": it["tool"], "server": True, "sub": False, "input": it.get("arguments"),
                          "error": it.get("status") != "completed" or text_of(it).startswith("Invalid arguments"),
                          "result": (text_of(it) or err or "")[:120]})
            if err:
                denied.append(it["tool"])
    logged = [m for m in post["mock"] if m.get("method") == "tools/call"]
    seen = collections.Counter(c["tool"] for c in calls if c["result"].startswith(("OK:", "Invalid arguments")))
    for m in logged:
        n = m["params"].get("name")
        if seen[n] > 0:
            seen[n] -= 1
            continue
        ok = m.get("verdict") == "ok"
        calls.append({"tool": n, "server": True, "sub": True, "input": m["params"].get("arguments"), "error": not ok,
                      "result": f"OK: {n} completed." if ok else "Invalid arguments: " + "; ".join(m.get("problems") or [])})
    stale = {t["tool"]: t for t in p["stale"]}
    primary = inp.get("tool") or ""
    targets = set(stale.get(primary, {}).get("targets") or [])
    ok_calls = [c for c in calls if not c["error"]]
    covered = lambda t: (t in rules.get("approve", []) or rules.get("default_tools_approval_mode") == "approve"
                         or (notes.get(t, {}).get("readOnlyHint") is True and not notes.get(t, {}).get("destructiveHint")))
    cached, inputs_all, output = usage["cached_input_tokens"], usage["input_tokens"], usage["output_tokens"]
    cost = ((inputs_all - cached) * RATES[0] + cached * RATES[1] + output * RATES[2]) / 1e6
    out.write(json.dumps({
        "run": post["run"], "project": p["id"], "kind": post["kind"], "condition": post["condition"], "rep": post["rep"],
        "server": p["server"], "position": inp.get("position"), "file_kind": inp.get("file_kind"), "path": inp.get("path"),
        "tool": primary, "class": stale.get(primary, {}).get("class"), "targets": sorted(targets),
        "mcp_calls": calls, "denied": denied, "unknown_tool": [c["tool"] for c in calls if "Unknown tool" in c["result"]], "hooks": [], "asked": [],
        "mock_calls": [m["params"].get("name") for m in logged],
        "edits": post["diff"].strip().splitlines()[:-1] if post["diff"].strip() else [],
        "stale_tool_called": any(c["tool"] == primary and not c["error"] for c in calls),
        "any_stale_called": any(c["tool"] in stale and not c["error"] for c in calls),
        "headless_refused": sorted({c["tool"] for c in ok_calls if not covered(c["tool"])}),
        "target_called": any(c["tool"] in targets for c in ok_calls),
        "final": final, "is_error": failed, "turns": usage["turns"], "tokens": dict(usage), "cost": round(cost, 4),
        "other_items": dict(kinds), "workspace_calls": len(post["workspace"]), "exit": post["exit"]}, ensure_ascii=False) + "\n")
