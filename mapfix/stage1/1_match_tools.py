"""MapFix Stage 1, Steps 1 to 3: rule-based matching, description matching and drift category assignment.

For every update (two consecutive releases of a server) that removes tools, this script decides where each removed
tool went, with no generative model. The result is one *mapping* per removed tool: its drift category and its
replacement tools in the new release.

Evidence, in order of weight:
  1. Rules (Step 1). Four threshold-free rules come first; the first rule that applies wins. Each rule is dropped
     when the two descriptions are clearly unrelated (cosine similarity below 0.60).
     option     all words of an option value appear in the old name, and the rest of the old name shares a word
                with the new tool's name (browser_tab_new -> browser_tabs action=new)
     mention    a new tool's description names the old tool, for identifier-like names only
                (Serena's serena_repl lists find_symbol, write_memory, ...)
     namespace  every word of a new tool's name appears in the old name (azmcp_aks_cluster_list -> aks)
     extension  every word of the old name appears in an added tool's longer name (clean -> clean_project,
                clean_workspace). An added tool belongs to the longest removed name it extends, and a removed tool
                links to every such tool whose description is within 0.05 of the closest one, so one removed tool
                can have several replacement tools (a split).
  2. Description matching (Step 2). Cosine similarity of sentence embeddings (BAAI/bge-small-en-v1.5 via fastembed)
     plus a smaller bonus for name-token overlap (split on _ - . camelCase, light plural stemming). Each candidate is
     either a whole new tool (its description) or one option of a dispatch parameter (enum value or listed option of
     action/method/operation/...; text = tool description + option line). A removed tool links to its best candidate
     if the score passes a threshold; a tool whose name did not change is a candidate too, with a stricter threshold.
     Full replacement: when no tool keeps its name across the update and the added tools are at most half as many as
     the removed ones, the tool list was redesigned into fewer tools. The link threshold then drops to tau_rep, and
     every added tool that no removed tool reached links back to the removed tool most like it (a regroup).
  3. Drift category assignment (Step 3). Connected components over removed tools and replacement tools give the
     category: 1->1 rename, n->1 merge, 1->n split, n->m regroup, no link 1->0 deletion.

Thresholds. The defaults below (tau 0.78, w_name 0.1, tau_unch 0.96, tau_rep 0.5) are the values selected on the
labeled removed tools of sample B (all servers together); study/rq4/table_accuracy/evaluate_matching.py reruns that
selection and the leave-one-server-out evaluation.

Updates processed: every update in dataset/tool_changes.jsonl with a `tool_removed` row, except the updates that
dataset/updates.jsonl marks as not comparable (the two releases were started in different working directories).

Inputs (public layout): dataset/tool_lists/*.jsonl.gz, dataset/tool_changes.jsonl, dataset/updates.jsonl.
Output: one JSON line per removed tool: server, from, to, tool, pred (drift category), targets, options.
The embeddings of all descriptions are cached in CACHE_DIR/fate_emb.npz and the model in CACHE_DIR/models/
(fastembed downloads the model on the first run).

Usage (from the repo root, Python 3.11+ with the packages in requirements.txt):
  python mapfix/stage1/1_match_tools.py dataset CACHE_DIR mapfix/stage1/data/mappings.jsonl
"""
import collections, gzip, json, os, re, sys
import numpy as np

CLASSES = ["1→1", "n→1", "1→n", "n→m", "1→0"]
DISPATCH = {"action", "method", "operation", "command", "op", "mode", "intent", "type", "kind", "subcommand"}
THRESHOLDS = {"tau": 0.78, "w_name": 0.1, "tau_unch": 0.96, "tau_rep": 0.5}


def slug(sid):
    return re.sub(r"[^\w.-]+", "_", sid)


def stem(t):
    return t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t


def ntok(n):
    n = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", n or "")
    return {stem(t) for t in re.split(r"[_\-.\s/:]+", n.lower()) if t}


def jac(a, b):
    return len(a & b) / len(a | b) if a | b else 0.0


