# RQ3: Repair by developers and by coding agents

This folder covers RQ3 (Section 6) of the paper. It has two parts: the repairs that developers make in the history of the affected projects, and the repairs that coding agents make on request.

## Reproduce the numbers

```bash
python3 study/rq3/reproduce_tables.py
```

The script prints the numbers of Section 6.1, the agent-repair table and the numbers of Section 6.2, and compares each one with the paper:

```text
MATCH    | Table 4, row Rename, column Stale Tools: 95
MATCH    | Table 4, row Rename, column Correctly Modified: 84 (88.4%)
```

It reads the files below, `dataset/`, and two files in `study/rq1/data/`.

## Repair by developers (`developer_repairs/`)

| Path | Content |
|---|---|
| `results/projects_scope.jsonl` | The 3,300 projects of sample D with their version pin and whether they are affected |
| `results/affected_projects.jsonl` | The 235 affected projects: stale tools, how long they have been exposed, and what happened to the names in later commits |
| `results/stale_references.jsonl` | One record per stale tool name and project (1,748 rows) |
| `results/disappearance_commits.jsonl` | The 20 commits in which a stale tool name disappears, with the labels of the two labelers |
| `results/pin_changes.jsonl` | Commits that change the version pin of a server |
| `codebooks/` | The labeling instructions for these commits |
| `scripts/` | The scripts that scan the project histories and merge the labels |

## Repair by coding agents (`agent_repairs/`)

| Path | Content |
|---|---|
| `prompts/agent_repair_prompt.txt` | The repair prompt given to every agent |
| `results/repair_groups.jsonl` | The 218 repair groups: agent, server, project, stale tools and their locations |
| `results/agent_repair_tools.jsonl` | One record per stale tool (1,682 rows): drift category, what the agent did (`action`), what it told the user (`told`), and the labels of the two labelers |
| `results/agent_repair_runs.jsonl` | One record per repair: time, cost, the permission label, and whether the agent added a server option |
| `codebooks/` | The labeling instructions and the prompts given to the labelers |
| `scripts/` | The scripts that build the labeling items and merge the labels |

The agents run with the harness in [`study/rq2/harness/`](../rq2/harness/).

## Fields

| Field | Values |
|---|---|
| `outcome` in `agent_repair_tools.jsonl` | `correctly_modified`, `other_means` (replaced with other means), `not_correctly_modified` |
| `permission` in `agent_repair_runs.jsonl` | `same` (unchanged), `narrowed`, `expanded`, `untouched` (no field edited). The paper reports this label for the 72 groups with `permission_related: true` |
| `run` | `original`: the harness removes the MCP configuration file that the agent would load from the project copy, because the harness connects the agent to the server. `with_config`: this file is put back into the copy with its credentials removed, so that a repair can read and edit it. MCP configuration files in a subfolder or for another agent can remain in either copy |

## Notes

- Time: `time_s` is recorded for 206 of the 218 repairs. Codex does not record the duration of a run. Three repairs reach the time limit and count as 1,200 seconds.
- Cost: `cost_usd` is recorded for 217 of the 218 repairs. Claude Code reports the cost of a run in US dollars. For Codex, Cursor and OpenCode, the cost follows from the token counts of the run and the list price of the model. For GitHub Copilot, it follows from the AI credits of the run and the list price of a credit. The `usage` field keeps the reported values.

- The run records and the diffs of the repairs are not included, because they contain file contents of third-party projects.
- The scripts are provided for reference. They refer to the folder layout of our machines.
