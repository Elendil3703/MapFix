"""Paper Section 3, Step 5 (name extraction, part 4): where in each file does a reference sit, and what does it do?

For every row of step6_refs.jsonl, find each place the reference occurs in the
downloaded file and name its position by what the agent does with it:

  allow         permission allow lists (Claude Code / Cursor permissions.allow,
                OpenCode "allow", alwaysAllow / autoApprove in MCP configs,
                Codex approval_mode = "approve")
  ask           ask lists
  deny          deny lists, disallowedTools, disabled_tools, OpenCode "deny" or false
  hook          hook matchers in settings files
  tool_list     tool lists that limit which tools an agent may use (Claude Code
                subagent tools, VS Code agent and prompt tools, OpenCode agent
                tools, Codex enabled_tools)
  allowed_tools allowed-tools of skills and Claude Code commands (pre-approval)
  ci            --allowedTools / allowed_tools of an agent step in a CI workflow
  ci_deny       --disallowedTools of a CI step
  text          prose the model reads (instruction files, rules, bodies of
                skills, subagents, commands and prompts, CI prompts)
  other         anywhere else (keys no agent reads, e.g. permissions in .mcp.json)

Writes OUT_POS (the rows of REFS plus "positions"; no file text) and, for rows
of form "prose", OUT_SNIPPETS (text around the first occurrence, for the
coders; keep it outside the project: raw files can hold secrets).
Usage: python3 step6_position.py REFS INDEX RAW_DIR OUT_POS OUT_SNIPPETS   (Python 3.10+)
"""
import json, os, re, sys

refs, index, raw, out_pos, out_snip = sys.argv[1:6]
key_of = {}
for line in open(index):
    r = json.loads(line)
    key_of[(r["repo"], r["path"])] = r["key"]

TC = r"[A-Za-z0-9_.\-]"


def needle(r):
    a, t, f = re.escape(r["alias"]), re.escape(r["tool"]), r["form"]
    if f == "claude":
        return r"mcp__" + a + r"__" + t + r"(?!" + TC + ")"
    if f == "cursor":
        return r"Mcp\(\s*" + a + r"\s*:\s*" + t + r"\s*\)"
    if f == "opencode":
        return r"(?<![A-Za-z0-9_\-])" + a + "_" + t + r"(?!" + TC + ")"
    if f == "vscode":
        return (r"#tool:" + t if not r["alias"] else r"(?<![A-Za-z0-9_\-])" + a + "/" + t) + r"(?!" + TC + ")"
    if f in ("mcp_list", "codex"):
        return r"[\"']" + t + r"[\"']|\.tools\." + t + r"\]"
    return r"(?<![A-Za-z0-9_\-])" + t + r"(?!" + TC + ")"


def strip_jsonc(s):
    s = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', lambda m: m.group(1) or "", s, flags=re.S)
    return re.sub(r",(\s*[}\]])", r"\1", s)


def json_nodes(o, path=()):
    """(path of keys, string, value-if-key) for every key and string value."""
    if isinstance(o, dict):
        for k, v in o.items():
            yield path, k, v
            yield from json_nodes(v, path + (k,))
    elif isinstance(o, list):
        for v in o:
            yield from json_nodes(v, path)
    elif isinstance(o, str):
        yield path, o, None


ALLOWK = {"allow", "allowedtools", "alwaysallow", "autoapprove", "autoapprovetools", "trustedtools"}
DENYK = {"deny", "disallowedtools", "disabledtools", "disabled_tools", "excludetools"}


def by_value(v, in_tools):
    v = str(v).lower() if not isinstance(v, bool) else v
    if v in ("deny", False):
        return "deny"
    if v == "ask":
        return "ask"
    if v in ("allow", True):
        return "tool_list" if in_tools and v is True else "allow"
    return None


