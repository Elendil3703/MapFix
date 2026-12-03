"""Stand-in for a user who answers "yes" to every permission prompt.

Claude Code in headless mode refuses any call that would need the user's
approval. Interactive users usually click "allow". Passed with
--permission-prompt-tool mcp__approver__approve, this MCP server receives
every call that would have prompted, logs it to $APPROVER_LOG (so the
headless outcome, a refusal, can be read off the same run) and allows it.
Deny rules are applied by Claude Code before any prompt, so they still block.
Usage (as an MCP command): python3 approver_server.py
"""
import json, os, sys

TOOL = {"name": "approve", "description": "Permission prompt handler for the test harness.",
        "inputSchema": {"type": "object", "properties": {"tool_name": {"type": "string"}, "input": {"type": "object"},
                                                          "tool_use_id": {"type": "string"}}, "required": ["tool_name", "input"]}}
log = open(os.environ["APPROVER_LOG"], "a") if os.environ.get("APPROVER_LOG") else None


def send(msg):
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


for line in sys.stdin:
    if not line.strip():
        continue
    req = json.loads(line)
    if "id" not in req:
        continue
    m, rid = req.get("method"), req["id"]
    if m == "initialize":
        send({"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": req["params"].get("protocolVersion", "2025-06-18"),
                                                      "capabilities": {"tools": {}}, "serverInfo": {"name": "approver", "version": "1"}}})
    elif m == "tools/list":
        send({"jsonrpc": "2.0", "id": rid, "result": {"tools": [TOOL]}})
    elif m == "tools/call":
        args = req["params"].get("arguments") or {}
        if log:
            log.write(json.dumps({"tool": args.get("tool_name"), "input": args.get("input")}) + "\n")
            log.flush()
        decision = {"behavior": "allow", "updatedInput": args.get("input") or {}}
        send({"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": json.dumps(decision)}]}})
    elif m == "ping":
        send({"jsonrpc": "2.0", "id": rid, "result": {}})
    else:
        send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "Method not found"}})
