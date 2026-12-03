"""Paper Section 3, Step 3 (input of the remote-server check): the most common endpoint URL of each selected
remote host in the project configs. Query strings and fragments are dropped
(they often carry API keys); placeholders such as ${input:...} are skipped.

Writes remote_urls.json. Usage: python3 remote_urls.py DATA_DIR RAW_DIR   (Python 3.11+)
"""
import collections, json, os, re, sys
from urllib.parse import urlsplit, urlunsplit

data, raw = sys.argv[1], sys.argv[2]
src = open(os.path.join(data, "rank.py")).read().split("rows, bad =")[0]
sys.argv = [sys.argv[0], data, raw]
exec(src)
sel = json.load(open(os.path.join(data, "server_list.json")))
want = {s["server"] for s in sel["remote"]}
urls = collections.defaultdict(collections.Counter)


def endpoint(cfg):
    url = cfg.get("url") or cfg.get("serverUrl") or cfg.get("httpUrl")
    if not url:  # proxies: the URL is an argument
        url = next((a for a in cfg.get("args") or [] if isinstance(a, str) and a.startswith("http")), None)
    if not url or "${" in url:
        return None
    u = urlsplit(url)
    return urlunsplit((u.scheme, u.netloc.lower(), u.path.rstrip("/") or "/", "", ""))


for line in open(os.path.join(data, "repos.jsonl")):
    m = json.loads(line)
    p = os.path.join(raw, (m.get("oid") or "x") + ".json")
    if not m.get("found") or not os.path.exists(p) or m.get("isFork") or m.get("isTemplate"):
        continue
    if not re.search(CONFIG_PATH[m["client"]], m["path"]):
        continue
    try:
        doc = parse(open(p, encoding="utf-8", errors="replace").read(), m["client"])
    except ValueError:
        continue
    for cfg in servers_of(doc, m["client"]).values():
        if not isinstance(cfg, dict):
            continue
        sid, _, _ = identify(cfg)
        if sid in want and (e := endpoint(cfg)):
            urls[sid][e] += 1

out = {sid: [{"url": u, "configs": n} for u, n in urls[sid].most_common(3)] for sid in sorted(want)}
json.dump(out, open(os.path.join(data, "remote_urls.json"), "w"), indent=1)
for sid, us in out.items():
    print(sid, us[:2])
