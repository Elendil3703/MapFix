# RQ4: Evaluation of MapFix

This folder covers RQ4 (Section 8) of the paper. It compares MapFix with agent repair on the 218 repair groups and the 230 task cases.

## Reproduce the numbers

```bash
python3 study/rq4/table_accuracy/reproduce_tables.py
python3 study/rq4/reproduce_tables.py
```

The first script prints the accuracy of the tool mapping table (Section 8.1). The second script prints the two tables and the numbers of Section 8.2. Both compare each number with the paper:

```text
MATCH    | Table 6, row Rename, column Agent Repair: 66 (97.1%)
MATCH    | Table 6, row Rename, column MapFix: 64 (94.1%)
```

The second script also reads the agent-repair results in [`study/rq3/agent_repairs/results/`](../rq3/agent_repairs/results/).

## Accuracy of the tool mapping table (`table_accuracy/`)

| Path | Content |
|---|---|
| `reproduce_tables.py` | Prints the numbers of Section 8.1 from the files in `data/` |
| `evaluate_matching.py` | Runs the matching of Stage 1 with leave-one-server-out thresholds and compares each removed tool with its label. Needs the packages in `mapfix/stage1/requirements.txt` and takes about four minutes |
| `evaluate_chaining.py` | Chains the mappings of the previous script and compares the result for the stale tool names |
| `data/` | The outputs of the two evaluation scripts |

## Repairs by MapFix (`mapfix_repairs/`)

| Path | Content |
|---|---|
| `results/mapfix_repairs.jsonl` | One record per repair group: the permission label with the labels of the two labelers, and the server options that MapFix adds |
| `results/mapfix_repair_tools.jsonl` | One record per stale tool (1,682 rows), with the same fields and labels as [`agent_repair_tools.jsonl`](../rq3/README.md) of RQ3 |
| `results/regenerated_reports.jsonl` | The report of `mapfix/repair.py` for every project copy, produced with the code and tables of this repository. `equals_judged_diff` says whether the repair equals the one that the labelers saw |
| `results/repair_time_paper_run.json`, `results/repair_time.json` | Time of a repair by MapFix: the run reported in the paper and a repeated run |
| `results/server_option_probing.jsonl` | Time of the option probing of Stage 1 for each server |
| `codebooks/` | The labeling instructions |
| `scripts/regenerate_repairs.py` | Applies `mapfix/repair.py` to the repair groups and measures the time |

## Task cases after the repair (`task_reruns/`)

| Path | Content |
|---|---|
| `results/task_cases.jsonl` | The 230 task cases with the final label without a repair, after agent repair and after MapFix |
| `results/task_case_labels.jsonl` | The 660 labeled runs with the labels and short reasons of the two labelers |
| `codebooks/` | The labeling instructions |

The runs without a repair are the runs of RQ2 with the newest release. They are labeled again with the instructions in this folder, so their labels can differ from those in `study/rq2/`. When a repair changes nothing that affects a task case, the case has no new run and uses the label of the run without a repair.

The task texts are in [`study/rq2/tasks/task_cases.jsonl`](../rq2/tasks/task_cases.jsonl).

## Claude Code repairs with shell and web tools (`agent_repairs_shell_web/`)

Section 8.2 also repeats the 105 Claude Code repairs of sample F with the shell and web tools of the agent. The other runs disable these tools.

| Path | Content |
|---|---|
| `results/shell_web_repair_tools.jsonl` | One record per stale tool of the 104 repairs that complete (499 rows), with the same fields and labels as `agent_repair_tools.jsonl` of RQ3 |
| `results/shell_web_repair_runs.jsonl` | One record per repair group: time, cost and the permission label. Group g008 did not complete, because the model provider stopped the run twice |
| `results/calibration_tools.jsonl`, `results/calibration_permissions.jsonl` | 20 repairs and 8 permission-related groups of RQ3, mixed into the same labeling. The labelers were not told which setting a repair comes from |
| `prompts/` | The repair prompt, which is the same as in RQ3, and the settings of the runs |

The labels follow the codebooks in [`study/rq3/agent_repairs/codebooks/`](../rq3/agent_repairs/codebooks/).

## Notes

- The value `without_config` of a run in this folder is the same as `original` in `study/rq3/`. See the `run` field in [`study/rq3/README.md`](../rq3/README.md).
- The project copies, the diffs and the run records are not included, because they contain file contents of third-party projects. `regenerated_reports.jsonl` keeps a hash of each diff.
