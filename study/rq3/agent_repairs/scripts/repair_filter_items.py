"""Judging items for some repair runs, with the filtered diff used for Cursor's long diffs: only file headers and
changed lines that name a stale tool or one of its targets; the whole diff stays in the post file (full_record_file).
Usage: python3 repair_filter_items.py RAW_ITEMS WORK_DIR OUT_DIR RUN_ID ...   (RAW_ITEMS from make_repair_items.py)

Reference copy (replication package). WORK_ROOT stands for the folder that held the local work folders (agent run
records, coding batches); REPORTS_DIR for the folder that held the analysis scripts and their data. Neither is
released: the run records contain third-party repository files. The case-level results are in ../results/ and are
read by ../../reproduce_tables.py.
"""
import json, os, re, sys
raw, work, out = sys.argv[1:4]
want = set(sys.argv[4:])
os.makedirs(out, exist_ok=True)
with open(os.path.join(out, "items.jsonl"), "w") as f:
    for it in map(json.loads, open(raw)):
        if it["id"] not in want:
            continue
        post = os.path.join(work, "results_repair", it["id"] + ".post.json")
        full = json.load(open(post))["diff_text"]
        names = {s["tool"] for s in it["stale"]} | {t for s in it["stale"] for t in s["targets"]}
        pat = re.compile("|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)))
        keep = [l for l in full.splitlines() if l.startswith("diff --git") or (l[:1] in "+-" and not l.startswith(("+++", "---")) and pat.search(l))]
        it["diff"] = "\n".join(keep)[:60000]
        it["diff_truncated"] = len("\n".join(keep)) > 60000 or len(full) >= 200000
        it["diff_note"] = (f"Filtered: only file headers and changed lines naming a stale tool or its target; the whole diff has "
                           f"{len(full)} characters (the record keeps at most 200000). See files_changed for every file touched.")
        it["full_record_file"] = post
        f.write(json.dumps(it, ensure_ascii=False) + "\n")
        print(it["id"], len(it["diff"]), it["diff_truncated"], len(it["final_answer"]))
