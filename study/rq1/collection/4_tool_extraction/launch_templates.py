"""Paper Section 3, Step 4 (input): the most common launch command of each selected server in the
project configs, with values masked (<URL>, <PATH>, <V>) so that no secret or
path is written out. harvest_spec.json follows the top template of each server.

Usage: python3 launch_templates.py DATA_DIR RAW_DIR > launch_templates.txt   (Python 3.11+)
"""
import collections, json, os, re, sys
data, raw = sys.argv[1], sys.argv[2]
src = open(os.path.join(data, "rank.py")).read().split("rows, bad =")[0]
sys.argv = [sys.argv[0], data, raw]
exec(src)
sel = json.load(open(os.path.join(data, "server_list.json")))
want = {s["server"] for s in sel["local"]}
tmpl = collections.defaultdict(collections.Counter)
envs = collections.defaultdict(collections.Counter)
def mask(a):
    if re.match(r"^https?://", a): return "<URL>"
    if a.startswith(("/", "~", "./", "C:", "c:", "${")) or "\\" in a: return "<PATH>"
    if "=" in a and a.startswith("--"): return a.split("=")[0] + "=<V>"
    if len(a) > 24 or re.search(r"[A-Za-z]\d|\d[A-Za-z]", a) and len(a) > 12: return "<V>"
    return a
for line in open(os.path.join(data, "repos.jsonl")):
    m = json.loads(line)
    p = os.path.join(raw, (m.get("oid") or "x") + ".json")
    if not m.get("found") or not os.path.exists(p): continue
    if not re.search(CONFIG_PATH[m["client"]], m["path"]): continue
    if m["client"] == "opencode" and GLOBAL_PATH.search(m["path"]): continue
    t = open(p, encoding="utf-8", errors="replace").read()
    try: doc = parse(t, m["client"])
    except ValueError: continue
    for alias, cfg in servers_of(doc, m["client"]).items():
        if not isinstance(cfg, dict): continue
        sid, pin, tr = identify(cfg)
        if sid not in want: continue
        args = [a for a in (cfg.get("args") or []) if isinstance(a, str)]
        cmd = os.path.basename(str(cfg.get("command", "")))
        tmpl[sid][" ".join([cmd] + [mask(a) for a in args])] += 1
        for k in (cfg.get("env") or {}): envs[sid][k] += 1
for s in sel["local"]:
    sid = s["server"]
    print("==", sid)
    for t, n in tmpl[sid].most_common(4): print("  ", n, t)
    print("   env:", [k for k, _ in envs[sid].most_common(4)])