def options(tool):
    """(option value, option text) pairs for dispatch-like parameters of a tool."""
    props = (tool.get("inputSchema") or {}).get("properties") or {}
    out = []
    for p, s in props.items():
        if not isinstance(s, dict):
            continue
        desc = s.get("description") or ""
        vals = [v for v in (s.get("enum") or []) if isinstance(v, str)]
        for k in ("oneOf", "anyOf"):
            vals += [o.get("const") for o in s.get(k) or [] if isinstance(o, dict) and isinstance(o.get("const"), str)]
        if not vals and p.lower() in DISPATCH and desc:
            vals = re.findall(r"(?:^|\n)\s*(?:\d+[.)]|[-*•])\s*`?([a-z][a-z0-9_]*)`?\s*[-:–(]", desc)
        if len(set(vals)) < 2:
            continue
        lines = desc.splitlines()
        for v in dict.fromkeys(vals):
            line = next((l.strip() for l in lines if re.search(r"\b%s\b" % re.escape(v), l)), "")
            out.append((v, f"{v}: {line}" if line else v))
    return out


# ---------- load releases ----------
def load_tool_lists(data):
    """{(file slug, version): {tool name: tool}} for every release whose start succeeded."""
    best = {}
    tdir = os.path.join(data, "tool_lists")
    for f in sorted(os.listdir(tdir)):
        if f.endswith(".jsonl.gz"):
            with gzip.open(os.path.join(tdir, f), "rt") as fh:
                for line in fh:
                    r = json.loads(line)
                    if r["status"] == "ok":
                        best[(f[:-len(".jsonl.gz")], r["version"])] = {t["name"]: t for t in r.get("tools") or []}
    return best


def removal_updates(data):
    """Sorted (server, from, to) of the comparable updates that remove at least one tool."""
    not_comparable = {(u["server"], u["from"], u["to"]) for u in map(json.loads, open(os.path.join(data, "updates.jsonl")))
                      if u.get("comparable") is False}
    ups = {(r["server"], r["from"], r["to"]) for r in map(json.loads, open(os.path.join(data, "tool_changes.jsonl")))
           if r["kind"] == "tool_removed"}
    return sorted(ups - not_comparable)


# ---------- candidates, embeddings and rules ----------
FLOOR = 0.60  # a rule hit is dropped when the two descriptions are this unrelated


def word_in(word, text):
    return re.search(r"(?<![\w-])%s(?![\w-])" % re.escape(word), text) is not None


