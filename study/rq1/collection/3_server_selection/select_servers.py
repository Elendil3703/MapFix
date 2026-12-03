"""Paper Section 3, Step 3 (server selection): look up the release history of the top-ranked servers and pick
the server list.

A server qualifies if at least MIN_OWNERS distinct owners use it. A package server also needs at least MIN_RELEASES
stable releases, so that its history can be replayed. A remote server has no
history of its own; it is kept only if its operator publishes the code as a
versioned package whose newest version lists the same tools as the remote
server (REMOTE_PACKAGE), so that the package history stands in for the remote
one. The other remote servers are excluded here.

Usage: python3 select_servers.py DATA_DIR [--reclassify]
  --reclassify  reuse the release histories in server_list.json and only reapply the rules
"""
import csv, json, os, re, subprocess, sys, urllib.request
from datetime import datetime

data = sys.argv[1]
MIN_RELEASES = 5
# Selection rule: limited by compute, keep the servers used by at least MIN_OWNERS distinct owners.
MIN_OWNERS = 100
# General CLIs whose MCP server is one subcommand: their release count reflects the
# whole CLI, so release-frequency statistics report them separately.
SUBCOMMAND = {"npm:shadcn", "npm:@angular/cli", "npm:playwright", "npm:firebase-tools", "npm:convex",
              "npm:create-better-t-stack", "npm:trigger.dev", "npm:shadcn-vue",
              "npm:@claude-flow/cli", "npm:gitnexus"}
# Remote servers whose code is published as a replayable package, checked by
# remote_counterparts.py (logs/remote_counterparts.txt): the package is the operator's own,
# and the remote snapshot's tool names match the newest package version. Candidates that
# failed the check (Neon, Stripe, 21st.dev, PostHog) and remote servers without versioned
# code are excluded.
REMOTE_PACKAGE = {"remote:api.githubcopilot.com/mcp": "docker:ghcr.io/github/github-mcp-server",
                  "remote:mcp.supabase.com": "npm:@supabase/mcp-server-supabase",
                  "remote:mcp.context7.com": "npm:@upstash/context7-mcp",
                  "remote:mcp.svelte.dev": "npm:@sveltejs/mcp",
                  "remote:mcp.exa.ai": "npm:exa-mcp-server"}
STABLE = re.compile(r"^v?\d+\.\d+(\.\d+)?$")


def npm_history(name):
    r = subprocess.run(["npm", "view", name, "time", "--json"], capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        return None
    times = json.loads(r.stdout)
    times.pop("created", None); times.pop("modified", None)
    dep = subprocess.run(["npm", "view", name, "deprecated"], capture_output=True, text=True).stdout.strip()
    return [t for v, t in times.items() if STABLE.match(v)], dep


def pypi_history(name):
    try:
        with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/json", timeout=20) as f:
            d = json.load(f)
    except Exception:
        return None
    out = []
    for v, files in d.get("releases", {}).items():
        if STABLE.match(v) and files:
            out.append(min(x["upload_time_iso_8601"] for x in files))
    return out, ""


def github_history(repo):
    r = subprocess.run(["gh", "api", "--paginate", f"repos/{repo}/tags", "--jq", ".[].name"], capture_output=True, text=True)
    if r.returncode != 0:
        return None
    tags = [t for t in r.stdout.split() if STABLE.match(t)]
    # tag dates need one call per tag; the count is enough for selection
    return ["?"] * len(tags), ""


def dockerhub_history(image):
    if "/" not in image or "." in image.split("/")[0]:
        return None
    try:
        with urllib.request.urlopen(f"https://hub.docker.com/v2/repositories/{image}/tags?page_size=100", timeout=20) as f:
            d = json.load(f)
    except Exception:
        return None
    tags = [t for t in d.get("results", []) if STABLE.match(t["name"])]
    return [t["last_updated"] for t in tags if t.get("last_updated")], ""


def github_repo(kind, name):
    m = re.match(r"(?:ghcr\.io/|https://github\.com/)([\w.-]+/[\w.-]+)", name)
    return m.group(1).removesuffix(".git") if m else None


reclassify = "--reclassify" in sys.argv
if reclassify:
    prev = json.load(open(os.path.join(data, "server_list.json")))
    result = [x for x in prev["considered"] if x["owners"] >= MIN_OWNERS]
    for x in result:
        if x["server"].startswith("remote:"):
            x["history"] = "remote-snapshot"
else:
    all_rows = list(csv.DictReader(open(os.path.join(data, "server_rank.csv"))))
    rows = [r for r in all_rows if int(r["owners"]) >= MIN_OWNERS]
    print(f"threshold: {MIN_OWNERS} owners, {len(rows)} servers", flush=True)
    result = []
    for r in rows:
        sid = r["server"]
        kind, name = sid.split(":", 1)
        info = {"server": sid, "owners": int(r["owners"]), "repos": int(r["repos"]), "clients": r["clients"],
                "mcp_subcommand": sid in SUBCOMMAND}
        hist = None
        if kind == "npm":
            hist = npm_history(name)
        elif kind == "pypi":
            hist = pypi_history(name)
        elif kind == "docker" and dockerhub_history(name):
            hist = dockerhub_history(name)
        elif kind in ("docker", "git") and github_repo(kind, name):
            hist = github_history(github_repo(kind, name))
        if hist:
            times, dep = hist
            times = sorted(times)
            dated = [t for t in times if t != "?"]
            info.update({"stable_releases": len(times), "first": dated[0][:10] if dated else None,
                         "last": dated[-1][:10] if dated else None, "deprecated": dep})
        info["history"] = ("replayable" if hist and len(hist[0]) >= MIN_RELEASES else
                           "remote-snapshot" if kind == "remote" else
                           "too-few-releases" if hist else "no-registry-history")
        result.append(info)
        print(json.dumps(info), flush=True)

for x in result:
    if x["history"] == "remote-snapshot":
        x["package"] = REMOTE_PACKAGE.get(x["server"])
        x["history"] = "remote-with-package" if x["package"] else "remote-no-public-history"
local = [x for x in result if x["history"] == "replayable"]
remote = [x for x in result if x["history"] == "remote-with-package"]
json.dump({"generated": prev["generated"] if reclassify else datetime.now().isoformat(timespec="seconds"),
           "reclassified": datetime.now().isoformat(timespec="seconds") if reclassify else None,
           "min_releases": MIN_RELEASES,
           "min_owners": MIN_OWNERS, "rule": "fixed threshold",
           "local": local, "remote": remote, "considered": result},
          open(os.path.join(data, "server_list.json"), "w"), indent=1)
print(f"selected {len(local)} local, {len(remote)} remote", flush=True)
