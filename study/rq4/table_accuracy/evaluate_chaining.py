"""Accuracy of the chained mappings (MapFix Step 4) against the chained labels.

Applies the chaining of mapfix/stage1/2_chain_mappings.py twice: to the matcher's leave-one-server-out mappings and
to the labels of sample B (both in loso_mappings.jsonl, written by evaluate_matching.py), and compares the two final
fates in the newest release:
  all_names                       every labeled removed name (848 (server, name) pairs)
  invalidated_names_in_sample_h   the stale tool names of sample H (dataset/stale_tool_names.jsonl). A remote
                                  server uses the release history of its package, so a name held under a remote
                                  server is looked up under the package, and a name of the same package is counted
                                  once: 260 names
A fate counts as correct when the category matches ("class_acc"); "class_and_target_acc" also requires the same
final replacement tools. Counts are unweighted (one per (server, name)).

Usage (from the repo root): python3 study/rq4/table_accuracy/evaluate_chaining.py dataset \
    study/rq4/table_accuracy/data/loso_mappings.jsonl study/rq4/table_accuracy/data/chaining_eval.json
"""
import collections, importlib.util, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location(
    "chain_mappings", os.path.join(HERE, "..", "..", "..", "mapfix", "stage1", "2_chain_mappings.py"))
C = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(C)

data, mappings, out_path = sys.argv[1:4]
rows = [json.loads(l) for l in open(mappings)]
events, latest, final = C.make_chainer(data, rows)
step = C.step


def compare(keys):
    n = cls_ok = full_ok = 0
    conf = collections.Counter()
    for s, name in keys:
        p, c = final(s, name, "pred"), final(s, name, "coded")
        if p is None or c is None:
            continue
        n += 1
        conf[f"{c[0]}|{p[0]}"] += 1
        cls_ok += p[0] == c[0]
        full_ok += p[0] == c[0] and p[1] == c[1]
    return {"n": n, "class_acc": cls_ok / n, "class_and_target_acc": full_ok / n, "confusion": dict(conf)}


all_names = sorted(events)
multi = [k for k in all_names
         if final(*k, "coded") and final(*k, "coded")[0] in ("renamed", "merged", "split", "regrouped")
         and any(t not in latest[k[0]] for t in step(events[k][-1], "coded")[1])]
per_update = {"n": len(rows), "class_acc": sum(r["pred"] == r["coded"] for r in rows) / len(rows)}

# sample H: the stale tool names of the projects (unpinned, read by an agent connected to the server, not loaded)
sel = json.load(open(os.path.join(data, "servers.json")))
hist = {x["server"]: x["server"] for x in sel["local"]} | {x["server"]: x["package"] for x in sel["remote"]}
in_h = {(hist[r["server"]], r["tool"]) for r in map(json.loads, open(os.path.join(data, "stale_tool_names.jsonl")))}
assert all(k in events for k in in_h), "a stale tool name has no labeled removal"

out = {
    "per_update_unweighted": per_update,
    "names": len(all_names),
    "present_again": sum(final(*k, "coded")[0] == "present" for k in all_names),
    "chains_longer_than_one_update": len(multi),
    "all_names": compare(all_names),
    "invalidated_names_in_sample_h": compare(sorted(in_h)),
    "invalidated_names_in_sample_h_total": len(in_h),
}
json.dump(out, open(out_path, "w"), indent=1, ensure_ascii=False)
print(json.dumps(out, indent=1, ensure_ascii=False))
