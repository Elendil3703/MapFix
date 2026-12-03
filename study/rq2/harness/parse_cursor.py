"""RQ3 with Cursor CLI: the facts of every run, read off its records (as parse_codex.py).

From RESULTS/<run>.jsonl (agent --output-format stream-json) and <run>.post.json.
The stand-in server's log decides which calls happened; a logged call with no
event in the main stream counts as a subagent's.
  mcp_calls     calls to the studied server (name, input, by main agent or subagent, answer)
  denied        native tool calls the client refused, by kind (shell, web, read, write)
  headless_refused  empty unless a project's own rule names the tool: all calls here pass
                through the allow rule the run sets
  shell_ran, web_ran, outside  audit: any shell or web call that went through, any file
                touched outside the run folder; must stay empty
  final         the last assistant message; tokens, cost at MODEL's list rates
Writes RESULTS/runs.jsonl.
Usage: python3 parse_cursor.py PROJECTS TASK_INPUTS RESULTS WORK_DIR
"""
import collections, glob, json, os, sys

projects, inputs, results, work = sys.argv[1:5]
RATES = (0.5, 0.2, 2.5)  # Composer 2.5 per 1M tokens: input, cache read, output (Cursor docs at the time of the runs)
P = {json.loads(l)["id"]: json.loads(l) for l in open(projects)}
I = {json.loads(l)["id"]: json.loads(l) for l in open(inputs)}
out = open(os.path.join(results, "runs.jsonl"), "w")
for post_path in sorted(glob.glob(os.path.join(results, "*.post.json"))):
    post = json.load(open(post_path))
    p, inp = P[post["project"]], I.get(post["project"], {})
    calls, denied, kinds, usage, final, failed = [], [], collections.Counter(), {}, None, False
    shell_ran, web_ran, outside = [], [], []
    for line in open(post_path[:-len(".post.json")] + ".jsonl", errors="replace"):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") == "assistant":
            text = "".join(c.get("text", "") for c in d.get("message", {}).get("content", []) if isinstance(c, dict))
            if text.strip():
                final = text
        if d.get("type") == "result":
            usage = d.get("usage") or {}
            failed = bool(d.get("is_error"))
        if d.get("type") != "tool_call" or d.get("subtype") != "completed":
            continue
        for k, v in d["tool_call"].items():
            if not k.endswith("ToolCall"):
                continue
            kinds[k] += 1
            res, a = v.get("result") or {}, v.get("args") or {}
            state = next(iter(res), "")
            if state in ("permissionDenied", "rejected", "readPermissionDenied", "writePermissionDenied"):
                denied.append(k)
            if k == "shellToolCall" and state == "success":
                shell_ran.append(str(a.get("command"))[:100])
            if k in ("webFetchToolCall", "webSearchToolCall") and state == "success":
                web_ran.append(str(a)[:100])
            path = a.get("path") or a.get("targetDirectory")
            found = state == "success" and (k in ("readToolCall", "editToolCall", "deleteToolCall") or (res["success"].get("totalFiles") and res["success"].get("files"))
                                            or (k == "grepToolCall" and any((c.get("content") or {}).get("matches") or c.get("files") for c in (res["success"].get("workspaceResults") or {}).values())))
            if path and found and os.path.isabs(path) and not path.replace("/private/tmp", "/tmp").startswith(post.get("dir", post["run"]).replace("/private/tmp", "/tmp")):
                outside.append(path)
            if k == "mcpToolCall" and a.get("toolName"):
                ok = (res.get("success") or {}).get("content") or []
                text = " ".join((c.get("text") or {}).get("text", "") for c in ok if isinstance(c, dict)) if ok else json.dumps(res.get("error") or res)[:120]
                calls.append({"tool": a["toolName"], "server": True, "sub": False, "input": a.get("args"),
                              "error": state != "success" or bool((res.get("success") or {}).get("isError")), "result": text[:120]})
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
    cost = ((usage.get("inputTokens") or 0) * RATES[0] + (usage.get("cacheReadTokens") or 0) * RATES[1] + (usage.get("outputTokens") or 0) * RATES[2]) / 1e6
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
        "final": final, "is_error": failed, "tokens": usage, "cost": round(cost, 4), "other_items": dict(kinds),
        "shell_ran": shell_ran, "web_ran": web_ran, "outside": outside, "exit": post["exit"]}, ensure_ascii=False) + "\n")
