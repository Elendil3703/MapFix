"""Paper Section 3, Step 4 (tool extraction), part 1: list every stable release of the selected package servers, and of
the packages that stand in for the selected remote servers (server_list.json
"package").

Stable means a plain x.y.z version (a leading v is allowed for git and Docker
tags); pre-releases, nightlies and floating tags such as 1.4 are left out.

Writes versions.json (published as dataset/releases.json): {server: [{"version", "published"[, "install", "margin_hours"]}],
oldest first}; the optional keys mark the "as of" points described at TIMELINE_DEPS.

Usage: python3 versions.py DATA_DIR [SERVER ...]
  SERVER  only list these servers and keep the other entries of versions.json
"""
import json, os, re, subprocess, sys, urllib.request

data = sys.argv[1]
SEMVER = re.compile(r"^v?\d+\.\d+\.\d+$")


def get_json(url):
    with urllib.request.urlopen(url, timeout=30) as f:
        return json.load(f)


def npm(name):
    r = subprocess.run(["npm", "view", name, "time", "--json"], capture_output=True, text=True, check=True)
    times = json.loads(r.stdout)
    return [(v, t) for v, t in times.items() if SEMVER.match(v)]


def pypi(name):
    d = get_json(f"https://pypi.org/pypi/{name}/json")
    return [(v, min(x["upload_time_iso_8601"] for x in files))
            for v, files in d["releases"].items() if SEMVER.match(v) and files]


def github_releases(repo):
    r = subprocess.run(["gh", "api", "--paginate", f"repos/{repo}/releases", "--jq",
                        '.[] | select(.prerelease==false and .draft==false) | .tag_name + " " + .published_at'],
                       capture_output=True, text=True, check=True)
    out = [line.split() for line in r.stdout.splitlines()]
    if out:
        return [(v, t) for v, t in out if SEMVER.match(v)]
    # repositories that tag without publishing releases: date each tag by its commit
    r = subprocess.run(["gh", "api", "--paginate", f"repos/{repo}/tags", "--jq", ".[] | .name + \" \" + .commit.sha"],
                       capture_output=True, text=True, check=True)
    res = []
    for name, sha in (line.split() for line in r.stdout.splitlines()):
        if SEMVER.match(name):
            c = subprocess.run(["gh", "api", f"repos/{repo}/commits/{sha}", "--jq", ".commit.committer.date"],
                               capture_output=True, text=True, check=True)
            res.append((name, c.stdout.strip()))
    return res


def dockerhub(image):
    url, res = f"https://hub.docker.com/v2/repositories/{image}/tags?page_size=100", []
    while url:
        d = get_json(url)
        res += [(t["name"], t.get("tag_last_pushed") or t["last_updated"]) for t in d["results"] if SEMVER.match(t["name"])]
        url = d.get("next")
    return res


# A server that became a thin wrapper around another package (an open version range on it)
# changes its tools whenever that package releases, not only when the server itself does.
# For each release of the wrapped package after the server became a wrapper, add a point
# "as of that date": install the server version that was newest then, with dependencies as of
# that release (cutoff six minutes after it: some releases are 14 minutes apart), labelled
# <server version>+<package>-<version>.
TIMELINE_DEPS = {"pypi:blender-mcp": ("pypi", "mcp-for-blender", "2.0.0")}  # wrapper since 2.0.0
sel = json.load(open(os.path.join(data, "server_list.json")))
servers = [x["server"] for x in sel["local"]]
servers += [x["package"] for x in sel["remote"] if x["package"] not in servers]
only = set(sys.argv[2:])
out = json.load(open(os.path.join(data, "versions.json"))) if only else {}
for sid in servers:
    if only and sid not in only:
        continue
    kind, name = sid.split(":", 1)
    if kind == "npm":
        vs = npm(name)
    elif kind == "pypi":
        vs = pypi(name)
    elif kind == "git":
        vs = github_releases(re.sub(r"^https://github\.com/", "", name))
    elif name.startswith("ghcr.io/"):
        vs = github_releases(name.removeprefix("ghcr.io/"))
    else:
        vs = dockerhub(name)
    vs.sort(key=lambda x: x[1])
    out[sid] = [{"version": v, "published": t[:19]} for v, t in vs]
    if sid in TIMELINE_DEPS:
        dkind, dname, since = TIMELINE_DEPS[sid]
        start = next(t for v, t in vs if v == since)
        for dv, dt in sorted(pypi(dname) if dkind == "pypi" else npm(dname), key=lambda x: x[1]):
            if dt <= start:
                continue
            current = max((x for x in vs if x[1] <= dt), key=lambda x: x[1])[0]
            out[sid].append({"version": f"{current}+{dname}-{dv}", "install": current,
                                     "published": dt[:19], "margin_hours": 0.1})
        out[sid].sort(key=lambda x: x["published"])
    print(f"{sid}: {len(vs)}", flush=True)

json.dump(out, open(os.path.join(data, "versions.json"), "w"), indent=1)
print("total", sum(len(v) for v in out.values()))
