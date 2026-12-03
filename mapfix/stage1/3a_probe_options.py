"""MapFix Stage 1, Step 5 (first half): option probing. Find a server's options (settings that load tools that are
disabled by default) from its release history, by rules only, and verify them by starting the newest release in a
container. No generative model is called.

NOT RERUN FOR THE REPLICATION PACKAGE: this step needs Docker and network access (package downloads, git clones) and
takes about four hours for all servers. Its recorded output is in mapfix/stage1/data/option_probing/ (servers/ and
starts/); 3b_convert_probe_output.py reads only that output.

Input per server: only the server id. Everything else comes from the dataset: releases.json and the harvest spec
(how a release is installed and started, the same file the tool-list collection uses), tool_changes.jsonl and
tool_lists/<server>.jsonl.gz (which tools left the default list in which update). The package of the newest release
(and of the releases at which tools left the default list) is downloaded from its registry or git repository.

Steps:
  1. candidates  a. history rule: settings (environment variables, command-line options, configuration keys) that
                    first appear in the newer release of an update that dropped tools
                 b. newest-release rule: the same extraction on the newest release as a whole, plus the options printed
                    by the start command's own --help (help_probe.py)
                 Names that look like credentials, system variables or transport options are dropped. At most 30
                 settings are tested per server, at most 20 of them from the history rule.
                 c. candidate values per setting: choices printed in the help text, string literals compared with the
                    setting in the code, names of the removed tools (one start with all of them joined), their common
                    prefixes, `true`, `all`, and one value no server knows (control)
  2. verification: start the newest release with its own default start, then with each (setting, value); a setting
     is an option if some value makes the tool list gain tools and that list differs from the list under the control
     value. Limits: 400 starts and 30 minutes per server, 300 seconds per start.
  3. output: an option spec per server (shape of a switches.json entry), tool lists per verified value (shape of
     switch_tool_lists.jsonl rows), and a log of candidates and starts

Requirements: Docker with the image `mcpharvest` built from the tool-list collection's Dockerfile, its probe script
(PROBE_SCRIPT) and harvest spec (HARVEST_SPEC); npm/PyPI/GitHub reachable.

Usage (from the repo root):
  HARVEST_SPEC=<harvest_spec.json> PROBE_SCRIPT=<probe.py> \
  python3 mapfix/stage1/3a_probe_options.py --all-with-drops [--out DIR] [--force] [--workers N]
  python3 mapfix/stage1/3a_probe_options.py SERVER_ID [SERVER_ID ...] [--out DIR]
Outputs in OUT (default mapfix/stage1/data/option_probing_rerun/): servers/<slug>.json (full result),
servers/<slug>.tools.jsonl, servers/<slug>.help.txt, starts/<slug>.starts.jsonl (every start, also the cache that
makes a rerun cheap), progress.jsonl (one row per finished server), and the download caches git/ and pkgs/.
A server whose servers/<slug>.json exists is skipped unless --force.
"""
import argparse, collections, concurrent.futures as cf, gzip, io, json, os, re, subprocess, sys, tarfile, threading, time
import urllib.request, uuid, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("DATASET_DIR") or os.path.abspath(os.path.join(HERE, "..", "..", "dataset"))
_out = next((sys.argv[i + 1] for i, a in enumerate(sys.argv[:-1]) if a == "--out"), None)
OUT = os.path.abspath(_out or os.path.join(HERE, "data", "option_probing_rerun"))
WORK = OUT                      # download caches (git/, pkgs/) and the start cache (starts/)
# independence: the probing never reads the hand-made option list or the labels of where removed tools went
FORBIDDEN = ("switches.json", "switch_tools.jsonl", "tool_fate_table.jsonl", "task_need_final.json")
PROBE = os.environ.get("PROBE_SCRIPT") or os.path.join(DATA, "probe.py")
HELP_PROBE = os.path.join(HERE, "help_probe.py")
TIMEOUT = int(os.environ.get("START_LIMIT", "300"))
SERVER_LIMIT = int(os.environ.get("SERVER_LIMIT", "1800"))
MAX_SETTINGS, MAX_HISTORY, MAX_VALUES, MAX_STARTS = 30, 20, 25, 400
WINDOW, MAX_WINDOWS = 500, 8
CONTROL = "zz-not-a-value"

specs = json.load(open(os.environ.get("HARVEST_SPEC") or os.path.join(DATA, "harvest_spec.json")))
versions = json.load(open(os.path.join(DATA, "releases.json")))


def slug(s):
    return re.sub(r"[^\w.-]+", "_", s)


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# --------------------------------------------------------------------------------------------- dataset side
def drop_updates(sid):
    """[(from, to, [names that left the default list in this update])] along the dataset's release line."""
    ups = collections.OrderedDict()
    for line in open(os.path.join(DATA, "tool_changes.jsonl")):
        r = json.loads(line)
        if r["server"] == sid and r["kind"] == "tool_removed":
            ups.setdefault((r["from"], r["to"]), []).append(r["tool"])
    return [(a, b, sorted(n)) for (a, b), n in ups.items()]


def newest_dataset_tools(sid):
    path = os.path.join(DATA, "tool_lists", slug(sid) + ".jsonl.gz")
    with gzip.open(path, "rt") as fh:
        rows = [r for r in map(json.loads, fh) if r.get("status") == "ok"]
    newest = [r for r in rows if r["version"] == versions[sid][-1]["version"]] or rows[-1:]
    return {t["name"] for t in newest[-1]["tools"]}


def version_entry(sid, label):
    for v in versions[sid]:
        if v["version"] == label:
            return v
    return {"version": label}


