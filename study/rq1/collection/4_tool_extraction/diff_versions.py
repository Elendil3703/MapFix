"""Paper Section 3, Step 4 (tool extraction), part 3: list the tool changes between consecutive successfully probed
versions of each server, along its main release line (see latest_line: the
longest run of versions whose numbers increase with publication time;
backported patches and one-off version numbers are skipped).

Failed versions are skipped, so a failure never shows up as a removed tool.
Change kinds (one row per tool and kind):
  tool_added, tool_removed      name present in only one of the two versions
  description_changed           same name, different description text
  param_added, param_removed    property of inputSchema present in only one
  param_required, param_optional  property became required / no longer required
  param_type_repr / _widened / _narrowed / _invalid / _changed
                                same property, accepted JSON types written differently, made wider
                                or narrower (an integer counts as a number), set to or back from a
                                type JSON Schema does not define, or otherwise changed
  schema_other_changed          inputSchema differs in another way (descriptions, enums, ...)
  annotations_changed           tool annotations differ
Renames are not inferred here; RQ1 codes them from the added/removed pairs.

Writes tool_changes.jsonl and version_pairs.jsonl (published as dataset/tool_changes.jsonl and
dataset/updates.jsonl; one row per compared pair;
comparable=false when the two versions were probed in different directories).
Usage: python3 diff_versions.py DATA_DIR
"""
import glob, json, os, sys

data = sys.argv[1]
versions = json.load(open(os.path.join(data, "versions.json")))


def slug(sid):
    import re
    return re.sub(r"[^\w.-]+", "_", sid)


def semver(v):
    return tuple(int(x) for x in v.lstrip("v").split("."))


def latest_line(vs):
    """The main release line: the longest sequence of versions whose numbers increase with
    publication time. npm points `latest` at the most recent publish by default, so an
    unpinned project follows publication order; this drops what it would not have installed:
    patches to older lines published with another tag (e.g. Angular 19.x after 20.x), and
    one-off numbers such as a mistaken 26.0.0 or a squatted 1.0.0 under a reused name.
    vs must be sorted by publication time."""
    nums = [semver(v.get("install", v["version"])) for v in vs]
    best, prev = [1] * len(vs), [-1] * len(vs)
    for i in range(len(vs)):
        for j in range(i):
            # an "as of" point (versions.py TIMELINE_DEPS) re-installs the newest server version,
            # so it may repeat the previous number
            rising = nums[j] < nums[i] or ("install" in vs[i] and nums[j] <= nums[i])
            if rising and best[j] + 1 > best[i]:
                best[i], prev[i] = best[j] + 1, j
    i = max(range(len(vs)), key=lambda k: (best[k], k)) if vs else -1
    out = set()
    while i >= 0:
        out.add(vs[i]["version"])
        i = prev[i]
    return out


def props(t):
    s = t.get("inputSchema") or {}
    return s.get("properties") or {}, set(s.get("required") or [])


JSON_TYPES = {"string", "number", "integer", "boolean", "object", "array", "null"}


def types(p):
    """The set of JSON types a property accepts, whether written as type: X, type: [X, Y]
    or anyOf/oneOf alternatives; "any" when nothing restricts it."""
    if not isinstance(p, dict):
        return frozenset({"any"})
    out = set()
    t = p.get("type")
    out |= set(t) if isinstance(t, list) else ({t} if isinstance(t, str) else set())
    for alt in (p.get("anyOf") or []) + (p.get("oneOf") or []):
        out |= types(alt) - {"any"}
    return frozenset(out or {"any"})


def type_change(a, b):
    """None if the accepted types are equal; else repr / widened / narrowed / invalid / changed."""
    ta, tb = types(a), types(b)
    if ta == tb:
        return "repr" if json.dumps([a.get("type"), a.get("anyOf"), a.get("oneOf")], sort_keys=True) != \
            json.dumps([b.get("type"), b.get("anyOf"), b.get("oneOf")], sort_keys=True) else None
    if (ta | tb) - JSON_TYPES - {"any"}:
        return "invalid"  # set to or back from a type JSON Schema does not define (azuremcp.models.authmethod)

    def expand(t):  # an integer is a number
        return t | {"integer"} if "number" in t else t
    ea, eb = expand(ta), expand(tb)
    if "any" in tb or ea < eb:
        return "widened"
    if "any" in ta or eb < ea:
        return "narrowed"
    return "changed"


