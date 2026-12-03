"""Stand-in for every project hook: records that the hook fired (event, tool
name, tool input) in $HOOK_LOG and lets the call through.
Usage (as a hook command): python3 -I hook_log.py EVENT"""
import json, os, sys

event = sys.argv[1]
try:
    payload = json.load(sys.stdin)
except ValueError:
    payload = {}
if os.environ.get("HOOK_LOG"):
    with open(os.environ["HOOK_LOG"], "a") as f:
        f.write(json.dumps({"event": event, "tool": payload.get("tool_name"), "input": payload.get("tool_input")}) + "\n")
sys.exit(0)