# --------------------------------------------------------------------------------------------- package files
def fetch_url(url, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": "switch-discovery/0.1"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception:  # noqa: BLE001
            if attempt == 3:
                raise
            time.sleep(3 * (attempt + 1))


def safe_extract_tar(data, dest):
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        t.extractall(dest, filter="data")


def safe_extract_zip(data, dest):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for m in z.infolist():
            p = os.path.normpath(m.filename)
            if p.startswith("..") or os.path.isabs(p):
                continue
            z.extract(m, dest)


def git_repo_for(sid):
    """Source repository of a git server, or of an image server by the registry convention
    (ghcr.io/O/R and Docker Hub O/R -> github.com/O/R)."""
    kind, name = sid.split(":", 1)
    if kind == "git":
        return name
    if kind == "docker":
        parts = name.split("/")
        if "." in parts[0]:
            parts = parts[1:]
        if len(parts) == 2:
            return f"https://github.com/{parts[0]}/{parts[1]}"
    return None


GIT_LOCK = threading.Lock()


def git_tree(sid, label, dest):
    repo = git_repo_for(sid)
    bare = os.path.join(WORK, "git", slug(repo) + ".git")
    with GIT_LOCK:
        if not os.path.exists(bare):
            for attempt in range(4):
                r = subprocess.run(["git", "clone", "-q", "--bare", repo, bare], capture_output=True, text=True, timeout=900)
                if r.returncode == 0:
                    break
                subprocess.run(["rm", "-rf", bare])
                time.sleep(5 * (attempt + 1))
            if r.returncode:
                return f"git clone failed: {r.stderr[-300:]}"
    for tag in (label, "v" + label, label.lstrip("v")):
        r = subprocess.run(["git", "-C", bare, "archive", "--format=tar", tag], capture_output=True, timeout=600)
        if r.returncode == 0:
            safe_extract_tar(r.stdout, dest)
            return None
    return f"no tag for {label}"


def package_tree(sid, label):
    """Unpacked files of one version (no dependencies). Returns (dir, None) or (None, reason)."""
    kind, name = sid.split(":", 1)
    dest = os.path.join(WORK, "pkgs", slug(sid), slug(label))
    done = os.path.join(dest, ".ok")
    if os.path.exists(done):
        return dest, None
    os.makedirs(dest, exist_ok=True)
    ver = version_entry(sid, label).get("install", label)
    try:
        if kind == "npm":
            meta = json.loads(fetch_url(f"https://registry.npmjs.org/{name.replace('/', '%2f')}/{ver}"))
            safe_extract_tar(fetch_url(meta["dist"]["tarball"], 600), dest)
        elif kind == "pypi":
            meta = json.loads(fetch_url(f"https://pypi.org/pypi/{name}/{ver}/json"))
            files = sorted(meta.get("urls") or [], key=lambda u: u["packagetype"] != "sdist")
            if not files:
                return None, "no files on PyPI"
            blob = fetch_url(files[0]["url"], 600)
            (safe_extract_zip if files[0]["filename"].endswith((".whl", ".zip")) else safe_extract_tar)(blob, dest)
            with open(os.path.join(dest, "_pypi_description.md"), "w") as f:
                f.write((meta.get("info") or {}).get("description") or "")
        elif kind in ("git", "docker"):
            err = git_tree(sid, label, dest)
            if err:
                return None, err
        else:
            return None, f"unknown kind {kind}"
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {e}"[:300]
    open(done, "w").close()
    return dest, None


# --------------------------------------------------------------------------------------------- extraction
CODE_EXT = {".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".tsx", ".jsx", ".py", ".go", ".rs", ".java", ".kt", ".cs", ".rb"}
DOC_EXT = {".md", ".mdx", ".rst", ".txt"}
CONF_EXT = {".json", ".yml", ".yaml", ".toml"}
SKIP_DIR = re.compile(r"(^|/)(node_modules|\.git|tests?|__tests__|specs?|e2e|fixtures?|__mocks__|testdata)(/|$)")
SKIP_FILE = re.compile(r"(\.test\.|\.spec\.|_test\.go$|(^|/)test_[^/]*\.py$|\.map$|\.d\.ts$|\.min\.css$)")

ENV_RES = [
    re.compile(r"process\.env\.([A-Z][A-Z0-9_]{2,})\b"),
    re.compile(r"process\.env\[\s*['\"`]([A-Z][A-Z0-9_]{2,})['\"`]"),
    re.compile(r"\b(?:env|ENV|environment|processEnv|envVars)\.([A-Z][A-Z0-9_]{2,})\b"),   # env object passed around
    re.compile(r"\b(?:env|ENV|environment|processEnv|envVars)\[\s*['\"`]([A-Z][A-Z0-9_]{2,})['\"`]"),
    re.compile(r"(?:import\.meta\.env|Deno\.env\.get|Bun\.env)[.(\[]\s*['\"`]?([A-Z][A-Z0-9_]{2,})"),
    re.compile(r"\b(?:getenv|getEnv|get_env|readEnv|envVar|envvar|Getenv|LookupEnv|BindEnv|env::var|env::var_os|"
               r"environ\.get|environ|env|getEnvVar|envBool|envString|envList|parseEnv)\s*[(\[]\s*['\"`]([A-Z][A-Z0-9_]{2,})['\"`]"),
    re.compile(r"\benvvar\s*=\s*['\"]([A-Z][A-Z0-9_]{2,})['\"]"),             # click options with envvar=
]
ENV_DESTRUCT = re.compile(r"(?:const|let|var)\s*\{([^}]{1,600})\}\s*=\s*process\.env")
OPT_IN_LITERAL = re.compile(r"['\"`][^'\"`\n]{0,40}?(?<![\w-])--([a-z][a-z0-9]*(?:-[a-z0-9]+)*)")
YARGS_OPT = re.compile(r"\.option\(\s*['\"]([a-z][\w-]{1,40})['\"]\s*,\s*\{")
COBRA_FLAG = re.compile(r"\.(?:String|StringSlice|StringArray|Bool|Int|Int64|Duration|Float64)(?:Var)?P?\(\s*(?:&[\w.\[\]]+,\s*)?\"([a-z][\w-]{1,40})\"")
VIPER_PREFIX = re.compile(r"SetEnvPrefix\(\s*\"([A-Za-z][\w]*)\"")
DOC_ENV = re.compile(r"\b([A-Z][A-Z0-9]+(?:_[A-Z0-9]+)+)\b")

SYS_ENV = re.compile(r"^(PATH|HOME|USER|USERNAME|SHELL|TERM|PWD|TMPDIR|TEMP|TMP|LANG|LC_\w+|CI|NODE_\w+|NPM_\w+|XDG_\w+|"
                     r"APPDATA|LOCALAPPDATA|USERPROFILE|PROGRAMFILES\w*|SYSTEMROOT|WINDIR|COMSPEC|HOSTNAME|DISPLAY|"
                     r"\w*PROXY\w*|FORCE_COLOR|NO_COLOR|COLORTERM|TERM_\w+|EDITOR|VISUAL|PYTHON\w*|VIRTUAL_ENV|"
                     r"GITHUB_ACTIONS|RUNNER_\w+|VERCEL\w*|AWS_LAMBDA\w*|LAMBDA_\w+|KUBERNETES_\w+|DOCKER_\w+|"
                     r"SSL_\w+|NODE|OS|ARCH|SHLVL|LOGNAME|MAIL|ZDOTDIR)$")
SECRET = re.compile(r"(?i)(key|token|secret|password|passwd|credential|auth|cookie|session_id|private)")
OPT_SKIP = re.compile(r"^(help|version|port|host|hostname|transport|sse|http|https|stdio|log-level|log-file|logfile|"
                      r"verbose|quiet|silent|json|no-color|color|cwd|config-dir|inspect|watch|dry-run|yes|force)$")
KEYWORDS = re.compile(r"(?i)tool|feature|enabl|disabl|experiment|workflow|mode|context|group|only|include|exclude|allow|"
                      r"debug|preview|beta|dynamic|categor|profile|preset|capabilit|scope|read.?only|advanced|extra|full|all")


def file_kind(rel):
    ext = os.path.splitext(rel)[1].lower()
    base = os.path.basename(rel).lower()
    if ext in CODE_EXT:
        return "code"
    if ext in DOC_EXT or base.startswith("readme") or base.startswith("changelog"):
        return "doc"
    if ext in CONF_EXT:
        return "conf"
    return None


def walk(tree):
    for root, dirs, files in os.walk(tree):
        rel_root = os.path.relpath(root, tree)
        if SKIP_DIR.search(rel_root.replace(os.sep, "/")):
            dirs[:] = []
            continue
        for f in files:
            rel = os.path.normpath(os.path.join(rel_root, f)).replace(os.sep, "/")
            k = file_kind(rel)
            if not k or SKIP_FILE.search(rel):
                continue
            p = os.path.join(root, f)
            try:
                if os.path.getsize(p) > 40_000_000:
                    continue
                yield rel, k, open(p, encoding="utf-8", errors="ignore").read()
            except OSError:
                continue


def extract(tree):
    """settings found in one version: {key: {kind, name, evidence:set, files:set, windows:[(kind, text)]}}
    key is 'env:NAME' or 'arg:--name'. Also the directory listing (for the directory value rule)."""
    found = {}

    def add(kind, name, ev, rel, text=None, pos=None, fk="code"):
        key = f"{kind}:{name}"
        s = found.setdefault(key, {"kind": kind, "name": name, "evidence": set(), "files": set(), "windows": []})
        s["evidence"].add(ev)
        if len(s["files"]) < 20:
            s["files"].add(rel)
        if text is not None and len(s["windows"]) < MAX_WINDOWS:
            s["windows"].append((fk, text[max(0, pos - WINDOW): pos + WINDOW]))

    dirs = collections.defaultdict(set)
    go_flags, prefixes = [], set()
    for rel, fk, text in walk(tree):
        parts = rel.split("/")
        if len(parts) >= 2:
            dirs[parts[-2].lower()].add(os.path.splitext(parts[-1])[0])
        if fk == "code":
            for rx in ENV_RES:
                for m in rx.finditer(text):
                    add("env", m.group(1), "code-env", rel, text, m.start())
            for m in ENV_DESTRUCT.finditer(text):
                for nm in re.findall(r"\b([A-Z][A-Z0-9_]{2,})\b", m.group(1)):
                    add("env", nm, "code-env", rel, text, m.start())
            for m in OPT_IN_LITERAL.finditer(text):
                add("arg", "--" + m.group(1), "code-option", rel, text, m.start())
            for m in YARGS_OPT.finditer(text):
                add("arg", "--" + m.group(1), "code-option", rel, text, m.start())
            if rel.endswith(".go"):
                for m in COBRA_FLAG.finditer(text):
                    add("arg", "--" + m.group(1), "code-flag", rel, text, m.start())
                    go_flags.append(m.group(1))
                prefixes |= set(VIPER_PREFIX.findall(text))
        elif fk == "doc":
            for m in DOC_ENV.finditer(text):
                add("env", m.group(1), "doc-env", rel, text, m.start(), "doc")
    for p in prefixes:                                            # viper: SetEnvPrefix + AutomaticEnv -> P_FLAG
        for f in go_flags:
            add("env", f"{p.upper()}_{f.upper().replace('-', '_')}", "viper-env", "(viper)")
    # windows in docs for names found in code (documented values)
    docs = [(rel, text) for rel, fk, text in walk(tree) if fk == "doc"]
    for key, s in found.items():
        token = s["name"]
        for rel, text in docs:
            if sum(1 for w in s["windows"] if w[0] == "doc") >= 4:
                break
            i = text.find(token)
            if i >= 0:
                s["evidence"].add("doc")
                s["windows"].append(("doc", text[max(0, i - WINDOW): i + WINDOW]))
    for s in found.values():
        if s["kind"] == "arg":                 # docs mention the option without its dashes in tables, e.g. `tools`
            pass
    return found, {k: sorted(v)[:200] for k, v in dirs.items()}


def keep_setting(s):
    if s["kind"] == "env":
        n = s["name"]
        if SYS_ENV.match(n) or SECRET.search(n):
            return False
        if s["evidence"] <= {"doc-env", "doc"} and "_" not in n:
            return False
        return True
    n = s["name"][2:]
    return not (OPT_SKIP.match(n) or SECRET.search(n) or n.startswith("no-"))


# --------------------------------------------------------------------------------------------- values
STOP_VALUES = {"string", "number", "boolean", "object", "undefined", "function", "symbol", "bigint", "utf8", "utf-8",
               "null", "false", "none", "nil", "ascii", "base64", "hex", "binary", "latin1", "use strict", "length"}
LIT = r"['\"`]([a-z][a-z0-9_\-.:*]{0,40})['\"`]"
CMP = re.compile(r"(?:===?|!==?)\s*" + LIT + r"|" + LIT + r"\s*(?:===?|!==?)|case\s+" + LIT + r"|\.includes\(\s*" + LIT +
                 r"|\.has\(\s*" + LIT)
ARRAY = re.compile(r"[\[(]\s*((?:['\"`][a-z][\w\-.]*['\"`]\s*,\s*)+['\"`][a-z][\w\-.]*['\"`])\s*,?\s*[\])]")
ANY_LIT = re.compile(LIT)
BACKTICK = re.compile(r"`([a-z][a-z0-9_\-.*]{0,40})`")
ASSIGN_LIST = re.compile(r"(?:=|:\s|--[a-z][\w-]*[ =])['\"]?([a-z][\w\-.*]*(?:\s*,\s*[a-z][\w\-.*]*)+)")
HELP_CHOICES = re.compile(r"(?i)(?:choices:|one of:?|possible values:?|options:|values:|allowed:)\s*([^\n\])]+)|\{([a-z][\w\-]*(?:,[a-z][\w\-]*)+)\}|"
                          r"\[([a-z][\w\-]*(?:\|[a-z][\w\-]*)+)\]|"
                          r"default:?\s*\[?([a-z][\w\-]*(?:[ ,]+[a-z][\w\-]*)*)\]?")


def tokens(s):
    return [t.strip(" '\"`") for t in re.split(r"[,\s|]+", s) if re.fullmatch(r"['\"`]?[A-Za-z][\w\-.*]{0,40}['\"`]?", t.strip())]


def candidate_values(setting, help_text, dirs, removed, prefixes, removed_all):
    """Ordered candidate values for one setting (rule c), with the source of each."""
    out = collections.OrderedDict()

    def put(v, src):
        v = v.strip()
        if v and v.lower() not in STOP_VALUES and len(v) <= 60 and v not in out:
            out[v] = src

    for v in ("true", "all"):
        put(v, "generic")
    name = setting["name"]
    if help_text:                                                  # help text near the option / variable
        for m in re.finditer(re.escape(name), help_text):
            chunk = help_text[m.start(): m.start() + 400]
            for hm in HELP_CHOICES.finditer(chunk):
                for g in hm.groups():
                    if g:
                        for t in tokens(g):
                            put(t, "help")
    cmp_vals, arr_vals, doc_vals, other = [], [], [], []
    for fk, w in setting["windows"]:
        if fk == "code":
            for m in CMP.finditer(w):
                cmp_vals += [g for g in m.groups() if g]
            for m in ARRAY.finditer(w):
                arr_vals += re.findall(r"['\"`]([a-z][\w\-.]*)['\"`]", m.group(1))
            other += ANY_LIT.findall(w)
        else:
            doc_vals += BACKTICK.findall(w)
            for m in ASSIGN_LIST.finditer(w):
                doc_vals += tokens(m.group(1))
    for v in cmp_vals:
        put(v, "code-compare")
    for v in arr_vals:
        put(v, "code-list")
    for v in doc_vals:
        put(v, "doc")
    words = [w for w in re.split(r"[_\-]+", name.lower()) if len(w) >= 4]
    for w in words:                                                # directory rule: setting word = folder name
        for d in (w, w + "s", w.rstrip("s")):
            for child in dirs.get(d, [])[:30]:
                if re.fullmatch(r"[a-z][\w\-]{1,40}", child) and child not in ("index", "readme", "__init__", "types", "utils"):
                    put(child, "directory")
    for p in prefixes:
        put(p, "removed-prefix")
    for v in ("1", "*"):
        put(v, "generic")
    for v in other:
        put(v, "code-near")
    vals = list(out.items())
    tool_vals = [(",".join(removed_all), "removed-names-all")] if len(removed_all) > 1 else []
    tool_vals += [(n, "removed-name") for n in removed[:2]]
    vals = [x for x in vals if x[0] not in removed_all][: MAX_VALUES - len(tool_vals)] + tool_vals
    return vals


# --------------------------------------------------------------------------------------------- sandbox
def call(argv, name=None, timeout=TIMEOUT):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        if name:
            subprocess.run(["docker", "kill", name], capture_output=True)
        return {"status": "timeout"}
    lines = [l for l in r.stdout.splitlines() if l.startswith("{")]
    if not lines:
        return {"status": "probe_error", "stderr": (r.stderr or r.stdout)[-1500:]}
    return json.loads(lines[-1])


def strip_argset(a):
    """Default start: positional words before the first option, plus options carrying a placeholder credential
    (the dataset's dummy keys); other options of the dataset's start (paths, contexts, transports) are dropped."""
    out, i = [], 0
    while i < len(a) and not a[i].startswith("-"):
        out.append(a[i]); i += 1
    while i < len(a):
        w = a[i]
        if w.startswith("-"):
            val = a[i + 1] if "=" not in w and i + 1 < len(a) and not a[i + 1].startswith("-") else None
            if "dummy" in w or (val and "dummy" in val) or SECRET.search(w.split("=")[0]):
                out += [w] + ([val] if val else [])
            i += 2 if val else 1
        else:
            i += 1
    return out


class Sandbox:
    def __init__(self, sid):
        self.sid = sid
        self.kind, self.name = sid.split(":", 1)
        v = versions[sid][-1]
        self.version = v["version"]
        sp = dict(specs[sid])
        sp.update(kind=self.kind, package=sp.get("package", self.name), version=v.get("install", v["version"]),
                  published=v["published"])
        sp.pop("stop_after", None)
        self.sp = sp
        self.vol, self.argset, self.default_cmd = None, None, []

    def container(self, sp, network):
        cname = "mcph-" + uuid.uuid4().hex[:10]
        caches = ["-v", "mcph-npm:/root/.npm", "-v", "mcph-uv:/root/.cache/uv"] if sp["phase"] == "install" else []
        argv = ["docker", "run", "--rm", "--name", cname, "--memory", "3g", "--cpus", "2", "-v", f"{self.vol}:/w"] + caches + \
               ["-v", f"{PROBE}:/probe.py:ro"] + ([] if network else ["--network", "none"]) + ["mcpharvest", json.dumps(sp)]
        return call(argv, cname)

    def install(self):
        if self.kind == "docker":
            img = [a.replace("{version}", self.version) for a in self.sp["cmd"]][-1]
            if subprocess.run(["docker", "image", "inspect", img], capture_output=True).returncode:
                subprocess.run(["docker", "pull", "-q", img], capture_output=True, timeout=TIMEOUT)
            out = subprocess.run(["docker", "image", "inspect", "--format", "{{json .Config.Cmd}}", img],
                                 capture_output=True, text=True).stdout.strip()
            self.default_cmd = json.loads(out) if out and out != "null" else []
            return
        shared = "mcph-sw-" + slug(self.sid).lower()[-40:]          # install volume shared with an earlier probing script, if present
        own = "mcph-sd-" + slug(self.sid).lower()[-40:]
        for vol in (shared, own):
            if subprocess.run(["docker", "volume", "inspect", vol], capture_output=True).returncode == 0:
                self.vol = vol
                return
        self.vol = own
        subprocess.run(["docker", "volume", "create", own], capture_output=True)
        inst = self.container(dict(self.sp, phase="install"), True)
        if inst.get("status") != "installed":
            subprocess.run(["docker", "volume", "rm", "-f", own], capture_output=True)
            raise RuntimeError(f"install failed: {str(inst)[:400]}")

    def start(self, env, args, argsets=None):
        env = {k: str(v) for k, v in env.items()}
        if self.kind == "docker":
            cmd = [a.replace("{version}", self.version) for a in self.sp["cmd"]]
            for k, val in env.items():
                cmd[3:3] = ["-e", f"{k}={val}"]
            if args:
                cmd = cmd + self.default_cmd + args
            r = {}
            for network in (False, True):
                c = cmd[:3] + ([] if network else ["--network", "none"]) + cmd[3:]
                r = call([sys.executable, PROBE, json.dumps(dict(self.sp, cmd=c, phase="run", env=dict(self.sp.get("env") or {})))])
                r["network"] = "online" if network else "offline"
                if r.get("status") == "ok":
                    break
            return r
        sp = dict(self.sp, phase="run")
        sp["env"] = dict(sp.get("env") or {}, **env)
        sp["argsets"] = argsets if argsets is not None else [self.argset + args]
        r = {}
        for network in (False, True):
            r = self.container(sp, network)
            r["network"] = "online" if network else "offline"
            if r.get("status") == "ok":
                break
        return r

    def baseline(self):
        """The server's own default start: stripped argsets first, then the dataset's argsets."""
        if self.kind == "docker":
            self.argset = []
            return self.start({}, [])
        full = self.sp.get("argsets") or [[]]
        tries = []
        for a in [strip_argset(a) for a in full] + full:
            if a not in tries:
                tries.append(a)
        r = self.start({}, [], argsets=tries)
        self.argset = tries[r.get("args_index", 0)] if r.get("status") == "ok" else tries[0]
        return r

    def help_texts(self):
        words = [w for w in self.argset if not w.startswith("-")]
        variants = [["--help"]] + ([words + ["--help"]] if words else [])
        out = []
        for v in variants:
            if self.kind == "docker":
                img = [a.replace("{version}", self.version) for a in self.sp["cmd"]][-1]
                for pre in ([], self.default_cmd):
                    r = subprocess.run(["docker", "run", "--rm", "-i", "--network", "none", img] + pre + v,
                                       stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
                    out.append(r.stdout + "\n" + r.stderr)
                continue
            hs = {"kind": self.kind, "package": self.sp["package"], "bin": self.sp.get("bin"), "alt_bin": self.sp.get("alt_bin"),
                  "words": v, "env": self.sp.get("env") or {}}
            argv = ["docker", "run", "--rm", "--network", "none", "--memory", "3g", "-v", f"{self.vol}:/w",
                    "-v", f"{HELP_PROBE}:/help_probe.py:ro", "--entrypoint", "python3", "mcpharvest", "/help_probe.py", json.dumps(hs)]
            try:
                r = subprocess.run(argv, capture_output=True, text=True, timeout=120)
                lines = [l for l in r.stdout.splitlines() if l.startswith("{")]
                out.append(json.loads(lines[-1])["text"] if lines else "")
            except subprocess.TimeoutExpired:
                out.append("")
        return "\n".join(out)


HELP_OPT = re.compile(r"(?<![\w-])(--[a-z][a-z0-9]*(?:-[a-z0-9]+)*)(?:[ =]+(<[^>]+>|\[[^\]]+\]|[A-Z][A-Z_]+|strings?|ints?|bool|list|value|path|text)\b)?")


def help_settings(text):
    """{'arg:--x': takes_value(bool or None)} and env names mentioned in the help text."""
    opts = {}
    for m in HELP_OPT.finditer(text):
        k = "arg:" + m.group(1)
        opts[k] = opts.get(k) or (True if m.group(2) else None)
    envs = set(DOC_ENV.findall(text))
    return opts, envs


# --------------------------------------------------------------------------------------------- one server
def discover(sid, workers=4, force=False, stage="stage1"):
    t0 = time.time()
    os.makedirs(os.path.join(OUT, "servers"), exist_ok=True)
    out_path = os.path.join(OUT, "servers", slug(sid) + ".json")
    if os.path.exists(out_path) and not force:
        log(sid, "already done, skipped")
        return json.load(open(out_path))
    os.makedirs(os.path.join(WORK, "starts"), exist_ok=True)
    starts_path = os.path.join(WORK, "starts", slug(sid) + ".starts.jsonl")
    if os.environ.get("FRESH_STARTS") and os.path.exists(starts_path):   # otherwise earlier starts are reused
        os.remove(starts_path)
    res = {"server": sid, "stage": stage, "version": versions[sid][-1]["version"], "notes": []}

    # --- what left the default list
    ups = drop_updates(sid)
    newest_ds = newest_dataset_tools(sid)
    removed_all = sorted({n for _, _, ns in ups for n in ns} - newest_ds)
    res["updates"] = [{"from": a, "to": b, "dropped": len(ns), "still_missing": len(set(ns) - newest_ds)} for a, b, ns in ups]
    res["removed_names"] = removed_all
    recent_removed = [n for _, _, ns in reversed(ups) for n in ns if n in set(removed_all)]
    pref = collections.Counter(n.split("_")[0] for n in removed_all if "_" in n)
    prefixes = [p for p, c in pref.most_common() if c >= 2 and len(p) >= 3][:10]

    # --- rule a: history
    settings, sources, fetch_notes = {}, collections.defaultdict(set), []
    hist_count = collections.Counter()
    upd_removed = {}
    cache = {}

    def ext(label):
        if label not in cache:
            tree, err = package_tree(sid, label)
            cache[label] = (extract(tree), tree) if tree else (None, err)
        return cache[label]

    for a, b, ns in ups:
        (old, _), (new, newtree) = ext(a), ext(b)
        if old is None or new is None:
            fetch_notes.append({"update": f"{a}->{b}", "reason": (newtree if new is None else ext(a)[1])})
            continue
        old_keys = {k for k in old[0]}
        for k, s in new[0].items():
            if k not in old_keys and keep_setting(s):
                hist_count[k] += 1
                sources[k].add(f"history {a}->{b}")
                settings.setdefault(k, s)
                upd_removed.setdefault(k, sorted(set(ns) - newest_ds) or removed_all)
    res["fetch_failures"] = fetch_notes

    # --- rule b: newest version as a whole
    newest_label = versions[sid][-1]["version"]
    nw, nerr = ext(newest_label)
    dirs = {}
    if nw is None:
        res["notes"].append(f"newest package files not obtained: {nerr}")
    else:
        newest_settings, dirs = nw
        for k, s in newest_settings.items():
            if keep_setting(s):
                sources[k].add("newest")
                if k in settings:
                    settings[k] = s if s["windows"] else settings[k]     # values from the newest code where present
                else:
                    settings[k] = s

    # --- sandbox: install, default start, help text
    sb = Sandbox(sid)
    try:
        sb.install()
    except Exception as e:  # noqa: BLE001
        res.update(status="install_failed", error=str(e)[:500], seconds=round(time.time() - t0))
        return finish(res, out_path)
    cached = {}
    if os.path.exists(starts_path):
        for r in map(json.loads, open(starts_path)):
            cached[(json.dumps(r["env"], sort_keys=True), json.dumps(r["args"]))] = r
    base = sb.baseline()
    if base.get("status") != "ok":
        res.update(status="default_start_failed", argset=sb.argset,
                   error=str(base.get("error") or base.get("stderr"))[-500:], seconds=round(time.time() - t0))
        return finish(res, out_path)
    B = {t["name"] for t in base["tools"]}
    res.update(argset=sb.argset, default_tools=sorted(B), default_network=base.get("network"))
    res["removed_back_by_default_start"] = sorted(set(removed_all) & B)
    try:
        help_text = sb.help_texts()
    except Exception as e:  # noqa: BLE001
        help_text = ""
        res["notes"].append(f"help failed: {e}")
    with open(os.path.join(OUT, "servers", slug(sid) + ".help.txt"), "w") as f:
        f.write(help_text)
    hopts, henvs = help_settings(help_text)
    for k, takes in hopts.items():
        s = settings.get(k) or {"kind": "arg", "name": k[4:], "evidence": set(), "files": set(), "windows": []}
        s["evidence"].add("help")
        s["takes_value"] = takes
        if keep_setting(s):
            settings[k] = s
            sources[k].add("help")
    for n in henvs:
        k = "env:" + n
        if k in settings:
            settings[k]["evidence"].add("help")

    # --- rank and cut
    def rank(k):
        s = settings[k]
        documented = bool(s["evidence"] & {"doc", "help"})
        return (-hist_count[k], -documented, -bool(KEYWORDS.search(s["name"])), -len(s["files"]), k)
    def rank_rest(k):
        s = settings[k]
        return (-("help" in s["evidence"]), -bool(KEYWORDS.search(s["name"])), -("doc" in s["evidence"]), -len(s["files"]), k)
    hist = sorted((k for k in settings if hist_count[k]), key=rank)
    rest = sorted((k for k in settings if not hist_count[k]), key=rank_rest)
    chosen = hist[:MAX_HISTORY]
    chosen += rest[:MAX_SETTINGS - len(chosen)]
    keys = hist + rest
    cut = [k for k in keys if k not in chosen]
    res["candidates_total"] = len(keys)
    res["candidates_history"] = sum(1 for k in keys if hist_count[k])
    res["cut"] = [{"setting": k, "sources": sorted(sources[k]), "history": hist_count[k]} for k in cut][:300]
    res["cut_count"] = len(cut)

    # --- starts
    lock = threading.Lock()
    n_starts, used = [0], set()

    def run(env, args):
        key = (json.dumps(env, sort_keys=True), json.dumps(args))
        with lock:
            if key not in used:                          # the budget counts every distinct start of this run
                if len(used) >= MAX_STARTS:
                    return {"status": "budget", "tools": []}
                used.add(key)
            if key in cached:
                return cached[key]
            if time.time() - t0 > SERVER_LIMIT:          # wall-clock limit per server
                res["time_limited"] = True
                return {"status": "budget", "tools": []}
            n_starts[0] += 1
        r = sb.start(env, args)
        row = {"env": env, "args": args, "status": r.get("status"), "network": r.get("network"),
               "tools": sorted(t["name"] for t in r.get("tools") or []),
               "error": None if r.get("status") == "ok" else str(r.get("error") or r.get("stderr"))[-300:]}
        with lock:
            cached[key] = row
            with open(starts_path, "a") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row

    def cfg(s, value):
        if s["kind"] == "env":
            return {s["name"]: value}, []
        if value == "(bare)":
            return {}, [s["name"]]
        return {}, [s["name"], value]

    plan = {}
    for k in chosen:
        s = settings[k]
        rem = upd_removed.get(k) or recent_removed
        vals = candidate_values(s, help_text, dirs, rem, prefixes, removed_all)
        if s["kind"] == "arg" and s.get("takes_value") is not True:
            vals = [("(bare)", "bare-flag")] + vals
        plan[k] = vals
    # phase 1: responsiveness, a few values per setting
    probe_jobs = []
    for k, vals in plan.items():
        firsts = [v for v in vals if v[1] == "bare-flag" or v[0] in ("true", "all")]
        seen_src = set()
        for v in vals:                                   # first value of each source (help, code, doc, directory)
            if not v[1].startswith(("generic", "bare-flag", "removed")) and v[1] not in seen_src and len(seen_src) < 3:
                seen_src.add(v[1]); firsts.append(v)
        firsts += [v for v in vals if v[1] == "removed-names-all"] or [v for v in vals if v[1] == "removed-name"][:1]
        for v, src in firsts:
            probe_jobs.append((k, v))
    results = collections.defaultdict(dict)
    with cf.ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(run, *cfg(settings[k], v)): (k, v) for k, v in probe_jobs}
        for f in cf.as_completed(futs):
            k, v = futs[f]
            results[k][v] = f.result()

    def responds(rs):
        """the list changes for some value, or the start fails for some values but not for others (the server
        validates the value); a setting that fails for every value is not accepted by the start command"""
        rs = [r for r in rs if r["status"] != "budget"]
        ok = [r for r in rs if r["status"] == "ok"]
        return any(set(r["tools"]) != B for r in ok) or (0 < len(ok) < len(rs))
    responsive = [k for k in plan if responds(results[k].values())]
    res["accepted_by_no_start"] = [k for k in plan if results[k] and all(r["status"] not in ("ok", "budget") for r in results[k].values())]
    # phase 2: every candidate value of a responsive setting; settings whose list already gained go first
    order = sorted(responsive, key=lambda k: -max(len(set(r["tools"]) - B) if r["status"] == "ok" else 0 for r in results[k].values()))
    jobs = [(k, v) for k in order for v, _ in plan[k] if v not in results[k]]
    with cf.ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(run, *cfg(settings[k], v)): (k, v) for k, v in jobs}
        for f in cf.as_completed(futs):
            k, v = futs[f]
            results[k][v] = f.result()

    # phase 3: per switch, the joined values (all tool names; all group values that gained)
    def gained(r):
        return set(r["tools"]) - B if r["status"] == "ok" else set()
    extra_jobs = []
    for k in responsive:
        g = {v: gained(r) for v, r in results[k].items() if gained(r)}
        if not g:
            continue
        src = dict(plan[k])
        if any(src.get(v, "").startswith("removed-name") for v in g):        # which single names come back
            back = sorted(set().union(*g.values()) & set(removed_all))
            extra_jobs += [(k, n) for n in back[:3]]
            extra_jobs.append((k, ",".join(sorted(B | set(removed_all)))))     # list replaces the default: keep it
        extra_jobs.append((k, CONTROL))                                       # what an unknown value does
    with cf.ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(run, *cfg(settings[k], v)): (k, v) for k, v in extra_jobs if v not in results[k]}
        for f in cf.as_completed(futs):
            k, v = futs[f]
            results[k][v] = f.result()
    # phase 4: join of every value the server recognises (its list differs from the unknown value's list), so
    # that groups already on by default are kept when a list replaces the default
    join_jobs = []
    for k in responsive:
        src = dict(plan[k])
        ctrl = results[k].get(CONTROL)
        if not ctrl or not any(gained(r) for r in results[k].values()):
            continue
        ctrl_tools = set(ctrl["tools"]) if ctrl["status"] == "ok" else None
        valid = [v for v, r in results[k].items() if r["status"] == "ok" and r["tools"] and set(r["tools"]) != ctrl_tools
                 and v != CONTROL and "," not in v and v in src
                 and not src[v].startswith(("removed-name", "generic", "bare-flag"))]
        if len(valid) > 1:
            join_jobs.append((k, ",".join(valid)))
    with cf.ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(run, *cfg(settings[k], v)): (k, v) for k, v in join_jobs if v not in results[k]}
        for f in cf.as_completed(futs):
            k, v = futs[f]
            results[k][v] = f.result()

    # --- classify
    removed_set = set(removed_all)
    switches, tool_rows = [], [{"server": sid, "version": sb.version, "label": "default", "env": {}, "args": [],
                                "status": "ok", "network": base.get("network"), "tools": sorted(B)}]
    for k in responsive:
        s = settings[k]
        src = dict(plan[k])
        ctrl = results[k].get(CONTROL)
        ctrl_tools = set(ctrl["tools"]) if ctrl and ctrl["status"] == "ok" and gained(ctrl) else None
        vals = {v: r for v, r in results[k].items() if gained(r) and v != CONTROL}
        if not vals:
            continue
        per_tool = any(v in removed_set and v in gained(r) for v, r in vals.items())
        def lost(v):
            return len(B - set(vals[v]["tools"]))
        best = max(vals, key=lambda v: (len(gained(vals[v]) & removed_set), -lost(v), len(gained(vals[v])),
                                        -(["all", "*", "(bare)", "true", "1"] + [v]).index(v)))
        union = set().union(*(gained(r) for r in vals.values()))
        all_value = best if gained(vals[best]) >= union else None
        if ctrl_tools is not None and all_value not in ("all", "*", "true", "1", "(bare)"):
            tied = [v for v in ("all", "*") if v in vals and set(vals[v]["tools"]) == set(vals[all_value]["tools"])]
            all_value = tied[0] if tied else all_value
        # a group is a value whose list differs from the default and from what an unknown value loads
        groups = sorted(v for v in vals if v != all_value and "," not in v and v not in removed_set
                        and src.get(v) not in ("generic", "bare-flag") and not v.startswith("*")
                        and (ctrl_tools is None or set(vals[v]["tools"]) != ctrl_tools))
        entry = {"kind": "env" if s["kind"] == "env" else "arg"}
        if s["kind"] == "env":
            entry["key"] = s["name"]
        else:
            entry["flag"] = s["name"]
            entry["args"] = [s["name"]] if all_value == "(bare)" else [s["name"], "{value}"]
        entry.update({"all": all_value if all_value != "(bare)" else "", "groups": groups, "per_tool": per_tool, "join": ","})
        brought = sorted(union & removed_set)
        info = {"setting": k, "spec": entry, "unknown_value_loads": None if ctrl is None else
                ("default" if ctrl["status"] == "ok" and not gained(ctrl) else
                 ("fails to start" if ctrl["status"] != "ok" else f"{len(gained(ctrl))} more tools")), "found_by": sorted(sources[k]), "history_updates": hist_count[k],
                "evidence": sorted(settings[k]["evidence"]), "files": sorted(settings[k]["files"])[:8],
                "values_gaining": {v: {"gained": len(gained(r)), "lost": len(B - set(r["tools"])), "removed_back": sorted(gained(r) & removed_set),
                                       "source": src.get(v, "joined")} for v, r in vals.items()},
                "removed_back": brought, "other_gained": sorted(union - removed_set)}
        switches.append(info)
        for v, r in vals.items():
            env, args = cfg(s, v)
            label = "all" if v == all_value else v
            tool_rows.append({"server": sid, "version": sb.version, "label": label, "setting": k, "env": env, "args": args,
                              "status": r["status"], "network": r["network"], "tools": r["tools"]})
    switches.sort(key=lambda x: (-len(x["removed_back"]), -len(x["other_gained"])))
    res.update(status="ok", switches=switches, primary=switches[0]["spec"] if switches else None,
               starts=len(used) + 1, starts_new=n_starts[0],
               settings_tested=len(chosen), responsive=responsive,
               candidates_log=[{"setting": k, "sources": sorted(sources[k]), "history": hist_count[k],
                                "evidence": sorted(settings[k]["evidence"]),
                                "values": [{"value": v, "source": src,
                                            **({"status": results[k][v]["status"], "gained": len(gained(results[k][v])),
                                                "lost": len(B - set(results[k][v]["tools"])) if results[k][v]["status"] == "ok" else None}
                                               if v in results[k] else {"tested": False})} for v, src in plan[k]]}
                               for k in chosen],
               removed_back=sorted(set().union(*[set(x["removed_back"]) for x in switches]) if switches else set()),
               seconds=round(time.time() - t0))
    with open(os.path.join(OUT, "servers", slug(sid) + ".tools.jsonl"), "w") as f:
        for r in tool_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return finish(res, out_path)


