"""Run an installed server's command with extra words (e.g. --help) inside the mcpharvest container and print the
text it writes. Same command resolution as dataset/probe.py (npm bin from package.json, /w/v/bin/<bin> otherwise).
stdin is closed at once, so a server that ignores --help and starts stdio exits on end of input.

Usage (inside the container): python3 /help_probe.py SPEC_JSON
SPEC_JSON keys: kind, package, bin, alt_bin, words (list of extra words), timeout
"""
import json, os, subprocess, sys

spec = json.loads(sys.argv[1])
work = "/w"


def command():
    kind = spec["kind"]
    if kind == "npm":
        root = f"{work}/node_modules/{spec['package']}"
        bins = json.load(open(f"{root}/package.json")).get("bin") or {}
        if isinstance(bins, str):
            path = bins
        else:
            name = spec.get("bin") or (next(iter(bins)) if len(bins) == 1 else spec["package"].split("/")[-1])
            path = bins.get(name)
        return ["node", f"{root}/{path}"]
    b = spec["bin"]
    if not os.path.exists(f"{work}/v/bin/{b}") and spec.get("alt_bin"):
        b = spec["alt_bin"]
    return [f"{work}/v/bin/{b}"]


os.makedirs("/tmp/ws", exist_ok=True)
try:
    r = subprocess.run(command() + spec["words"], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                       timeout=spec.get("timeout", 25), cwd="/tmp/ws", env=dict(os.environ, **spec.get("env", {})))
    out = (r.stdout or "") + "\n" + (r.stderr or "")
except subprocess.TimeoutExpired as e:
    out = ((e.stdout or b"").decode("utf-8", "ignore") if isinstance(e.stdout, bytes) else (e.stdout or "")) + \
          ((e.stderr or b"").decode("utf-8", "ignore") if isinstance(e.stderr, bytes) else (e.stderr or ""))
except Exception as e:  # noqa: BLE001
    out = f"error: {e}"
print(json.dumps({"text": out[-60000:]}))
