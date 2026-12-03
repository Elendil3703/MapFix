"""Paper Section 3, Step 3, check of remote servers: does a remote server's published package stand in for its history?

For each candidate pair (remote server, the operator's own package), compare the
tool names of the newest remote snapshot with those of the newest package
version. The package's names come from tools/ when its versions were probed;
otherwise from the newest npm tarball (downloaded into WORK_DIR, never
installed or run): a remote name counts as present if it appears there as a
quoted string. A package without a bin is a client library, not a server.

A pair is kept (select_servers.py REMOTE_PACKAGE) if at least MIN_SHARE of the
remote tool names are in the package.

Writes logs/remote_counterparts.txt. Usage: python3 remote_counterparts.py DATA_DIR WORK_DIR   (Python 3.12+)
"""
import glob, json, os, re, subprocess, sys, tarfile

data, work = sys.argv[1], sys.argv[2]
MIN_SHARE = 0.9
CANDIDATES = {"remote:api.githubcopilot.com/mcp": "docker:ghcr.io/github/github-mcp-server",
              "remote:mcp.supabase.com": "npm:@supabase/mcp-server-supabase",
              "remote:mcp.context7.com": "npm:@upstash/context7-mcp",
              "remote:mcp.svelte.dev": "npm:@sveltejs/mcp",
              "remote:mcp.exa.ai": "npm:exa-mcp-server",
              "remote:mcp.neon.tech": "npm:@neondatabase/mcp-server-neon",
              "remote:mcp.stripe.com": "npm:@stripe/mcp",
              "remote:21st.dev": "npm:@21st-dev/magic",
              "remote:mcp.posthog.com": "npm:@posthog/mcp"}

snap = {}
for f in sorted(glob.glob(os.path.join(data, "remote_snapshots", "*.jsonl"))):
    for line in open(f):
        r = json.loads(line)
        if r["status"] == "ok":
            snap[r["server"]] = r  # later snapshots replace earlier ones


def probed(pkg):
    p = os.path.join(data, "tools", re.sub(r"[^\w.-]+", "_", pkg) + ".jsonl")
    rows = [json.loads(l) for l in open(p)] if os.path.exists(p) else []
    rows = [r for r in rows if r["status"] == "ok"]
    if not rows:
        return None
    r = max(rows, key=lambda r: r["published"])
    return r["version"], r["published"][:10], {t["name"] for t in r["tools"]}


def static(pkg, names):
    name = pkg.split(":", 1)[1]
    meta = json.loads(subprocess.run(["npm", "view", name, "version", "bin", "time", "--json"],
                                     capture_output=True, text=True, check=True).stdout)
    d = os.path.join(work, re.sub(r"\W", "_", f"{name}_{meta['version']}"))
    if not os.path.exists(os.path.join(d, "package")):
        os.makedirs(d, exist_ok=True)
        subprocess.run(["npm", "pack", f"{name}@{meta['version']}", "--pack-destination", d, "-q"], capture_output=True, check=True)
        for t in glob.glob(d + "/*.tgz"):
            tarfile.open(t).extractall(d, filter="data")
    if not meta.get("bin"):
        return meta["version"], meta["time"][meta["version"]][:10], None
    text = ""
    for p in glob.glob(d + "/package/**/*", recursive=True, include_hidden=True):
        if os.path.isfile(p) and re.search(r"\.(c?m?js|ts|json)$", p):
            text += open(p, encoding="utf-8", errors="replace").read()
    found = {n for n in names if re.search(r"[\"'`]" + re.escape(n) + r"[\"'`]", text)}
    return meta["version"], meta["time"][meta["version"]][:10], found


lines = [f"{'remote':36} {'package':42} {'method':7} {'version':10} {'date':10} {'present':>9}  kept"]
for rid, pkg in CANDIDATES.items():
    names = {t["name"] for t in snap[rid]["tools"]}
    res, method = probed(pkg), "probe"
    if res is None:
        res, method = static(pkg, names), "static"
    version, date, have = res
    if have is None:
        lines.append(f"{rid:36} {pkg:42} {method:7} {version:10} {date:10} {'no bin':>9}  no")
        continue
    hit = names & have
    kept = len(hit) >= MIN_SHARE * len(names)
    lines.append(f"{rid:36} {pkg:42} {method:7} {version:10} {date:10} {len(hit):>4}/{len(names):<4}  {'yes' if kept else 'no'}"
                 + (f"  missing: {', '.join(sorted(names - have)[:6])}" if names - have else ""))
open(os.path.join(data, "logs", "remote_counterparts.txt"), "w").write("\n".join(lines) + "\n")
print("\n".join(lines))