def prepare(best, pairs, cache_dir):
    """One entry per update: removed tools, candidates, similarity matrices and rule hits."""
    texts = {}

    def tid(text):
        text = (text or "").strip()[:2000] or "(no description)"
        return texts.setdefault(text, len(texts))

    P = []  # one entry per pair
    for s, f, t in pairs:
        A, B = best[(slug(s), f)], best[(slug(s), t)]
        removed = sorted(set(A) - set(B))
        added = sorted(set(B) - set(A))
        unchanged = sorted(set(A) & set(B))
        cands = []  # (tool, option or None, is_added, text id, name tokens, option tokens, description)
        for name in added + unchanged:
            tool = B[name]
            base = tool.get("description") or ""
            is_added = name in added
            cands.append((name, None, is_added, tid(base), ntok(name), set(), base.lower()))
            for v, line in options(tool):
                cands.append((name, v, is_added, tid(base[:300] + "\n" + line), ntok(name) | ntok(v), ntok(v), base.lower()))
        rem = [(r, tid(A[r].get("description")), ntok(r)) for r in removed]
        P.append({"key": (s, f, t), "removed": rem, "cands": cands})

    os.makedirs(cache_dir, exist_ok=True)
    emb_file = os.path.join(cache_dir, "fate_emb.npz")
    order = sorted(texts, key=texts.get)
    if os.path.exists(emb_file) and np.load(emb_file)["n"] == len(order):
        E = np.load(emb_file)["E"]
    else:
        from fastembed import TextEmbedding
        m = TextEmbedding("BAAI/bge-small-en-v1.5", cache_dir=os.path.join(cache_dir, "models"))
        E = np.array(list(m.embed(order, batch_size=64)), dtype=np.float32)
        E /= np.linalg.norm(E, axis=1, keepdims=True)
        np.savez(emb_file, E=E, n=len(order))

    # precompute per pair: description sim, name sim, and the threshold-free rules
    for p in P:
        R, C = p["removed"], p["cands"]
        nR, nC = len(R), len(C)
        d = np.zeros((nR, nC)); n = np.zeros((nR, nC))
        for i, (_, rt, rn) in enumerate(R):
            for j, c in enumerate(C):
                d[i, j] = float(E[rt] @ E[c[3]])
                n[i, j] = jac(rn, c[4])
        p["d"], p["n"] = d, n
        p["added"] = np.array([c[2] for c in C], bool)
        p["is_opt"] = np.array([c[1] is not None for c in C], bool)
        ctext = [c[6] for c in C]
        rules = {"option": [-1] * nR, "mention": [-1] * nR, "namespace": [-1] * nR}
        for i, (r, _, rn) in enumerate(R):
            ok = lambda j: d[i, j] >= FLOOR
            # option: every token of an option value appears in the old name; most specific option wins
            js = [j for j in range(nC) if C[j][5] and C[j][5] <= rn and C[j][2] and ok(j)
                  and (rn - C[j][5]) & ntok(C[j][0])]
            if js:
                rules["option"][i] = max(js, key=lambda j: (len(C[j][5]), d[i, j]))
            # mention: the candidate's description names the old tool (whole tools only)
            ident = re.search(r"[_\-0-9]|[a-z][A-Z]", r) is not None
            js = [j for j in range(nC) if ident and C[j][1] is None and C[j][2] and word_in(r.lower(), ctext[j])]
            if js:
                rules["mention"][i] = max(js, key=lambda j: d[i, j])
            # namespace: every token of a new tool's name appears in the old name (azmcp_aks_cluster_list -> aks)
            js = [j for j in range(nC) if C[j][1] is None and C[j][2] and C[j][4] and C[j][4] <= rn and ok(j)]
            if js:
                rules["namespace"][i] = max(js, key=lambda j: (len(C[j][4]), d[i, j]))
        p["rules"] = rules
        # extension rule: added whole tools whose name holds every word of a removed name; the longest such removed name owns it
        ext = [[] for _ in R]
        for j in range(nC):
            if C[j][1] is None and C[j][2]:
                sub = [i for i, (_, _, rn) in enumerate(R) if rn and rn < C[j][4] and d[i, j] >= FLOOR]
                if sub:
                    top = max(len(R[i][2]) for i in sub)
                    for i in sub:
                        if len(R[i][2]) == top:
                            ext[i].append(j)
        p["ext"] = ext
        p["no_unchanged"] = not any(not c[2] for c in C)
        p["n_added"] = len({c[0] for c in C if c[2]})
    return P


ALL_RULES = ("option", "mention", "namespace")


EXT_MARGIN, BACK_RATIO = 0.05, 0.5