def finish(res, out_path):
    json.dump(res, open(out_path, "w"), indent=1, ensure_ascii=False, default=sorted)
    row = {"server": res["server"], "stage": res["stage"], "status": res.get("status"),
           "candidates": res.get("candidates_total"), "candidates_history": res.get("candidates_history"),
           "settings_tested": res.get("settings_tested"), "starts": res.get("starts"),
           "verified": [x["setting"] for x in res.get("switches") or []],
           "removed_names": len(res.get("removed_names") or []), "removed_back": len(res.get("removed_back") or []),
           "seconds": res.get("seconds")}
    with open(os.path.join(OUT, "progress.jsonl"), "a") as f:
        f.write(json.dumps(row) + "\n")
    log("done", json.dumps(row))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("servers", nargs="*")
    ap.add_argument("--all-with-drops", action="store_true")
    ap.add_argument("--skip", nargs="*", default=[])
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--stage", default="stage1")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", help="output folder (read at import time, see OUT)")
    a = ap.parse_args()
    for p in FORBIDDEN:                                             # independence: none of these is an input
        assert all(p not in s for s in a.servers)
    sids = a.servers
    if a.all_with_drops:
        sids = [s for s in versions if drop_updates(s) and s not in a.skip]
    for sid in sids:
        try:
            discover(sid, a.workers, a.force, a.stage)
        except Exception as e:  # noqa: BLE001
            log("error", sid, repr(e))
            finish({"server": sid, "stage": a.stage, "status": "error", "error": repr(e)[:500]},
                   os.path.join(OUT, "servers", slug(sid) + ".json"))


if __name__ == "__main__":
    main()
