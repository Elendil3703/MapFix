"""Reproduce the agreement between one author and the LLM labels (Section 10, Construct Validity).

Run from the repository root:  python3 study/author_check/reproduce_tables.py
Python 3.11 or newer, standard library only.

Input: study/author_check/author_labels.jsonl, one record per sampled item with the label of the author and the LLM label.
"""
import collections, json, os

rows = [json.loads(l) for l in open(os.path.join(os.getcwd(), "study", "author_check", "author_labels.jsonl"), encoding="utf-8")]
results = []


def report(where, value, paper):
    ok = value == paper
    results.append(ok)
    print(f"{'MATCH   ' if ok else 'MISMATCH'} | {where}: {value}" + ("" if ok else f"   [paper: {paper}]"))


def kappa(pairs):
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    ca, cb = collections.Counter(a for a, _ in pairs), collections.Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in ca) / n / n
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


report("Threats (Construct), items that one author labels", len(rows), 240)
pairs = collections.defaultdict(list)
for r in rows:
    for field, v in r["labels"].items():
        pairs[(r["label_set"], field)].append((v["author"], v["llm"]))
lowest = 1.0
for (label_set, field), p in pairs.items():
    k = kappa(p)
    lowest = min(lowest, k)
    agree = sum(a == b for a, b in p)
    print(f"info     | {label_set}, {field}: {agree} of {len(p)} labels agree ({100 * agree / len(p):.1f}%), Cohen's kappa {k:.2f}")
report(f"Threats (Construct), Cohen's kappa between the author and the LLM labels is at least 0.57 (lowest: {lowest:.3f})", lowest >= 0.57, True)

print(f"\n{sum(results)} of {len(results)} values match, {len(results) - sum(results)} do not.")
