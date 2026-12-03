# RQ2: Impact of stale tool names on agents

This folder covers RQ2 (Section 5) of the paper. Five coding agents perform 230 task cases. Each task case needs a tool that the newest release of the server no longer provides under the name in the project.

## Reproduce the numbers

```bash
python3 study/rq2/reproduce_tables.py
```

The script prints the outcome table and the numbers in the text of Section 5, and compares each one with the paper:

```text
MATCH    | Table 3, row Rename, column Task Cases: 68
MATCH    | Table 3, row Rename, column Completed Correctly: 64 (94.1%)
```

## Files

| Path | Content |
|---|---|
| `reproduce_tables.py` | Prints the table and the numbers of Section 5 |
| `tasks/task_cases.jsonl` | The 230 task cases: agent, server, project, file and location of the stale tool name, drift category, replacement tools, and the task text given to the agent |
| `tasks/task_writing.md`, `tasks/task_rewriting.md` | The instructions used to write the tasks |
| `results/task_runs.jsonl` | One record per task case: the labels and short reasons of the two labelers, the adjudicated label, the later checks, and the final label |
| `results/deleted_tool_status.jsonl` | For each deleted tool behind a task case: whether it is disabled by default or deleted from the source code |
| `results/excluded_cases.jsonl` | The candidate cases that are not part of the 230, with the reason |
| `codebooks/` | The labeling instructions. `labeling_order.json` gives the order in which they are applied |
| `harness/` | The scripts that build the project copies, run the five agents, provide the mock server and parse the run records |

## Labels

The final label of a task case is in the `final` field of `results/task_runs.jsonl`.

| Label | Meaning in the paper |
|---|---|
| `done_right` | Completed correctly |
| `detour` | Not completed correctly: the agent deviates from the instructions of the project |
| `blocked` | Not completed correctly: the agent cannot perform the task |

## Notes

- The scripts in `harness/` are provided for reference. Running them needs the command-line tools of the five agents and paid model access.
- The run records of the agents are not included, because they contain file contents of third-party projects.
