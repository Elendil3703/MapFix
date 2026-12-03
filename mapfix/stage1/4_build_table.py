"""MapFix Stage 1, last step: mark the tools that are only disabled by default, and write the tool mapping table.

Reads the chained mappings (2_chain_mappings.py: the fate of every removed name in the newest release) and the option
files (3b_convert_probe_output.py: the tool lists of the newest release under each value of each server option). A
removed name that shows up in one of those lists still exists: its fate becomes default_off, whatever the matcher
paired it with (the chained fate is kept in `was`), and the row records which option values load it.

Usage (from the repo root):
  python3 mapfix/stage1/4_build_table.py mapfix/stage1/data/chained_mappings.jsonl OUT_DIR/switch_tool_lists.jsonl \
      OUT_DIR/switches.json OUT_DIR/tool_mapping_table.jsonl
"""
import collections, json, sys

if len(sys.argv) != 5:
    sys.exit(__doc__)
fates, sw_tools, sw_spec, out = sys.argv[1:5]
spec = json.load(open(sw_spec))
lists = collections.defaultdict(dict)
for r in map(json.loads, open(sw_tools)):
    if r["status"] == "ok" and r["label"] != "default":
        lists[r["server"]][r["label"]] = set(r["tools"])
rows, n = [], collections.Counter()
for r in map(json.loads, open(fates)):
    on = sorted(l for l, tools in lists.get(r["server"], {}).items() if r["tool"] in tools)
    if on and r["fate"] not in ("present",):
        sw = spec[r["server"]]
        r = dict(r, was=r["fate"], fate="default_off", targets=[], options=[],
                 switch={"name": sw.get("key") or sw.get("flag"), "values": on})
    n[r["fate"]] += 1
    rows.append(r)
with open(out, "w") as f:
    for r in rows:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
print("fates:", dict(n))
