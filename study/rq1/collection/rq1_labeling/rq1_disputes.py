"""Paper Section 4.1 (labeling of removed tools and release notes): write the adjudication package for items the two coders did not agree on.

A removed tool is disputed when the two coders chose different target sets,
or either of them marked it unclear. A release is disputed when any of
notice / migration / breaking_label differs. For each disputed update the
package holds a sheet with full descriptions (rq1_sheets.py --full) and the
two answers in random order as X and Y (seed SEED), so the adjudicator cannot
tell which coder gave which.

Writes OUT_DIR/disputes_tools.jsonl, OUT_DIR/disputes_notes.jsonl, the sheets
and the note files. Usage: python3 rq1_disputes.py DATA_DIR CODES_DIR NOTES_DIR OUT_DIR
  NOTES_DIR holds the release-note text written by rq1_notice.py (pair_notes/)
"""
import glob, json, os, random, shutil, subprocess, sys

import rq1_finalize as rf

data, codes_dir, notes_dir, out = sys.argv[1:5]
SEED = 20261029
rf.setup(data, codes_dir)
rng = random.Random(SEED)
os.makedirs(out, exist_ok=True)
first = rf.load(sorted(glob.glob(os.path.join(codes_dir, "codes_*.jsonl"))))
second = rf.load([os.path.join(codes_dir, "second.jsonl")] + sorted(glob.glob(os.path.join(codes_dir, "second_more_*.jsonl"))))

tools, pairs = [], set()
for p in sorted(first):
    for t in sorted(first[p]):
        a, b = first[p][t], second[p][t]
        if set(a["targets"]) != set(b["targets"]) or "unclear" in (a["code"], b["code"]):
            x, y = (a, b) if rng.random() < 0.5 else (b, a)
            tools.append({"pair": p, "tool": t,
                          "X": {"targets": x["targets"], "unclear": x["code"] == "unclear", "note": x.get("note")},
                          "Y": {"targets": y["targets"], "unclear": y["code"] == "unclear", "note": y.get("note")}})
            pairs.add(f"pair_{p:03d}.md")
with open(os.path.join(out, "disputes_tools.jsonl"), "w") as f:
    for d in tools:
        f.write(json.dumps(d) + "\n")
lst = os.path.join(out, "pairs.txt")
open(lst, "w").write("\n".join(sorted(pairs)) + "\n")
subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "rq1_sheets.py"), data,
                os.path.join(out, "sheets"), "--full", lst], check=True)

nf, ns = {}, {}
for p in glob.glob(os.path.join(codes_dir, "notes_codes_*.jsonl")):
    for l in open(p):
        r = json.loads(l)
        nf[r["file"]] = r
for p in [os.path.join(codes_dir, "notes_second.jsonl")] + glob.glob(os.path.join(codes_dir, "notes_second_more_*.jsonl")):
    for l in open(p):
        r = json.loads(l)
        ns[r["file"]] = r
FIELDS = ("notice", "migration", "breaking_label")
notes = []
os.makedirs(os.path.join(out, "notes"), exist_ok=True)
for k in sorted(nf):
    if any(nf[k][f] != ns[k][f] for f in FIELDS):
        x, y = (nf[k], ns[k]) if rng.random() < 0.5 else (ns[k], nf[k])
        notes.append({"file": k, "X": {f: x[f] for f in FIELDS + ("note",)}, "Y": {f: y[f] for f in FIELDS + ("note",)}})
        shutil.copy(os.path.join(notes_dir, "pair_notes", k), os.path.join(out, "notes", k))
with open(os.path.join(out, "disputes_notes.jsonl"), "w") as f:
    for d in notes:
        f.write(json.dumps(d) + "\n")
print(len(tools), "disputed tools in", len(pairs), "updates;", len(notes), "disputed release notes")