def strip_desc(x):
    """inputSchema without description texts, to tell wording edits from structural ones."""
    if isinstance(x, dict):
        return {k: strip_desc(v) for k, v in x.items() if k != "description"}
    if isinstance(x, list):
        return [strip_desc(v) for v in x]
    return x


def diff(a, b):
    out = []
    ta, tb = {t["name"]: t for t in a}, {t["name"]: t for t in b}
    out += [("tool_added", n, None) for n in sorted(set(tb) - set(ta))]
    out += [("tool_removed", n, None) for n in sorted(set(ta) - set(tb))]
    for n in sorted(set(ta) & set(tb)):
        x, y = ta[n], tb[n]
        if (x.get("description") or "") != (y.get("description") or ""):
            out.append(("description_changed", n, None))
        (px, rx), (py, ry) = props(x), props(y)
        out += [("param_added", n, p) for p in sorted(set(py) - set(px))]
        out += [("param_removed", n, p) for p in sorted(set(px) - set(py))]
        both = set(px) & set(py)
        out += [("param_required", n, p) for p in sorted((ry - rx) & both)]
        out += [("param_optional", n, p) for p in sorted((rx - ry) & both)]
        for p in sorted(both):
            tc = type_change(px[p], py[p])
            if tc:
                out.append((f"param_type_{tc}", n, p))
        structural = {k for k, tool, _ in out if tool == n}
        if not any(k.startswith(("param_added", "param_removed", "param_required", "param_optional", "param_type"))
                   for k in structural) \
                and x.get("inputSchema") != y.get("inputSchema"):
            out.append(("schema_other_changed", n, "wording" if strip_desc(x.get("inputSchema")) == strip_desc(y.get("inputSchema")) else "structure"))
        if (x.get("annotations") or {}) != (y.get("annotations") or {}):
            out.append(("annotations_changed", n, None))
    return out


changes = open(os.path.join(data, "tool_changes.jsonl"), "w")
pairs = open(os.path.join(data, "version_pairs.jsonl"), "w")
for sid, vs in versions.items():
    path = os.path.join(data, "tools", slug(sid) + ".jsonl")
    if not os.path.exists(path):
        continue
    best = {}
    for line in open(path):
        r = json.loads(line)
        if r["status"] == "ok" or r["version"] not in best:
            best[r["version"]] = r
    ok_vs = [v for v in vs if best.get(v["version"], {}).get("status") == "ok"]
    line = latest_line(ok_vs)  # computed over versions that run as MCP servers
    ok = [best[v["version"]] for v in ok_vs if v["version"] in line]
    for a, b in zip(ok, ok[1:]):
        d = diff(a["tools"], b["tools"])
        skipped = sum(1 for v in vs if a["published"] < v["published"] < b["published"] and v["version"] in line)
        pairs.write(json.dumps({"server": sid, "from": a["version"], "to": b["version"], "from_date": a["published"],
                                "to_date": b["published"], "skipped_between": skipped, "n_from": len(a["tools"]),
                                "n_to": len(b["tools"]), "n_changes": len(d),
                                "network": sorted({str(a.get("network")), str(b.get("network"))}),
                                # probed in different working directories (fixture vs plain): differences
                                # may come from the directory, so these pairs are left out of change counts
                                "comparable": a.get("context") == b.get("context")}) + "\n")
        for kind, tool, detail in d:
            changes.write(json.dumps({"server": sid, "from": a["version"], "to": b["version"], "to_date": b["published"],
                                      "kind": kind, "tool": tool, "detail": detail}) + "\n")
print("done")
