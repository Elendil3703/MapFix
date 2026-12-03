"""Accuracy of MapFix Steps 1 to 3 (one update at a time) against the labels of sample B, and threshold selection.

Runs the matcher of mapfix/stage1/1_match_tools.py on every labeled update and compares each removed tool's drift
category with the label in dataset/removed_tools.jsonl (two labelers plus an adjudicator).

Thresholds are chosen by leave-one-server-out cross-validation: for each held-out server, the threshold combination
with the most correctly categorized removed tools on the other servers is applied to the held-out server, so no
server is scored with thresholds tuned on itself. Variants (ablations) are evaluated the same way:
  full                  MapFix (rules, extension and full-replacement rules, description matching)
  description_only      name-token bonus off (w_name = 0)
  single_target         no extension rule and no full-replacement rule
  no_extension_rule, no_replacement_rule, no_option_rule, no_mention_rule, no_namespace_rule
  no_rules              description matching alone (no rules of Step 1)        -> paper: "description matching alone"
  rules_only            rules of Step 1 alone (thresholds out of reach)       -> paper: "rule-based matching alone"
  with_backward_edges, compete_loose, compete_strict   alternatives that were not adopted

Counting: the paper counts servers (49), the dataset stores packages (45). A remote server has no history of its
own and uses the history of its operator's package (servers.json, `package`), so a labeled removed tool of such a
package is counted once for the package server and once for the remote server (weight 2). 851 labeled removed tools
give 930 removed tools of sample B.

Outputs (in OUT_DIR):
  matching_eval.json      metrics per variant (weighted), confusion matrices, thresholds chosen most often
  loso_thresholds.json    the thresholds chosen for each held-out server, per variant
  loso_mappings.jsonl     per removed tool: the full variant's leave-one-server-out mapping and the label
                          (input of evaluate_chaining.py)
  variant_mappings.jsonl  per variant and removed tool: the leave-one-server-out category and replacement tools
It also prints the threshold combination chosen on all servers together, which is the default of 1_match_tools.py.

Usage (from the repo root; needs the packages of mapfix/stage1/requirements.txt; takes several minutes):
  python study/rq4/table_accuracy/evaluate_matching.py dataset CACHE_DIR study/rq4/table_accuracy/data
"""
import collections, importlib.util, itertools, json, os, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location(
    "match_tools", os.path.join(HERE, "..", "..", "..", "mapfix", "stage1", "1_match_tools.py"))
M = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(M)

data, cache_dir, out_dir = sys.argv[1:4]
os.makedirs(out_dir, exist_ok=True)

coded = [json.loads(l) for l in open(os.path.join(data, "removed_tools.jsonl"))]
pairs = sorted({(c["server"], c["from"], c["to"]) for c in coded})
assert pairs == M.removal_updates(data), "labeled updates differ from the updates 1_match_tools.py processes"
truth = {(c["server"], c["from"], c["to"], c["tool"]): c for c in coded}
# counted per server (49 servers): a package history shared by a remote server and its package server counts once
# for each, so each labeled tool is weighted by the servers sharing its history
_sel = json.load(open(os.path.join(data, "servers.json")))
_hist = {x["server"]: x["server"] for x in _sel["local"]} | {x["server"]: x["package"] for x in _sel["remote"]}
WEIGHT = collections.Counter(_hist.values())

P = M.prepare(M.load_tool_lists(data), pairs, cache_dir)
predict = M.predict


def evaluate(preds):
    n = ok_cls = ok_tgt = succ_tp = succ_fn = succ_fp = succ_tn = 0
    conf = collections.Counter()
    for (s, f, t), pr in preds:
        for r, (cls, tg, _) in pr.items():
            c = truth[(s, f, t, r)]
            w = WEIGHT[s]
            n += w
            conf[(c["class"], cls)] += w
            ok_cls += w * (c["class"] == cls)
            ok_tgt += w * (c["class"] == cls and set(c["targets"] or []) == set(tg))
            gt, pd = c["class"] != "1→0", cls != "1→0"
            succ_tp += w * (gt and pd); succ_fn += w * (gt and not pd); succ_fp += w * (pd and not gt); succ_tn += w * (not gt and not pd)
    return {"n": n, "class_acc": ok_cls / n, "class_and_target_acc": ok_tgt / n,
            "successor_recall": succ_tp / (succ_tp + succ_fn), "successor_precision": succ_tp / (succ_tp + succ_fp),
            "removed_recall": succ_tn / (succ_tn + succ_fp), "confusion": conf}


