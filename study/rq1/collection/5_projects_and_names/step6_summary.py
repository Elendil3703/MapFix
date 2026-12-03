"""Paper Section 3, Step 5 (name extraction, part 5): statistics of the extracted tool names, and the list
of stale tool names before the filter of step6_loaded.py (step6_stale_refs.jsonl, staged as
study/rq1/data/stale_tool_names_unfiltered.jsonl). Labels: study/rq1/data/labels/tool_names_in_text/.

Unit: the (server, project) pair of the project sample (a project in the paper). A pair counts at a
position when it has a named reference there (a whole-server pattern such as
mcp__<alias>__* names no tool and is counted apart). A structured reference
counts as found; a bare tool name ("prose") counts only when its item was coded
"yes" (agreement of the two coders, else the adjudicator). Position "other"
(keys no agent reads) is left out.

Agent of a file: by its folder (.claude → Claude Code, .cursor → Cursor,
.github/.vscode → VS Code, .codex/.agents → Codex, .opencode/opencode.json →
OpenCode, MCP config by its name, CLAUDE.md → Claude Code); files several
agents read (AGENTS.md, SKILL.md outside those folders) are "shared".

Stale: the referenced tool is not in the server's newest version; a pair whose
only stale references are bare names counts when its stale item was coded
"yes". A bare name at a position that also holds a structured reference of the
pair has no prose item; it does not add to the named counts, and as a stale
reference it counts only when the pair's stale item was built from such names
(the pair has no other stale reference) and coded "yes". Only hidden: every stale tool of the pair was deleted in RQ1 but its
name is still in the new code (behind an option; rq1_hidden.jsonl). A third coder (another model) codes a random 150 prose items as a
check. Floating:
the pair's MCP configuration does not fix an exact version (no version,
@latest, a range, or a remote server), so the newest version is what it runs.

Writes step6_stats.json, step6_stale_refs.jsonl (every stale reference that counts) and
logs/step6_agreement.txt.
Usage: python3 step6_summary.py DATA_DIR CODES_DIR ITEMS STALE_ITEMS   (Python 3.10+)
"""
import collections, glob, json, os, sys

data, codes, items_path, stale_path = sys.argv[1:5]
AGENTS = ["claude", "cursor", "vscode", "codex", "opencode", "shared"]
POS = ["allow", "ask", "deny", "hook", "tool_list", "allowed_tools", "ci", "text"]


def agent_of(r):
    p = "/" + r["path"]
    for k, a in (("/.claude/", "claude"), ("/.cursor/", "cursor"), ("/.cursorrules", "cursor"),
                 ("/.github/", "vscode"), ("/.vscode/", "vscode"), ("/.codex/", "codex"), ("/.agents/", "codex"),
                 ("/.opencode/", "opencode"), ("/opencode.json", "opencode"), ("/.mcp.json", "claude"),
                 ("/CLAUDE.md", "claude"), ("/CLAUDE.local.md", "claude")):
        if k in p:
            return a
    return "shared"


def load(pattern):
    d = {}
    for p in sorted(glob.glob(os.path.join(codes, pattern))):
        for line in open(p):
            if line.strip():
                r = json.loads(line)
                d[r["id"]] = r
    return d


def kappa(a, b):
    n = len(a)
    po = sum(x == y for x, y in zip(a, b)) / n
    ca, cb = collections.Counter(a), collections.Counter(b)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / n / n
    return round(po, 3), round((po - pe) / (1 - pe), 3) if pe < 1 else None


def final_codes(a_pat, b_pat, adj_name):
    a, b = load(a_pat), load(b_pat)
    adj = load(adj_name)
    ids = sorted(a)
    final = {}
    for i in ids:
        if a[i]["code"] == b[i]["code"] and a[i]["code"] != "unclear":
            final[i] = a[i]["code"]
        else:
            final[i] = adj[i]["code"]
    po, k = kappa([a[i]["code"] for i in ids], [b[i]["code"] for i in ids])
    return final, {"items": len(ids), "agreement": po, "kappa": k, "disputed": sum(a[i]["code"] != b[i]["code"] or a[i]["code"] == "unclear" for i in ids),
                   "final": dict(collections.Counter(final.values()))}, a, b, adj


prose_final, prose_agree, *_ = final_codes("a_batch_*.jsonl", "b_batch_*.jsonl", "adjudicated_prose.jsonl")
stale_final, stale_agree, *_ = final_codes("a_stale*.jsonl", "b_stale*.jsonl", "adjudicated_stale*.jsonl")
stale_items = {}
for line in open(stale_path):
    it = json.loads(line)
    stale_items[(it["server"], it["repo"])] = stale_final[it["id"]] == "yes"
check = load("check_prose.jsonl")
check_ids = sorted(check)
out_final, out_agree, oa, ob, oadj = final_codes("a_outside.jsonl", "b_outside.jsonl", "adjudicated_outside.jsonl")
yes_items = set()
for line in open(items_path):
    it = json.loads(line)
    if prose_final[it["id"]] == "yes":
        yes_items.add((it["server"], it["repo"], it["position"]))

sample = [json.loads(l) for l in open(os.path.join(data, "sample_projects.jsonl"))]
pin = {(p["server"], p["repo"]): p["pin"] for p in sample}
cell = collections.defaultdict(set)          # (position, agent) -> pairs
stale_cell = collections.defaultdict(set)
any_pairs, wild_pairs, stale_pairs, prose_stale = set(), set(), set(), set()
stale_rows = []
by_server = collections.defaultdict(set)
rows = [json.loads(l) for l in open(os.path.join(data, "step6_positions.jsonl"))]
struct = collections.defaultdict(set)
for r in rows:
    if r["tool"] != "*" and r["form"] != "prose":
        struct[(r["server"], r["repo"])].update(r["positions"])
