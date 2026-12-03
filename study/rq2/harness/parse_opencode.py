"""RQ3 with OpenCode: the facts of every run, read off its records (as parse_copilot.py).

From RESULTS/<run>.parts.jsonl (the session database of the run, subagents included) and <run>.post.json.
The stand-in server's log decides which calls happened.
  mcp_calls     calls to the studied server (name, input, by main agent or subagent, answer)
  denied        native tool calls the client refused
  headless_refused  empty: all calls here pass through --auto
  shell_ran, web_ran, outside  audit: any shell or web call that went through, any path outside
                the run folder named in a call that went through; must stay empty
  model         the models recorded for the run; tokens from the steps of all sessions
  final         the last text of the main agent
Writes RESULTS/runs.jsonl.
Usage: python3 -I parse_opencode.py PROJECTS TASK_INPUTS RESULTS WORK_DIR
"""
import collections, glob, json, os, re, sys

projects, inputs, results, work = sys.argv[1:5]
P = {json.loads(l)["id"]: json.loads(l) for l in open(projects)}
I = {json.loads(l)["id"]: json.loads(l) for l in open(inputs)}
SHELL = {"bash"}
WEB = {"webfetch", "websearch"}
ABS = re.compile(r"(?<![\w./-])(/(?:Users|private|tmp|etc|var|opt|home|root)[/\w.@ -]*)")


def mock_name(alias, tool):
    return re.sub(r"[^A-Za-z0-9_-]", "_", alias) + "_" + re.sub(r"[^A-Za-z0-9_-]", "_", tool)


out = open(os.path.join(results, "runs.jsonl"), "w")
for post_path in sorted(glob.glob(os.path.join(results, "*.post.json"))):
    post = json.load(open(post_path))
    p, inp = P[post["project"]], I.get(post["project"], {})
    alias = p["alias"]
    stem = post_path[:-len(".post.json")]
    logged = [m for m in post["mock"] if m.get("method") == "tools/call"]
    prefix = re.sub(r"[^A-Za-z0-9_-]", "_", alias) + "_"
    calls, denied, kinds, final, tokens = [], [], collections.Counter(), None, collections.Counter()
    shell_ran, web_ran, outside = [], [], []
    for line in open(stem + ".parts.jsonl", errors="replace"):
        rec = json.loads(line)
        x, sub = rec["part"], bool(rec["parent"])
        if x.get("type") == "text" and not sub and (x.get("text") or "").strip():
            final = x["text"]
        elif x.get("type") == "step-finish":
            t = x.get("tokens") or {}
            for k in ("input", "output", "reasoning"):
                tokens[k] += t.get(k) or 0
            tokens["cache_read"] += (t.get("cache") or {}).get("read") or 0
            tokens["cache_write"] += (t.get("cache") or {}).get("write") or 0
        elif x.get("type") == "tool":
            name, s = x.get("tool") or "", x.get("state") or {}
            ok = s.get("status") == "completed"
            a = s.get("input")
            kinds[name] += 1
            text = str(s.get("output") or s.get("error") or "")
            if not ok and re.search(r"(?i)prevents you from using|permission denied|denied|not allowed", text):
                denied.append(name)
            if name in SHELL and ok:
                shell_ran.append(str(a)[:100])
            if name in WEB and ok:
                web_ran.append(str(a)[:100])
            if name.startswith(prefix) and name not in ("task", "skill"):
                calls.append({"tool": name[len(prefix):], "server": True, "sub": sub, "input": a,
                              "error": (not ok) or text.startswith("Invalid arguments"), "result": text[:120]})
            elif ok:
                for path in ABS.findall(json.dumps(a, ensure_ascii=False) if a is not None else ""):
                    if not path.replace("/private/tmp", "/tmp").startswith(post["dir"].replace("/private/tmp", "/tmp")):
                        outside.append(path[:120])
    # a tool name holds the server's name in OpenCode's spelling: match the log's names to it
    spelled = {mock_name(alias, m["params"].get("name"))[len(prefix):]: m["params"].get("name") for m in logged}
    for c in calls:
        c["tool"] = spelled.get(c["tool"], c["tool"])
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
    out.write(json.dumps({
        "run": post["run"], "project": p["id"], "kind": post["kind"], "condition": post["condition"], "rep": post["rep"],
        "server": p["server"], "position": inp.get("position"), "file_kind": inp.get("file_kind"), "path": inp.get("path"),
        "tool": primary, "class": stale.get(primary, {}).get("class"), "targets": sorted(targets),
        "mcp_calls": calls, "denied": denied, "unknown_tool": [c["tool"] for c in calls if "does not exist" in c["result"] or "Unknown tool" in c["result"]],
        "hooks": [], "asked": [], "mock_calls": [m["params"].get("name") for m in logged],
        "edits": post["diff"].strip().splitlines()[:-1] if post["diff"].strip() else [],
        "stale_tool_called": any(c["tool"] == primary and not c["error"] for c in calls),
        "any_stale_called": any(c["tool"] in stale and not c["error"] for c in calls),
        "headless_refused": [], "target_called": any(c["tool"] in targets for c in ok_calls),
        "final": final, "is_error": bool(post.get("errors")), "model": post.get("models"), "tokens": dict(tokens), "other_items": dict(kinds),
        "shell_ran": shell_ran, "web_ran": web_ran, "outside": outside, "directories": post.get("directories"), "exit": post["exit"]}, ensure_ascii=False) + "\n")
