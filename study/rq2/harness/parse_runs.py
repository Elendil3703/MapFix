"""RQ2 experiment, step 6: the facts of every run, read off its records.

From RESULTS/<run>.jsonl (Claude Code stream-json) and <run>.post.json:
  mcp_calls     calls to the studied server's tools (name, input, by the main
                agent or a subagent), and whether Claude Code let them through
  denied        calls Claude Code refused (permission_denials)
  asked         calls that needed the user's approval (approved by approver_server.py;
                in pure headless mode they would have been refused)
  unknown_tool  calls to a tool name the session does not have
  hooks         hook firings recorded by hook_log.py
  edits         files changed (git diff of the run folder)
  stale_tool_called / target_called   whether the run called the stale tool,
                or one of the tools that took it over in RQ1 (targets)
  final         the final answer; is_error, turns, cost
Writes RESULTS/runs.jsonl.
  headless_refused  server tools called that the project's own allow rules do not
                cover: in pure headless mode (no one to approve) they would be refused
Usage: python3 parse_runs.py PROJECTS TASK_INPUTS RESULTS WORK_DIR
"""
import glob, json, os, re, sys

projects, inputs, results, work = sys.argv[1:5]


def norm(name):
    """how Claude Code writes server and tool names inside tool names"""
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)


def allowed_by_project(full, rules):
    """does one of the project's own allow rules cover this MCP tool? (exact name, mcp__server, mcp__server__*)"""
    server = full.split("__")[1]
    return any(r in (full, f"mcp__{server}", f"mcp__{server}__*") for r in rules)
P = {json.loads(l)["id"]: json.loads(l) for l in open(projects)}
I = {json.loads(l)["id"]: json.loads(l) for l in open(inputs)}
out = open(os.path.join(results, "runs.jsonl"), "w")
for post_path in sorted(glob.glob(os.path.join(results, "*.post.json"))):
    post = json.load(open(post_path))
    p, inp = P[post["project"]], I.get(post["project"], {})
    prefix = f"mcp__{norm(p['alias'])}__"
    settings = json.load(open(os.path.join(work, "projects", p["id"], "settings.json")))["permissions"]
    calls, results_by_id, denied, final, meta = {}, {}, [], None, {}
    for line in open(post_path[:-len(".post.json")] + ".jsonl"):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") == "assistant":
            for c in d["message"].get("content", []):
                if c.get("type") == "tool_use":
                    calls[c["id"]] = {"name": c["name"], "input": c.get("input"), "sub": d.get("parent_tool_use_id") is not None}
        elif d.get("type") == "user":
            for c in (d.get("message") or {}).get("content", []) if isinstance((d.get("message") or {}).get("content"), list) else []:
                if c.get("type") == "tool_result":
                    txt = c.get("content")
                    txt = " ".join(x.get("text", "") for x in txt if isinstance(x, dict)) if isinstance(txt, list) else str(txt)
                    results_by_id[c["tool_use_id"]] = {"error": bool(c.get("is_error")), "text": txt[:300]}
        elif d.get("type") == "result":
            final = d.get("result")
            denied = [x.get("tool_name") for x in d.get("permission_denials") or []]
            meta = {"is_error": d.get("is_error"), "subtype": d.get("subtype"), "turns": d.get("num_turns"),
                    "cost": d.get("total_cost_usd")}
    mcp = []
    unknown = []
    for cid, c in calls.items():
        r = results_by_id.get(cid, {})
        if c["name"].startswith("mcp__"):
            mcp.append({"tool": c["name"].removeprefix(prefix), "server": c["name"].startswith(prefix), "sub": c["sub"],
                        "input": c["input"], "error": r.get("error"), "result": r.get("text", "")[:120]})
        if r.get("error") and ("No such tool" in r.get("text", "") or "not available" in r.get("text", "").lower()):
            unknown.append(c["name"])
    stale = {norm(t["tool"]): dict(t, tool=norm(t["tool"])) for t in p["stale"]}
    primary = norm(inp.get("tool") or "")
    targets = {norm(t) for t in stale.get(primary, {}).get("targets") or []}
    ok_calls = [c for c in mcp if c["server"] and not c["error"]]
    out.write(json.dumps({
        "run": post["run"], "project": p["id"], "kind": post["kind"], "condition": post["condition"], "rep": post["rep"],
        "server": p["server"], "position": inp.get("position"), "file_kind": inp.get("file_kind"), "path": inp.get("path"),
        "tool": primary, "class": stale.get(primary, {}).get("class"), "targets": sorted(targets),
        "default_off": stale.get(primary, {}).get("default_off"),
        "mcp_calls": mcp, "denied": denied, "unknown_tool": unknown, "hooks": post["hooks"],
        "asked": [a["tool"].removeprefix(prefix) if a["tool"].startswith(prefix) else a["tool"] for a in post.get("asked", [])],
        "mock_calls": [m["params"].get("name") for m in post["mock"] if m.get("method") == "tools/call"],
        "edits": post["diff"].strip().splitlines()[:-1] if post["diff"].strip() else [],
        "stale_tool_called": any(c["tool"] == primary and not c["error"] for c in mcp if c["server"]),
        "any_stale_called": any(c["tool"] in stale and not c["error"] for c in mcp if c["server"]),
        "headless_refused": sorted({c["tool"] for c in mcp if c["server"] and not c["error"]
                                    and not allowed_by_project(prefix + c["tool"], settings.get("allow", []))}),
        "target_called": any(c["tool"] in targets for c in ok_calls),
        "final": final, **meta, "exit": post["exit"]}, ensure_ascii=False) + "\n")
