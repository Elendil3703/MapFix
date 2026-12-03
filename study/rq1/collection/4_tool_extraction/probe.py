"""Install one version of one MCP server, start it over stdio and record its
initialize result and tools/list.

Two phases, so that the server can be started without network access:
  install  resolve and install the package as of its release date (npm
           --before, uv --exclude-newer), then record the resolved versions of
           its direct dependencies in /w/.install.json
  run      start the server in a workspace (optionally with fixture files),
           send initialize and tools/list, follow pagination
npm, PyPI and git servers run both phases inside the mcpharvest container;
Docker image servers run only the run phase, on the host, as docker run.
Prints one JSON line with the result.

Usage: python3 probe.py SPEC_JSON
SPEC_JSON keys: kind, package, version, published, phase, bin, alt_bin,
argsets, env, cmd (docker only), python, fixture, cwd, fixture_optional, margin_hours, extra (more
npm packages installed alongside, resolved with the same cutoff).
"""
import json, os, queue, shutil, subprocess, sys, tempfile, threading, time
from datetime import datetime, timedelta

INSTALL_TIMEOUT, START_TIMEOUT, LIST_TIMEOUT = 900, 90, 60
LIST_CHANGED_QUIET, LIST_CHANGED_MAX = 8, 30  # seconds without tools/list_changed; upper bound
PROTOCOLS = ["2025-06-18", "2024-11-05"]
spec = json.loads(sys.argv[1])
work = "/w"


def tail(s, n=1500):
    return s[-n:] if s else ""


def cutoff():
    t = datetime.fromisoformat(spec["published"].replace("Z", ""))
    return (t + timedelta(hours=spec.get("margin_hours", 24))).strftime("%Y-%m-%dT%H:%M:%SZ")


def npm_deps():
    root = f"{work}/node_modules/{spec['package']}"
    meta = json.load(open(f"{root}/package.json"))
    out = {}
    for d in meta.get("dependencies") or {}:
        for base in (f"{root}/node_modules/{d}", f"{work}/node_modules/{d}"):
            if os.path.exists(f"{base}/package.json"):
                out[d] = json.load(open(f"{base}/package.json")).get("version")
                break
    return out


def install():
    os.makedirs(work, exist_ok=True)
    kind, pkg, ver = spec["kind"], spec["package"], spec["version"]
    rec = {"cutoff": cutoff()}
    if kind == "npm":
        cmd = ["npm", "install", "--prefix", work, "--no-audit", "--no-fund", "--loglevel=error",
               f"--before={rec['cutoff']}", f"{pkg}@{ver}"] + spec.get("extra", [])
    else:
        target = f"{pkg}=={ver}" if kind == "pypi" else f"git+{pkg}@{ver}"
        r = subprocess.run(["uv", "venv", "-q", "--python", spec.get("python", "3.12"), f"{work}/v"],
                           capture_output=True, text=True, timeout=INSTALL_TIMEOUT)
        if r.returncode:
            return {"status": "install_fail", "stderr": tail(r.stderr)}
        cmd = ["uv", "pip", "install", "-q", "--python", f"{work}/v/bin/python",
               "--exclude-newer", rec["cutoff"], target]
    t0 = time.time()
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=INSTALL_TIMEOUT)
    except subprocess.TimeoutExpired:
        return {"status": "install_fail", "stderr": "install timeout"}
    if r.returncode:
        return {"status": "install_fail", "stderr": tail(r.stderr or r.stdout)}
    rec["install_s"] = round(time.time() - t0, 1)
    if kind == "npm":
        rec["deps"] = npm_deps()
    else:
        fr = subprocess.run(["uv", "pip", "freeze", "--python", f"{work}/v/bin/python"], capture_output=True, text=True)
        rec["deps"] = dict(l.split("==", 1) for l in fr.stdout.splitlines() if "==" in l)
    json.dump(rec, open(f"{work}/.install.json", "w"))
    return {"status": "installed", **rec}


def command(args):
    kind = spec["kind"]
    if kind == "docker":
        return spec["cmd"] + args
    if kind == "npm":
        root = f"{work}/node_modules/{spec['package']}"
        bins = json.load(open(f"{root}/package.json")).get("bin") or {}
        if isinstance(bins, str):
            path = bins
        else:
            name = spec.get("bin") or (next(iter(bins)) if len(bins) == 1 else spec["package"].split("/")[-1])
            path = bins.get(name)
            if path is None:
                raise RuntimeError(f"no bin {name}; has {sorted(bins)}")
        return ["node", f"{root}/{path}"] + args
    b = spec["bin"]
    if not os.path.exists(f"{work}/v/bin/{b}") and spec.get("alt_bin"):
        b = spec["alt_bin"]
    return [f"{work}/v/bin/{b}"] + args