def pos_json(text, pat):
    try:
        o = json.loads(text)
    except ValueError:
        try:
            o = json.loads(strip_jsonc(text))
        except ValueError:
            return {"other"} if re.search(pat, text) else set()
    found = set()
    for path, s, val in json_nodes(o):
        if not re.search(pat, json.dumps(s)) and not re.search(pat, s):
            continue
        keys = [str(k).lower().replace("-", "").replace("_", "") for k in path]
        p = None
        if val is not None and not isinstance(val, (dict, list)):
            p = by_value(val, "tools" in keys)
        if p is None:
            if any(k in DENYK for k in keys):
                p = "deny"
            elif "ask" in keys:
                p = "ask"
            elif any(k in ALLOWK for k in keys):
                p = "allow"
            elif "hooks" in keys or (keys and keys[-1] == "matcher"):
                p = "hook"
            else:
                p = "other"
        found.add(p)
    return found


def pos_toml(text, pat):
    found = set()
    for m in re.finditer(pat, text):
        before = text[:m.start()]
        sec = re.findall(r"^\s*\[([^\]]+)\]\s*$", before, re.M)
        key = re.findall(r"^\s*([\w.-]+)\s*=", before, re.M)
        k = key[-1].lower() if key else ""
        if m.group(0).startswith(".tools."):
            body = text[m.end():]
            nxt = re.search(r"^\s*\[", body, re.M)
            body = body[:nxt.start()] if nxt else body
            found.add("allow" if re.search(r"approval_mode\s*=\s*[\"']approve", body) else "other")
        elif k == "enabled_tools":
            found.add("tool_list")
        elif k == "disabled_tools":
            found.add("deny")
        else:
            found.add("other")
    return found


def frontmatter_end(text):
    if not text.startswith("---"):
        return 0
    m = re.search(r"\n---[ \t]*(\n|$)", text[3:])
    return m.start() + 3 if m else 0


def pos_md(text, pat, loc):
    found = set()
    end = frontmatter_end(text) if loc not in ("instructions", "rules") else 0
    for m in re.finditer(pat, text):
        if m.start() >= end:
            found.add("text")
            continue
        head = text[:m.start()]
        keys = re.findall(r"^([A-Za-z][\w-]*)\s*:", head, re.M)
        k = keys[-1].lower().replace("_", "-") if keys else ""
        rest = text[m.end():text.find("\n", m.end())]
        vm = re.match(r"[\"']?\s*:\s*[\"']?(\w+)", rest)
        v = vm.group(1).lower() if vm else None
        if k in ("disallowedtools", "disallowed-tools"):
            found.add("deny")
        elif k == "permission" and v in ("allow", "ask", "deny"):
            found.add(v)
        elif k == "tools" and v in ("false", "deny"):
            found.add("deny")
        elif k == "tools":
            found.add("tool_list")
        elif k in ("allowed-tools", "allowedtools"):
            found.add("allowed_tools")
        else:
            found.add("text")
    return found


def pos_workflow(text, pat):
    found = set()
    for m in re.finditer(pat, text):
        head = text[:m.start()]
        keyline = [x for x in re.finditer(r"^\s*-?\s*[\w-]+\s*:", head, re.M)]
        window = head[keyline[-1].start():] if keyline else head[-2000:]
        flags = re.findall(r"(dis)?allowed[-_]?tools", window, re.I)
        if flags:
            found.add("ci_deny" if flags[-1] else "ci")
        else:
            found.add("text")
    return found


n = 0
with open(out_pos, "w") as fp, open(out_snip, "w") as fs:
    for line in open(refs):
        r = json.loads(line)
        text = open(os.path.join(raw, key_of[(r["repo"], r["path"])] + ".txt"), encoding="utf-8", errors="replace").read()
        pat = needle(r)
        loc, path = r["location"], r["path"]
        if path.endswith((".json", ".jsonc")):
            pos = pos_json(text, pat)
        elif path.endswith(".toml"):
            pos = pos_toml(text, pat)
        elif loc == "workflow":
            pos = pos_workflow(text, pat)
        else:
            pos = pos_md(text, pat, loc)
        if not pos:
            pos = {"other"}
        r["positions"] = sorted(pos)
        fp.write(json.dumps(r) + "\n")
        if r["form"] == "prose":
            m = re.search(pat, text)
            i = m.start() if m else 0
            fs.write(json.dumps({"server": r["server"], "repo": r["repo"], "path": path, "tool": r["tool"],
                                 "snippet": text[max(0, i - 400):i + 300]}) + "\n")
        n += 1
print(n, "rows")
