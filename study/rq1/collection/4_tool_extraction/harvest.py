"""Paper Section 3, Step 4 (tool extraction), part 2: run probe.py on every version in versions.json and save the
tools/list of each version.

For npm, PyPI and git servers each version gets a fresh Docker volume: one
mcpharvest container installs it (with network, dependencies as of the release
date), a second container starts it with --network none. If the offline start
fails, a third container retries with network and the result is marked
network="online". Docker image servers run on the host as docker run, first
with --network none, then with network.

Versions are processed newest first. For CLIs whose MCP subcommand appeared
late (stop_after in harvest_spec.json), the walk stops after that many
consecutive versions that lack the subcommand (unknown command / no such bin), then spot-checks three older versions; if any of them
starts, the walk resumes. Results are appended to tools/<server>.jsonl (published
gzipped as dataset/tool_lists/<server>.jsonl.gz), so the
run can be stopped and resumed; a second pass retries failed versions once.

Usage: python3 harvest.py DATA_DIR [WORKERS] [SERVER ...]
With HARVEST_PILOT=1 only the newest version of each server runs (a quick trial run), into tools_pilot/;
HARVEST_OUT=DIR writes elsewhere (used for repeat runs).
Needs Docker (or Colima) and the image built from Dockerfile.harvest, tagged mcpharvest;
harvest_spec.json (same folder as the data) says how each server is started (all keys are fake).
"""
import hashlib, json, os, platform, re, subprocess, sys, threading, time, uuid

data = sys.argv[1] if len(sys.argv) > 1 else "."
TIMEOUT = 1500
specs = json.load(open(os.path.join(data, "harvest_spec.json")))
versions = json.load(open(os.path.join(data, "versions.json")))
probe = os.path.abspath(os.path.join(data, "probe.py"))


def slug(sid):
    return re.sub(r"[^\w.-]+", "_", sid)


def provenance():
    img = subprocess.run(["docker", "image", "inspect", "mcpharvest", "--format", "{{.Id}}"],
                         capture_output=True, text=True).stdout.strip()
    arch = subprocess.run(["docker", "info", "--format", "{{.Architecture}}"], capture_output=True, text=True).stdout.strip()
    return {"image": img, "probe_sha256": hashlib.sha256(open(probe, "rb").read()).hexdigest()[:16],
            "host": platform.node(), "arch": arch}


def container(sp, vol, network):
    name = "mcph-" + uuid.uuid4().hex[:10]
    # package caches are mounted only for installing: a started server must not be able to
    # fetch other packages from them (e.g. a CLI that runs npx some-server@latest)
    caches = ["-v", "mcph-npm:/root/.npm", "-v", "mcph-uv:/root/.cache/uv"] if sp["phase"] == "install" else []
    argv = ["docker", "run", "--rm", "--name", name, "--memory", "3g", "--cpus", "2", "-v", f"{vol}:/w"] + caches + \
           ["-v", f"{probe}:/probe.py:ro"] + ([] if network else ["--network", "none"]) + ["mcpharvest", json.dumps(sp)]
    return call(argv, name)


def call(argv, name=None):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        if name:
            subprocess.run(["docker", "kill", name], capture_output=True)
        return {"status": "timeout"}
    lines = [l for l in r.stdout.splitlines() if l.startswith("{")]
    if not lines:
        return {"status": "probe_error", "stderr": (r.stderr or r.stdout)[-1500:]}
    return json.loads(lines[-1])


ABSENT = re.compile(r"(?i)unknown command|no bin \S+; has|unknown arguments?|not a valid command|invalid choice|"
                    r"unknown option|help <command>|is not a \S+ command")


def absent(r):
    return int(bool(ABSENT.search(f"{r.get('error')} {r.get('stderr')} {r.get('stdout_text')}")))


def run(sid, v, override=None):
    """Install and probe one version. override replaces spec fields (used by experiments)."""
    kind, name = sid.split(":", 1)
    sp = dict(specs[sid], **(override or {}))
    sp.update(kind=kind, package=sp.get("package", name), version=v.get("install", v["version"]),
              published=v["published"])
    if "margin_hours" in v:  # "as of" points (versions.py TIMELINE_DEPS)
        sp["margin_hours"] = v["margin_hours"]
    sp.pop("stop_after", None)
    res = {"version": v["version"], "published": v["published"]}
    out = _run(sid, v, kind, sp, res)
    out["version"] = v["version"]  # the probe reports the installed version; keep the label
    if "install" in v:
        out["installed_version"] = v["install"]
    return out