for r in rows:
    pair = (r["server"], r["repo"])
    for p in r["positions"]:
        if p == "other":
            continue
        if r["tool"] == "*":
            wild_pairs.add(pair)
            continue
        beside = r["form"] == "prose" and (pair + (p,)) not in yes_items
        if beside and p not in struct[pair]:
            continue
        a = agent_of(r)
        p = "ci" if p == "ci_deny" else p
        if not beside:
            cell[(p, a)].add(pair)
            any_pairs.add(pair)
            by_server[r["server"]].add(pair)
        if not r["in_latest"]:
            (prose_stale if r["form"] == "prose" else stale_pairs).add(pair)
            stale_rows.append((p, a, pair, r["form"] == "prose", beside, r["tool"], r["path"], r["alias"]))


sel = json.load(open(os.path.join(data, "server_list.json")))
package_of = {x["server"]: x["package"] for x in sel["remote"]}
rq1_class = {(r["server"], r["tool"]): r["class"] for r in map(json.loads, open(os.path.join(data, "rq1_coded.jsonl")))}
rq1_in_code = {(r["server"], r["tool"]): r["in_new_code"] for r in map(json.loads, open(os.path.join(data, "rq1_hidden.jsonl")))}
stale_tools = collections.defaultdict(set)
stale_refs = []
shown = {x[2] for x in stale_rows if not x[4]}       # pairs with a stale reference other than beside names
for p, a, pair, is_prose, beside, tool, path, alias in stale_rows:
    if not is_prose or (not beside and (pair in stale_pairs or stale_items.get(pair))) or \
            (beside and pair not in shown and stale_items.get(pair)):
        stale_cell[(p, a)].add(pair)
        stale_tools[pair].add(tool)
        stale_refs.append({"server": pair[0], "repo": pair[1], "position": p, "agent": a, "path": path,
                           "alias": alias, "tool": tool, "prose": is_prose, "pin": pin[pair]})


def only_hidden(pair):
    """every stale tool was deleted (1→0) in RQ1 but its name is still in the new code."""
    sid = package_of.get(pair[0], pair[0])
    return all(rq1_class.get((sid, t)) == "1→0" and rq1_in_code.get((sid, t)) for t in stale_tools[pair])
stale_all = set().union(*stale_cell.values()) if stale_cell else set()


def table(c):
    t = {p: {a: len(c[(p, a)]) for a in AGENTS} for p in POS}
    for p in POS:
        t[p]["all"] = len(set().union(*(c[(p, a)] for a in AGENTS)))
    t["any"] = {a: len(set().union(*(c[(p, a)] for p in POS))) for a in AGENTS}
    t["any"]["all"] = len(set().union(*c.values())) if c else 0
    return t


config_pairs = set().union(*(cell[(p, a)] for p in POS if p != "text" for a in AGENTS))
floating = lambda ps: sum(pin[x] != "exact" for x in ps)
idx = [json.loads(l) for l in open(os.path.join(data, "step6_index.jsonl"))]
stats = {
    "sample_pairs": len(sample),
    "files_downloaded": sum(r["fetched"] for r in idx),
    "pairs_named": len(any_pairs),
    "pairs_named_share": round(100 * len(any_pairs) / len(sample), 1),
    "pairs_config": len(config_pairs),
    "pairs_text_only": len(any_pairs - config_pairs),
    "pairs_wildcard_only": len(wild_pairs - any_pairs),
    "pairs_wildcard_any": len(wild_pairs),
    "servers_with_pairs": len(by_server),
    "table": table(cell),
    "stale": {"pairs": len(stale_all), "pairs_share_of_named": round(100 * len(stale_all) / len(any_pairs), 1),
              "pairs_floating": floating(stale_all),
              "pairs_only_hidden": sum(only_hidden(x) for x in stale_all), "pairs_structured": len(stale_pairs),
              "pairs_prose_candidates": len(prose_stale - stale_pairs), "pairs_prose_confirmed": sum(stale_items.values()),
              "table": table(stale_cell),
              "floating_table": {p: floating(set().union(*(stale_cell[(p, a)] for a in AGENTS))) for p in POS},
              "floating_by_pin": dict(collections.Counter(pin[x] for x in stale_all))},
    "stale_coding": stale_agree,
    "check_coder": {"items": len(check_ids), "agree_with_final": round(sum(check[i]["code"] == prose_final[i] for i in check_ids) / max(1, len(check_ids)), 3),
                    "kappa_with_final": kappa([check[i]["code"] for i in check_ids], [prose_final[i] for i in check_ids])[1] if check_ids else None},
    "prose_coding": prose_agree,
    "outside_coding": out_agree,
    "outside_yes": sorted(oadj.get(i, oa[i]).get("path", "") for i, c in out_final.items() if c == "yes"),
}
json.dump(stats, open(os.path.join(data, "step6_stats.json"), "w"), indent=1, ensure_ascii=False)
with open(os.path.join(data, "step6_stale_refs.jsonl"), "w") as f:
    for r in stale_refs:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
os.makedirs(os.path.join(data, "logs"), exist_ok=True)
open(os.path.join(data, "logs", "step6_agreement.txt"), "w").write(
    f"prose items: {json.dumps(prose_agree)}\nstale items: {json.dumps(stale_agree)}\noutside items: {json.dumps(out_agree)}\n"
    f"check coder on prose items: {json.dumps(stats['check_coder'])}\n")
print(json.dumps({k: v for k, v in stats.items() if k != "table"}, indent=1, ensure_ascii=False))
