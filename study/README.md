# Empirical study and evaluation

This folder contains the data, prompts, codebooks and scripts behind the four research questions of the paper. Each subfolder has a `reproduce_tables.py` that prints the tables and numbers of its section from the files in this repository.

| Folder | Paper section | Content |
|---|---|---|
| [`rq1/`](rq1/) | Section 3 (dataset) and Section 4 (RQ1) | How often servers remove tools, what the release notes say, and how many projects contain stale tool names |
| [`rq2/`](rq2/) | Section 5 (RQ2) | The 230 task cases, the agent runs with a stale tool name, and their labels |
| [`rq3/`](rq3/) | Section 6 (RQ3) | Repairs by developers in the project histories, and repairs by coding agents |
| [`rq4/`](rq4/) | Section 8 (RQ4) | MapFix against agent repair: accuracy of the tool mapping table, time and cost, permissions, and task cases after the repair |
| [`author_check/`](author_check/) | Section 10 (Threats to Validity) | The labels of one author for a sample of 240 items, next to the LLM labels |

## Reproduce the numbers in the paper

The scripts need Python 3.11 or newer and no other package. Run them from the root of the repository:

```bash
python3 study/rq1/reproduce_tables.py
python3 study/rq2/reproduce_tables.py
python3 study/rq3/reproduce_tables.py
python3 study/rq4/reproduce_tables.py
python3 study/rq4/table_accuracy/reproduce_tables.py
python3 study/author_check/reproduce_tables.py
```

Each script takes a few seconds. Each line of the output names the place in the paper and gives the number. For example:

```text
MATCH    | Table 6, row Rename, column Agent Repair: 66 (97.1%)
MATCH    | Table 6, row Rename, column MapFix: 64 (94.1%)
```

The scripts compute the numbers from the records of single cases (one task case, one repair group, one removed tool).

## What each folder contains

- **Results** (`results/`, `data/`): one record per case with the labels of the two labelers and the final label.
- **Prompts and codebooks** (`tasks/`, `prompts/`, `codebooks/`): the task texts, the repair prompt and the labeling instructions, exactly as they were used.
- **Scripts** (`harness/`, `scripts/`, `collection/`, `analysis/`): the scripts that collected the data, ran the agents and merged the labels.

## Notes

- The scripts in `harness/`, `scripts/` and `collection/` are provided for reference. They need GitHub tokens, Docker, the command-line tools of the five agents and paid model access, and they refer to the folder layout of our machines. You do not need them to reproduce the numbers.
- The raw run records of the agents are not included. They contain file contents of third-party projects. The results keep the labels, the short reasons of the labelers and the identifiers of each case.
- Some scripts and codebooks use the working names of the study. The table below maps them to the terms of the paper.

| Working name | Term in the paper |
|---|---|
| fate, fate table | drift category, tool mapping table |
| invalidated name | stale tool name |
| default_off, switch | disabled by default, server option |
| unit | task case |
| group | repair group |
| stub server | mock server |
| method | MapFix |
| keep repair, preserve repair | agent repair |
| scope: `equivalent`, `conservative`, `widened` | permissions unchanged, narrowed, expanded |
