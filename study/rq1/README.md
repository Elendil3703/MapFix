# RQ1: Prevalence and causes of stale tool names

This folder covers the dataset construction (Section 3) and RQ1 (Section 4) of the paper.

## Reproduce the numbers

```bash
python3 study/rq1/reproduce_tables.py
```

The script takes about two seconds. It prints the numbers of the five dataset steps, the sample table, the drift-category table and the text of Section 4, and compares each one with the paper:

```text
[MATCH   ] Step 2, repositories that declare a public server: 50,189   (paper: 50,189)
[MATCH   ] Step 3, selected servers: 49   (paper: 49)
```

It reads the files in `dataset/` and the files in `data/` below.

## Files

| Path | Content |
|---|---|
| `reproduce_tables.py` | Prints the numbers of Section 3 and Section 4 |
| `data/config_repos.jsonl.gz` | Repositories found by the configuration search, with the servers that each one declares (82,643 rows). IDs of servers outside the 49 selected ones are replaced by opaque IDs |
| `data/agent_files.jsonl.gz` | The 192,151 project files that agents read, with repository, path, agent and kind of file. Paths only, no file contents |
| `data/stale_tool_names_unfiltered.jsonl` | Stale tool names before the filter "an agent of the project loads the file" (4,844 rows) |
| `data/default_off_check.jsonl`, `data/enabled_tools.jsonl` | Projects and tool names that the filter removes because the project already enables the tool |
| `data/release_notes_collected.jsonl` | The release notes found for each update that removes tools (106 rows) |
| `data/labels/` | The label files of the two labelers and the adjudicator for removed tools, release notes and tool names in text |
| `analysis/` | The original analysis scripts |
| `collection/` | The scripts that build the dataset, in five steps |

## Collection scripts

The folders in `collection/` follow the five steps of Section 3:

| Folder | Step |
|---|---|
| `1_config_search/` | Search GitHub for the MCP configuration files of the five agents |
| `2_server_resolution/` | Parse the configuration files and resolve the declared servers |
| `3_server_selection/` | Select the 49 servers |
| `4_tool_extraction/` | Install each release in a container, start the server and read its tool list. Compare consecutive releases |
| `5_projects_and_names/` | Sample 100 projects per server, download the files that agents read, and find the tool names |
| `rq1_labeling/` | Prepare the labeling sheets and merge the labels |

These scripts need a GitHub token (`GITHUB_TOKEN`), Docker and several days of running time. They are provided for reference. `4_tool_extraction/harvest_spec.json` contains placeholder values for the API keys that some servers require at start-up. They are not real keys. `harvest.py` records the name of the machine in each row of a tool list (`run.host`). In the released tool lists, this name is replaced by `localhost`.