GRID = {"tau": [round(x, 2) for x in np.arange(0.74, 0.92, 0.02)], "w_name": [0.0, 0.1, 0.2],
        "tau_unch": [0.88, 0.92, 0.96, 9.0], "tau_rep": [0.5, 0.6, 9.0]}


def loso(variant, grid):
    """Leave-one-server-out: tune on other servers by class accuracy, predict the held-out server."""
    servers = sorted({p["key"][0] for p in P})
    combos = list(itertools.product(*grid.values()))
    # accuracy of every combo on every server, computed once
    acc = {}
    for combo in combos:
        kw = dict(zip(grid, combo))
        for p in P:
            pr = predict(p, **kw, **variant)
            good = sum(truth[p["key"] + (r,)]["class"] == v[0] for r, v in pr.items())
            acc[(combo, p["key"])] = (good, len(pr))
    preds, chosen = [], {}
    for s in servers:
        def train(combo):
            return sum(acc[(combo, p["key"])][0] for p in P if p["key"][0] != s)
        combo = max(combos, key=train)
        chosen[s] = dict(zip(grid, combo))
        preds += [(p["key"], predict(p, **chosen[s], **variant)) for p in P if p["key"][0] == s]
    return preds, chosen


results, thresholds = {}, {}
variants = {
    "full": {},
    "description_only": {},                              # w_name fixed to 0 below
    "single_target": {"extension": False, "replacement": False},
    "no_extension_rule": {"extension": False},
    "no_replacement_rule": {"replacement": False},
    "no_rules": {"rules": (), "extension": False},        # embeddings and thresholds only
    "rules_only": {},                                     # step 1 alone: thresholds set out of reach below
    "no_option_rule": {"rules": ("mention", "namespace")},
    "no_mention_rule": {"rules": ("option", "namespace")},
    "no_namespace_rule": {"rules": ("option", "mention")},
    "with_backward_edges": {"backward": "unclaimed", "tau_back": 0.86},
    "compete_loose": {"compete": "loose"},
    "compete_strict": {"compete": "strict"},
}
vrows = open(os.path.join(out_dir, "variant_mappings.jsonl"), "w")
for name, var in variants.items():
    grid = dict(GRID)
    if name == "description_only":
        grid["w_name"] = [0.0]
    if name in ("single_target", "no_replacement_rule"):
        grid["tau_rep"] = [9.0]
    if name == "rules_only":
        grid = {"tau": [9.0], "w_name": [0.0], "tau_unch": [9.0], "tau_rep": [9.0]}
    preds, chosen = loso(var, grid)
    ev = evaluate(preds)
    ev["confusion"] = {f"{a}|{b}": v for (a, b), v in sorted(ev["confusion"].items())}
    ev["thresholds_most_chosen"] = collections.Counter(json.dumps(c, sort_keys=True) for c in chosen.values()).most_common(3)
    results[name] = ev
    thresholds[name] = chosen
    print(name, {k: (round(v, 3) if isinstance(v, float) else v) for k, v in ev.items() if k not in ("confusion",)})
    for key, pr in preds:
        for r, (cls, tg, opt) in pr.items():
            vrows.write(json.dumps({"variant": name, "server": key[0], "from": key[1], "to": key[2], "tool": r,
                                    "pred": cls, "targets": tg}, ensure_ascii=False) + "\n")
    if name == "full":
        with open(os.path.join(out_dir, "loso_mappings.jsonl"), "w") as fh:
            for key, pr in preds:
                for r, (cls, tg, opt) in pr.items():
                    c = truth[key + (r,)]
                    fh.write(json.dumps({"server": key[0], "from": key[1], "to": key[2], "tool": r, "pred": cls,
                             "targets": tg, "options": opt, "coded": c["class"], "coded_targets": c["targets"]},
                                        ensure_ascii=False) + "\n")
vrows.close()

# thresholds chosen on all servers together: the defaults of 1_match_tools.py, used to build the table
grid_all = list(itertools.product(*GRID.values()))
def total(combo):
    kw = dict(zip(GRID, combo))
    return sum(truth[p["key"] + (r,)]["class"] == v[0] for p in P for r, v in predict(p, **kw).items())
combo = max(grid_all, key=total)
kw = dict(zip(GRID, combo))
results["all_server_thresholds"] = kw
print("thresholds chosen on all servers:", kw, "| default of 1_match_tools.py:", M.THRESHOLDS,
      "| same" if kw == M.THRESHOLDS else "| DIFFERENT")
json.dump(results, open(os.path.join(out_dir, "matching_eval.json"), "w"), ensure_ascii=False, indent=1)
json.dump(thresholds, open(os.path.join(out_dir, "loso_thresholds.json"), "w"), ensure_ascii=False, indent=1)
print("written:", out_dir)