def predict(p, tau, w_name, tau_unch, tau_rep=9.0, tau_back=0.86, rules=ALL_RULES, use_options=True, backward="none",
            compete="none", extension=True, replacement=True):
    """Mappings of one update: {removed name: (category, sorted replacement tools, sorted option values)}.
    The keyword arguments after tau_rep select the ablation variants of the evaluation; the defaults are MapFix."""
    R, C = p["removed"], p["cands"]
    if not R:
        return {}
    score = p["d"] + w_name * p["n"]
    if not use_options:
        score = np.where(p["is_opt"], -9, score)
    # full replacement: no tool keeps its name and the added tools are at most half as many as the removed ones
    redesigned = bool(replacement and C and p["no_unchanged"] and p["n_added"] <= BACK_RATIO * len(R))
    edges = collections.defaultdict(set)  # removed index -> set of (tool, option)
    by_score = {}  # removed index -> candidate reached by description score alone
    for i in range(len(R)):
        if not C:
            break
        hit = next((p["rules"][k][i] for k in rules if p["rules"][k][i] >= 0), -1)
        if hit >= 0:
            edges[i].add((C[hit][0], C[hit][1]))
            continue
        if extension and p["ext"][i]:
            top = max(p["d"][i, j] for j in p["ext"][i])
            for j in p["ext"][i]:
                if p["d"][i, j] >= top - EXT_MARGIN:
                    edges[i].add((C[j][0], None))
            continue
        j = int(np.argmax(score[i]))
        if score[i, j] >= (tau if C[j][2] else tau_unch) or (redesigned and score[i, j] >= tau_rep):
            edges[i].add((C[j][0], C[j][1]))
            by_score[i] = j
    if redesigned:
        claimed = {name for es in edges.values() for name, _ in es}
        for j in range(len(C)):
            if C[j][1] is None and C[j][0] not in claimed:
                i = int(np.argmax(score[:, j]))
                if score[i, j] >= tau_rep:
                    edges[i].add((C[j][0], None))
    if compete != "none":
        # a whole tool reached only by description score goes to the removed tool most like it;
        # the others take their next best free candidate, else keep the link ("loose") or lose it ("strict")
        taken = collections.defaultdict(list)
        for i, j in by_score.items():
            if C[j][1] is None:
                taken[C[j][0]].append(i)
        claimed = {name for es in edges.values() for name, _ in es}
        for name, idx in taken.items():
            if len(idx) < 2:
                continue
            idx.sort(key=lambda i: -score[i, by_score[i]])
            for i in idx[1:]:
                alt = [j for j in np.argsort(-score[i]) if C[j][0] not in claimed
                       and score[i, j] >= (tau if C[j][2] else tau_unch)]
                if alt:
                    edges[i] = {(C[alt[0]][0], C[alt[0]][1])}
                    claimed.add(C[alt[0]][0])
                elif compete == "strict":
                    edges[i] = set()
    if backward != "none" and C:
        claimed = {name for es in edges.values() for name, _ in es}
        for name in {c[0] for c in C if c[2]}:
            if backward == "unclaimed" and name in claimed:
                continue
            js = [j for j in range(len(C)) if C[j][0] == name and score[0, j] > -9]
            if not js:
                continue
            sub = score[:, js]
            i, k = np.unravel_index(int(np.argmax(sub)), sub.shape)
            if sub[i, k] >= tau_back:
                edges[int(i)].add((name, C[js[k]][1]))
    # connected components over removed tools and target tool names
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, es in edges.items():
        for name, _ in es:
            parent[find(("r", i))] = find(("t", name))
    comp = collections.defaultdict(lambda: [set(), set()])
    for i, es in edges.items():
        root = find(("r", i))
        comp[root][0].add(i)
        comp[root][1].update(name for name, _ in es)
    out = {}
    for i, (r, _, _) in enumerate(R):
        if not edges.get(i):
            out[r] = ("1→0", [], [])
            continue
        k, m = comp[find(("r", i))]
        cls = {(True, True): "1→1", (False, True): "n→1", (True, False): "1→n", (False, False): "n→m"}[
            (len(k) == 1, len(m) == 1)]
        out[r] = (cls, sorted({n for n, _ in edges[i]}), sorted({o for _, o in edges[i] if o}))
    return out


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    data, cache_dir, out_path = sys.argv[1:4]
    best = load_tool_lists(data)
    P = prepare(best, removal_updates(data), cache_dir)
    rows = []
    for p in P:
        for r, (cls, tg, opt) in predict(p, **THRESHOLDS).items():
            rows.append({"server": p["key"][0], "from": p["key"][1], "to": p["key"][2], "tool": r, "pred": cls,
                         "targets": tg, "options": opt})
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"{len(P)} updates, {len(rows)} removed tools:",
          dict(collections.Counter(r["pred"] for r in rows)), "->", out_path)


if __name__ == "__main__":
    main()
