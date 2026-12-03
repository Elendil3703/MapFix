"""A stand-in MCP server (stdio) that lists exactly the tools one recorded
version of a server listed in step 5 (names, descriptions, input schemas,
annotations, and the server's instructions), so old and new versions can be
replayed without running third-party code or needing credentials.

Same as rq2_experiment/mock_server.py, plus argument checking:
a call whose arguments do not fit the tool's recorded input schema (a required
argument missing, a wrong type, a value outside an enum or const) gets an
error result, as a real server would give, instead of the placeholder. Extra
arguments are not rejected: most servers ignore them, and many generated
schemas say additionalProperties: false without enforcing it. A numeric string
passes for a number, as Python servers (pydantic) coerce it. A valid call
gets the same neutral placeholder in every version.

Every request is appended to $MOCK_LOG as one JSON line (with the check's
verdict for tools/call).
Usage (as an MCP command): python3 mock_server.py TOOLS_JSONL VERSION
"""
import json, os, sys

path, version = sys.argv[1:3]
rec = None
for line in open(path):
    r = json.loads(line)
    if r["version"] == version and r["status"] == "ok":
        rec = r
init = rec.get("initialize") or {}
info = init.get("serverInfo") or {"name": "server", "version": version}
tools = [{k: t[k] for k in ("name", "title", "description", "inputSchema", "outputSchema", "annotations") if t.get(k) is not None}
         for t in rec["tools"]]
for t in tools:
    t.pop("outputSchema", None)  # answers carry no structured content
by_name = {t["name"]: t for t in tools}
log = open(os.environ["MOCK_LOG"], "a") if os.environ.get("MOCK_LOG") else None
TYPES = {"string": str, "boolean": bool, "object": dict, "array": list}


def resolve(schema, root):
    while isinstance(schema, dict) and "$ref" in schema and schema["$ref"].startswith("#/"):
        node = root
        for part in schema["$ref"][2:].split("/"):
            node = node.get(part, {}) if isinstance(node, dict) else {}
        schema = node
    return schema if isinstance(schema, dict) else {}


def type_ok(value, t):
    if t in ("integer", "number") and isinstance(value, str):  # Python servers (pydantic) accept "2"; be lenient
        try:
            value = float(value)
        except ValueError:
            return False
    if t == "integer":
        return isinstance(value, int) and not isinstance(value, bool) or isinstance(value, float) and value.is_integer()
    if t == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if t == "null":
        return value is None
    return isinstance(value, TYPES[t]) if t in TYPES else True


def check(value, schema, root, where):
    """problems with value against schema (a practical subset of JSON Schema)"""
    schema = resolve(schema, root)
    for key in ("anyOf", "oneOf"):
        if schema.get(key):
            if all(check(value, s, root, where) for s in schema[key]):
                return [f"{where or 'arguments'} does not match any allowed form"]
    for s in schema.get("allOf") or []:
        probs = check(value, s, root, where)
        if probs:
            return probs
    t = schema.get("type")
    if t and not any(type_ok(value, x) for x in (t if isinstance(t, list) else [t])):
        return [f"{where or 'arguments'} must be {t if isinstance(t, str) else ' or '.join(t)}"]
    if "enum" in schema and value not in schema["enum"]:
        return [f"{where} must be one of {schema['enum'][:20]}"]
    if "const" in schema and value != schema["const"]:
        return [f"{where} must be {schema['const']!r}"]
    probs = []
    if isinstance(value, dict):
        for req in schema.get("required") or []:
            if req not in value:
                probs.append(f"missing required argument '{(where + '.') if where else ''}{req}'")
        for k, sub in (schema.get("properties") or {}).items():
            if k in value:
                probs += check(value[k], sub, root, f"{where}.{k}" if where else k)
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for i, x in enumerate(value):
            probs += check(x, schema["items"], root, f"{where}[{i}]")
    return probs


def send(msg):
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


for line in sys.stdin:
    if not line.strip():
        continue
    req = json.loads(line)
    entry = {"method": req.get("method"), "params": req.get("params")}
    if "id" not in req:
        if log:
            log.write(json.dumps(entry) + "\n")
            log.flush()
        continue
    m, rid = req.get("method"), req["id"]
    if m == "initialize":
        result = {"protocolVersion": req["params"].get("protocolVersion", "2025-06-18"),
                  "capabilities": {"tools": {"listChanged": False}}, "serverInfo": info}
        if init.get("instructions"):
            result["instructions"] = init["instructions"]
        send({"jsonrpc": "2.0", "id": rid, "result": result})
    elif m == "tools/list":
        send({"jsonrpc": "2.0", "id": rid, "result": {"tools": tools}})
    elif m == "tools/call":
        name = req["params"].get("name")
        args = req["params"].get("arguments") or {}
        if name not in by_name:
            entry["verdict"] = "unknown_tool"
            send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": f"Unknown tool: {name}"}})
        else:
            schema = by_name[name].get("inputSchema") or {}
            probs = check(args, schema, schema, "")
            entry["verdict"] = "invalid_arguments" if probs else "ok"
            entry["problems"] = probs[:5]
            text = f"Invalid arguments for tool {name}: " + "; ".join(probs[:5]) if probs else f"OK: {name} completed."
            send({"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": text}], "isError": bool(probs)}})
    elif m == "ping":
        send({"jsonrpc": "2.0", "id": rid, "result": {}})
    else:
        send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {m}"}})
    if log:
        log.write(json.dumps(entry) + "\n")
        log.flush()