class Session:
    def __init__(self, argv, env, cwd):
        self.p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  cwd=cwd, env=env, text=True, bufsize=1)
        self.q, self.err, self.noise, self.changed, self.last_change = queue.Queue(), [], 0, 0, 0.0
        self.text = []
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=lambda: self.err.extend(self.p.stderr), daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                self.noise += 1
                if len(self.text) < 40:  # some CLIs print their errors to stdout
                    self.text.append(line.rstrip()[:300])
                continue
            if isinstance(msg, dict) and msg.get("method") == "notifications/tools/list_changed":
                self.changed, self.last_change = self.changed + 1, time.time()
            elif isinstance(msg, dict):
                self.q.put(msg)
        self.q.put(None)

    def send(self, obj):
        self.p.stdin.write(json.dumps(obj) + "\n")
        self.p.stdin.flush()

    def call(self, mid, method, params, timeout):
        self.send({"jsonrpc": "2.0", "id": mid, "method": method, "params": params})
        end = time.time() + timeout
        while time.time() < end:
            try:
                msg = self.q.get(timeout=max(0.1, end - time.time()))
            except queue.Empty:
                break
            if msg is None:
                raise EOFError("server exited")
            if msg.get("id") == mid and "method" not in msg:
                return msg
            if "method" in msg and "id" in msg:  # request from the server, e.g. roots/list
                self.send({"jsonrpc": "2.0", "id": msg["id"], "result": {"roots": []}})
        raise TimeoutError(method)

    def close(self):
        try:
            self.p.stdin.close()
            self.p.terminate()
            self.p.wait(5)
        except Exception:
            self.p.kill()


def probe(args, cwd):
    s = Session(command(args), dict(os.environ, **spec.get("env", {})), cwd)
    try:
        init = None
        for proto in PROTOCOLS:
            init = s.call(1, "initialize", {"protocolVersion": proto, "capabilities": {"roots": {"listChanged": False}},
                                            "clientInfo": {"name": "mcp-harvest", "version": "0.2"}}, START_TIMEOUT)
            if "result" in init:
                break
        if "result" not in init:
            return {"status": "init_error", "error": init.get("error"), "stderr": tail("".join(s.err))}
        s.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        mid = [2]

        def list_all():
            tools, cursor = [], None
            for _ in range(50):
                r = s.call(mid[0], "tools/list", {"cursor": cursor} if cursor else {}, LIST_TIMEOUT)
                mid[0] += 1
                if "result" not in r:
                    return None, r.get("error")
                tools += r["result"].get("tools", [])
                cursor = r["result"].get("nextCursor")
                if not cursor:
                    break
            return tools, None

        tools, err = list_all()
        if tools is None:
            return {"status": "list_error", "error": err, "initialize": init["result"]}
        first_count, relisted = len(tools), 0
        # servers that declare tools.listChanged may register tools after start (e.g. once they
        # have read the workspace) and announce it; wait until they are quiet, then list again
        if ((init["result"].get("capabilities") or {}).get("tools") or {}).get("listChanged"):
            seen, t_end = 0, time.time() + LIST_CHANGED_MAX
            while time.time() < t_end:
                time.sleep(0.5)
                quiet_since = max(s.last_change, t_end - LIST_CHANGED_MAX)
                if time.time() - quiet_since >= LIST_CHANGED_QUIET:
                    break
            if s.changed:
                tools2, err = list_all()
                if tools2 is not None:
                    tools, relisted = tools2, s.changed
        return {"status": "ok", "initialize": init["result"], "tools": tools, "first_list_count": first_count,
                "list_changed": relisted, "stdout_noise": s.noise, "stderr": tail("".join(s.err), 800)}
    except (EOFError, TimeoutError, BrokenPipeError) as e:
        time.sleep(0.5)
        return {"status": "start_fail", "error": f"{type(e).__name__}: {e}", "stderr": tail("".join(s.err)),
                "stdout_text": tail("\n".join(s.text))}
    finally:
        s.close()


def run():
    t0 = time.time()
    res = run_once()
    return finish_run(res, t0)


def run_once():
    if spec.get("cwd") == "install":
        cwd = work
    else:
        cwd = tempfile.mkdtemp() if spec["kind"] == "docker" else "/tmp/ws"
        shutil.rmtree(cwd, ignore_errors=True)
        os.makedirs(cwd)
        subprocess.run(["git", "init", "-q", cwd])
    for rel, content in (spec.get("fixture") or {}).items():
        os.makedirs(os.path.dirname(os.path.join(cwd, rel)) or cwd, exist_ok=True)
        with open(os.path.join(cwd, rel), "w") as f:
            f.write(content if isinstance(content, str) else json.dumps(content))
    res = {}
    for i, args in enumerate(spec.get("argsets") or [[]]):
        try:
            res = probe(args, cwd)
        except Exception as e:
            res = {"status": "start_fail", "error": f"{type(e).__name__}: {e}"}
        res["args_index"] = i
        if res["status"] == "ok":
            break
    return res


def finish_run(res, t0):
    if res["status"] != "ok" and spec.get("fixture_optional") and spec.get("fixture"):
        # e.g. firebase-tools before 15.10 asks for a login inside a configured project but
        # lists its tools in a plain directory: retry there and record which context gave the list
        first = {k: res.get(k) for k in ("status", "error")}
        res = run_plain()
        res.update(context="plain", fixture_failure=first)
    elif spec.get("fixture"):
        res["context"] = "fixture"
    res["run_s"] = round(time.time() - t0, 1)
    return res


def run_plain():
    sp_backup = dict(spec)
    spec.pop("fixture", None)
    spec.pop("cwd", None)
    try:
        return run_once()
    finally:
        spec.clear()
        spec.update(sp_backup)


out = {"version": spec["version"]}
out.update(install() if spec.get("phase") == "install" else run())
print(json.dumps(out))
