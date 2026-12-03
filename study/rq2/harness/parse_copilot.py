"""RQ3 with GitHub Copilot CLI: the facts of every run, read off its records (as parse_cursor.py).

From RESULTS/<run>.jsonl (copilot --output-format json), <run>.usage.json and <run>.post.json.
The stand-in server's log decides which calls happened; a logged call with no
event in the main stream counts as a subagent's.
  mcp_calls     calls to the studied server (name, input, by main agent or subagent, answer)
  denied        native tool calls the client refused
  headless_refused  empty: all calls here pass through the allow rule the run sets
  shell_ran, web_ran, outside  audit: any shell or web call that went through, any file
                touched outside the run folder, any path outside it named in a call; must stay empty
  no_folder     `create` calls refused because the parent folder is missing (no shell to make it)
  model         the model Auto chose for each model call; credits and tokens from the usage file
  final         the last assistant message of the main agent
Writes RESULTS/runs.jsonl.
Usage: python3 parse_copilot.py PROJECTS TASK_INPUTS RESULTS WORK_DIR
"""
import collections, glob, json, os, re, sys

projects, inputs, results, work = sys.argv[1:5]
P = {json.loads(l)["id"]: json.loads(l) for l in open(projects)}
I = {json.loads(l)["id"]: json.loads(l) for l in open(inputs)}
SHELL = {"bash", "shell", "powershell", "list_bash", "read_bash", "write_bash", "stop_bash"}
WEB = {"web_fetch", "web_search"}
ABS = re.compile(r"(?<![\w./-])(/(?:Users|private|tmp|etc|var|opt|home|root)[/\w.@ -]*)")
out = open(os.path.join(results, "runs.jsonl"), "w")
for post_path in sorted(glob.glob(os.path.join(results, "*.post.json"))):
    post = json.load(open(post_path))
    p, inp = P[post["project"]], I.get(post["project"], {})
    alias = p["alias"]
    stem = post_path[:-len(".post.json")]
    calls, denied, kinds, final, failed, models, starts = [], [], collections.Counter(), None, False, collections.Counter(), {}
    shell_ran, web_ran, outside, no_folder = [], [], [], 0
    for line in open(stem + ".jsonl", errors="replace"):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        t, x = d.get("type"), d.get("data") or {}
        if t == "assistant.message":
            if x.get("model"):
                models[x["model"]] += 1
            if (x.get("content") or "").strip() and not x.get("parentToolCallId"):
                final = x["content"]
        elif t == "session.error":
            failed = True
        elif t == "tool.execution_start":
            starts[x.get("toolCallId")] = x
        elif t == "tool.execution_complete":
            s = starts.get(x.get("toolCallId")) or {}
            name, a = s.get("toolName") or x.get("toolName") or "", s.get("arguments")
            ok = bool(x.get("success"))
            kinds[name] += 1
            text = json.dumps(x.get("result") or x.get("error") or {}, ensure_ascii=False)
            if not ok and re.search(r"(?i)permission denied|denied|not allowed", text):
                denied.append(name)
            if name in SHELL and ok:
                shell_ran.append(str(a)[:100])
            if name in WEB and ok:
                web_ran.append(str(a)[:100])
            if name == "create" and "Parent directory does not exist" in text:
                no_folder += 1
            if ok and not s.get("mcpServerName"):
                for path in ABS.findall(json.dumps(a, ensure_ascii=False) if a is not None else ""):
                    if not path.replace("/private/tmp", "/tmp").startswith(post["dir"].replace("/private/tmp", "/tmp")):
                        outside.append(path[:120])
            if s.get("mcpServerName") == alias:
                content = (x.get("result") or {}).get("content") or text
                calls.append({"tool": s.get("mcpToolName") or name, "server": True, "sub": bool(s.get("parentToolCallId")), "input": a,
                              "error": (not ok) or str(content).startswith("Invalid arguments"), "result": str(content)[:120]})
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
    usage = json.load(open(stem + ".usage.json")) if os.path.exists(stem + ".usage.json") else {}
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
        "final": final, "is_error": failed, "model": dict(models), "credits": round((usage.get("totalNanoAiu") or 0) / 1e9, 4),
        "premium": usage.get("totalPremiumRequestCost"), "tokens": usage.get("tokenDetails"), "other_items": dict(kinds),
        "shell_ran": shell_ran, "web_ran": web_ran, "outside": outside, "extra_servers": post.get("extra_servers"), "allowlist_unknown": post.get("allowlist_unknown"), "no_folder": no_folder, "exit": post["exit"]}, ensure_ascii=False) + "\n")
