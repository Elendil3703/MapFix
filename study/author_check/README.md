# Label check by one author

This folder covers the check in the Threats to Validity (Section 10, Construct Validity). One author labels a sample of 240 items without seeing the LLM labels.

## Reproduce the number

```bash
python3 study/author_check/reproduce_tables.py
```

The script prints the agreement and Cohen's kappa for each label, and compares the lowest kappa with the paper.

## Files

| Path | Content |
|---|---|
| `author_labels.jsonl` | One record per sampled item (240 rows): the label of the author and the LLM label |
| `reproduce_tables.py` | Prints the agreement for each label |

## Fields

| Field | Meaning |
|---|---|
| `label_set` | The labels that the item belongs to (see the table below) |
| `item` | Number of the item in the sample |
| `record` | Identifier of the labeled record in this repository |
| `adjudicated` | Whether the third LLM labeler decided the LLM label |
| `labels` | For each label of the item, the value of the author (`author`) and the LLM label (`llm`) |

## Label sets

| `label_set` | Items | Labeled record | `record` refers to |
|---|---|---|---|
| `rq2_task_runs` | 40 | A task case of RQ2 | `run_id` in `study/rq2/results/task_runs.jsonl` |
| `rq4_task_runs` | 60 | A task case after a repair | `label_id` in `study/rq4/task_reruns/results/task_case_labels.jsonl` |
| `permissions` | 50 | The permissions after a repair | kind of repair and `group` in `study/rq3/agent_repairs/results/agent_repair_runs.jsonl` or `study/rq4/mapfix_repairs/results/mapfix_repairs.jsonl` |
| `rq3_agent_repair_tools` | 40 | A stale tool in an agent repair | `group` and `tool` in `study/rq3/agent_repairs/results/agent_repair_tools.jsonl` |
| `rq1_removed_tools` | 30 | A removed tool | `server`, `to` and `tool` in `dataset/removed_tools.jsonl` |
| `rq3_commits` | 20 | A commit that removes stale tool names | `id` in `study/rq3/developer_repairs/results/disappearance_commits.jsonl` |

## Notes

- The sample is stratified by the LLM label.
- The author labels each item with the codebook and the materials that the LLM labelers used. These materials contain file contents of third-party projects and are not included.