def _run(sid, v, kind, sp, res):
    if kind == "docker":
        base = [a.replace("{version}", v["version"]) for a in sp["cmd"]]
        pull = subprocess.run(["docker", "pull", "-q", base[-1]], capture_output=True, text=True, timeout=TIMEOUT)
        if pull.returncode:
            return dict(res, status="install_fail", stderr=pull.stderr[-1500:])
        digest = subprocess.run(["docker", "image", "inspect", base[-1], "--format", "{{.Id}}"],
                                capture_output=True, text=True).stdout.strip()
        res["deps"] = {"image": digest}
        for network in (False, True):
            cmd = base[:3] + ([] if network else ["--network", "none"]) + base[3:]
            r = call([sys.executable, probe, json.dumps(dict(sp, cmd=cmd, phase="run"))])
            if network:
                res["offline_failure"] = {k: res.get(k) for k in ("status", "error", "stderr")}
            res.update(r, network="online" if network else "offline")
            if r["status"] == "ok":
                break
        return res
    vol = "mcph-w-" + uuid.uuid4().hex[:10]
    subprocess.run(["docker", "volume", "create", vol], capture_output=True)
    try:
        inst = container(dict(sp, phase="install"), vol, True)
        res.update({k: inst.get(k) for k in ("cutoff", "deps", "install_s", "stderr") if k in inst})
        if inst["status"] != "installed":
            return dict(res, status=inst["status"])
        res.pop("stderr", None)
        for network in (False, True):
            r = container(dict(sp, phase="run"), vol, network)
            if network:  # keep why the offline start failed: part of the list may come from the network
                res["offline_failure"] = {k: res.get(k) for k in ("status", "error", "stderr")}
            res.update(r, network="online" if network else "offline")
            if r["status"] == "ok":
                break
        return res
    finally:
        subprocess.run(["docker", "volume", "rm", "-f", vol], capture_output=True)


def main():
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 5
    only = set(sys.argv[3:])
    pilot = os.environ.get("HARVEST_PILOT") == "1"
    outdir = os.environ.get("HARVEST_OUT") or os.path.join(data, "tools_pilot" if pilot else "tools")
    os.makedirs(outdir, exist_ok=True)
    prov = dict(provenance(), started=time.strftime("%Y-%m-%dT%H:%M:%S"))
    stop_path = os.path.join(outdir, "_stopped.json")
    stops = json.load(open(stop_path)) if os.path.exists(stop_path) else {}
    queues, done, results = {}, {}, {}
    for sid, vs in versions.items():
        if only and sid not in only:
            continue
        path = os.path.join(outdir, slug(sid) + ".jsonl")
        prev = [json.loads(l) for l in open(path)] if os.path.exists(path) else []
        last = {}
        for r in prev:
            last[r["version"]] = r
        results[sid] = last
        # first pass: versions never tried; second pass: versions whose latest attempt failed once
        todo = [v for v in reversed(vs) if v["version"] not in last]
        if sid in stops and not stops[sid].get("resumed"):  # an earlier run stopped this walk
            todo = [v for v in todo if v["published"] > stops[sid]["published"]]
        retry = [v for v in reversed(vs) if v["version"] in last and last[v["version"]]["status"] != "ok"
                 and sum(r["version"] == v["version"] for r in prev) < 2]
        queues[sid] = (todo + retry)[: 1 if pilot else None]
        done[sid] = len(last)
    lock = threading.Lock()
    busy, fails, stopped = set(), {s: 0 for s in queues}, set()

    def pick():
        with lock:
            for sid in sorted(queues, key=lambda s: done[s]):
                serial = "stop_after" in specs[sid]
                if queues[sid] and sid not in stopped and not (serial and sid in busy):
                    busy.add(sid)
                    return sid, queues[sid].pop(0)
        return None, None

    def finish(sid, v, r):
        with lock:
            busy.discard(sid)
            done[sid] += 1
            r["run"] = prov
            with open(os.path.join(outdir, slug(sid) + ".jsonl"), "a") as f:
                f.write(json.dumps(r) + "\n")
            print(f"{time.strftime('%H:%M:%S')} {sid} {v['version']} {r['status']} {r.get('network', '')} "
                  f"{len(r.get('tools') or [])} tools", flush=True)
            limit = specs[sid].get("stop_after")
            if not limit or v.get("spot"):
                if v.get("spot") and r["status"] == "ok":
                    stopped.discard(sid)
                    stops[sid]["resumed"] = v["version"]
                    json.dump(stops, open(stop_path, "w"), indent=1)
                    print(f"resume {sid}: spot check {v['version']} started", flush=True)
                return
            # only "this version has no such subcommand" counts towards stopping; a login prompt
            # or a broken release says nothing about whether older versions have MCP
            fails[sid] = 0 if r["status"] == "ok" else fails[sid] + absent(r)
            if fails[sid] >= limit and queues[sid]:
                stopped.add(sid)
                rest = queues[sid]
                spots = [dict(rest[int(len(rest) * q)], spot=True) for q in (0.25, 0.5, 0.75)]
                queues[sid] = [x for x in rest if x["version"] not in {s["version"] for s in spots}]
                spot_queue.extend((sid, s) for s in spots)
                stops[sid] = {"version": v["version"], "published": v["published"],
                              "spot": [s["version"] for s in spots]}
                json.dump(stops, open(stop_path, "w"), indent=1)
                print(f"stop {sid} at {v['version']} after {limit} failures; spot-checking "
                      f"{[s['version'] for s in spots]}", flush=True)

    spot_queue = []

    def worker():
        while True:
            with lock:
                job = spot_queue.pop(0) if spot_queue else None
            sid, v = job if job else pick()
            if sid is None:
                with lock:
                    if not busy and not spot_queue:
                        return
                time.sleep(2)
                continue
            if job:
                with lock:
                    busy.add(sid)
            finish(sid, v, run(sid, v))

    threads = [threading.Thread(target=worker) for _ in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    print("finished", flush=True)


if __name__ == "__main__":
    main()
