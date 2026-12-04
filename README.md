# MapFix

![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![Dependencies: none](https://img.shields.io/badge/dependencies-none-brightgreen)
![Model calls: none](https://img.shields.io/badge/model%20calls-none-brightgreen)
![License: MIT](https://img.shields.io/badge/license-MIT-lightgrey)

This repository contains the artifact for the paper:

*Silently Broken: Understanding and Repairing MCP Tool-Name References in Agent Projects*

The artifact includes:

- **Dataset** (`dataset/`): the release histories and tool lists of 49 MCP servers, the 4,900 downstream projects that use these servers, and the stale tool names found in the projects.
- **MapFix** (`mapfix/`): the tool that repairs stale tool names in a project. It does not call a language model.
- **Study** (`study/`): the data, prompts, codebooks and scripts of the four research questions, with one script per research question that prints the numbers in the paper.
- **Demo project** (`examples/demo-project/`): a small project for trying MapFix.

## Background

A coding agent gets its tools from MCP servers. Developers write the names of these tools into project files, for example into an allow rule or into `CLAUDE.md`. When a new release of a server removes a tool, the old name stays in the project files. We call it a *stale tool name*.

The figure shows an example from the dataset. Context7 2.0.0 replaces `get-library-docs` with `query-docs`. The project still allows only the old name, so the agent must ask the user before it calls `query-docs`.

<p align="center">
  <img src="docs/stale-name-example.png" alt="A stale tool name in a project that uses Context7" width="820"/>
</p>

## Repository layout

```text
.
├── dataset/                     # Dataset of the empirical study
│   ├── servers.json             #   the 49 MCP servers
│   ├── releases.json            #   release history of each server package
│   ├── tool_lists/              #   tool list of every release (one gzip file per package)
│   ├── updates.jsonl            #   pairs of consecutive releases
│   ├── tool_changes.jsonl       #   what changed in the tool list in each update
│   ├── removed_tools.jsonl      #   each removed tool, its replacement and its drift category
│   ├── deleted_tools.jsonl      #   deleted tools: disabled by default or fully removed
│   ├── release_notes.jsonl      #   what the release notes say about the removed tools
│   ├── projects.jsonl           #   the 4,900 downstream projects
│   ├── projects_with_tool_names.jsonl  # projects that contain hard-coded tool names
│   ├── stale_tool_names.jsonl   #   stale tool names found in the projects
│   ├── codebooks/               #   labeling instructions
│   └── README.md                #   description of every file and field
├── mapfix/                      # MapFix
│   ├── repair.py                #   Stage 2: repairs a project
│   ├── tables/                  #   the tool mapping table and the server options
│   ├── stage1/                  #   Stage 1: builds the tool mapping table
│   └── README.md                #   options, labels and table format
├── study/                       # Empirical study and evaluation
│   ├── rq1/                     #   RQ1: prevalence and causes (and the dataset construction)
│   ├── rq2/                     #   RQ2: impact on agents (task cases, runs, labels)
│   ├── rq3/                     #   RQ3: repair by developers and by coding agents
│   ├── rq4/                     #   RQ4: evaluation of MapFix
│   ├── author_check/            #   label check by one author
│   └── README.md                #   how to reproduce the numbers in the paper
├── examples/demo-project/       # A small project with stale tool names
└── docs/                        # Figures used in this README
```

## Requirements

- Python 3.11 or newer. `mapfix/repair.py` and the scripts that reproduce the numbers use only the standard library.
- macOS or Linux.
- No GPU, no network access and no API key.
- About 50 MB of disk space.

## Quick start

**1. Clone this repository and enter its folder.**

**2. Run MapFix on the demo project.**

```bash
python3 mapfix/repair.py examples/demo-project
```

The command takes about one second. It does not change any file. It prints the stale tool names and the edit for each one:

```text
8 stale tool names in 2 files: {'equivalent': 5, 'conservative': 3} | lists: {'conservative': 2} | switches: [('taskmaster', 'add_task,expand_task,get_task,get_tasks,next_task,parse_prd,set_task_status,update_subtask', True)]
  [equivalent] .claude/settings.json (allow): mcp__context7__get-library-docs -> mcp__context7__query-docs  # renamed to query-docs
  [conservative] .claude/settings.json (allow): mcp__github__get_pull_request -> None  # merged into pull_request_read, which can do more: rule dropped, calls now ask
  [conservative] .claude/settings.json (allow): mcp__github__get_pull_request_diff -> None  # merged into pull_request_read, which can do more: rule dropped, calls now ask
  [equivalent] .claude/settings.json (allow): mcp__taskmaster__add_task -> mcp__taskmaster__add_task  # off by default: turned on in the MCP configuration
  [conservative] .claude/settings.json (deny): mcp__github__get_issue -> mcp__github__issue_read  # merged into issue_read: the whole tool is now restricted
  [equivalent] CLAUDE.md (text): mcp__context7__get-library-docs -> mcp__context7__query-docs  # renamed to query-docs
  [equivalent] CLAUDE.md (text): mcp__github__get_pull_request_diff -> mcp__github__pull_request_read` (`method: "get_diff"`)  # merged into pull_request_read, method = get_diff
  [equivalent] CLAUDE.md (text): mcp__taskmaster__add_task -> mcp__taskmaster__add_task  # off by default: turned on in the MCP configuration
```

Each line has the form `[label] file (position): old name -> new name  # reason`.

The demo project uses three servers and shows three cases:

- **Rename.** Context7 renamed `get-library-docs` to `query-docs`. MapFix replaces the name.
- **Merge.** The GitHub MCP server merged `get_pull_request_diff` into `pull_request_read`. In `CLAUDE.md`, MapFix writes the new tool and the parameter value that selects the old function (`method: "get_diff"`). In the allow list, MapFix removes the rule. The new tool can do more than the old one, so allowing it would give the agent more permissions.
- **Disabled by default.** Task Master still has `add_task` but no longer loads it by default. MapFix keeps the name and turns the tool on in `.mcp.json`.

**3. Apply the edits.** Run MapFix on a copy of the project with `--write`:

```bash
cp -r examples/demo-project /tmp/demo-project
python3 mapfix/repair.py /tmp/demo-project --write --report /tmp/demo-report.json
diff -ru examples/demo-project /tmp/demo-project
```

`diff` shows the edits in `.claude/settings.json`, `.mcp.json` and `CLAUDE.md`. The file `/tmp/demo-report.json` holds the details of every edit.

## Reproduce the numbers in the paper

Each research question has one script. Run them from the root of the repository:

```bash
python3 study/rq1/reproduce_tables.py                  # Section 3 (dataset) and Section 4 (RQ1)
python3 study/rq2/reproduce_tables.py                  # Section 5 (RQ2)
python3 study/rq3/reproduce_tables.py                  # Section 6 (RQ3)
python3 study/rq4/table_accuracy/reproduce_tables.py   # Section 8.1 (RQ4)
python3 study/rq4/reproduce_tables.py                  # Section 8.2 (RQ4)
python3 study/author_check/reproduce_tables.py         # Section 10 (label check by one author)
```

Each script takes a few seconds and needs no network access and no API key. It computes the numbers from the records in this repository and prints each one with its place in the paper:

```text
MATCH    | Table 6, row Rename, column Agent Repair: 66 (97.1%)
MATCH    | Table 6, row Rename, column MapFix: 64 (94.1%)
```

For the files behind each research question, see [`study/README.md`](study/README.md).

## Use MapFix on your own project

```bash
python3 mapfix/repair.py /path/to/project            # print the edits only
python3 mapfix/repair.py /path/to/project --write    # edit the files
```

MapFix reads the project files of five coding agents:

| Agent | Files |
|---|---|
| Claude Code | `.mcp.json`, `.claude/settings.json`, `.claude/settings.local.json`, `.claude/agents/`, `.claude/commands/`, `.claude/rules/`, skills, `CLAUDE.md` |
| Codex | `.codex/config.toml`, `AGENTS.md` |
| Cursor | `.cursor/mcp.json`, `.cursor/rules/`, `.cursor/commands/`, `AGENTS.md` |
| GitHub Copilot | `.vscode/mcp.json`, `.github/copilot-instructions.md`, `.github/instructions/`, `.github/agents/`, `.github/chatmodes/`, `.github/prompts/` |
| OpenCode | `opencode.json`, `.opencode/agents/`, `.opencode/commands/`, `AGENTS.md` |

MapFix does not edit a tool name in three cases: the project pins the server to a version, the project does not use the server, or the project has already turned the tool on.

Each edit gets one label:

| Label | Name in the paper | Meaning |
|---|---|---|
| `equivalent` | Unchanged | The agent can do the same as before |
| `conservative` | Narrowed | The agent can do less than before and asks the user for the rest |
| `human` | Ask User | MapFix leaves the name as it is and asks you to decide |

For all options and the format of the report, see [`mapfix/README.md`](mapfix/README.md).

## How MapFix works

MapFix has two stages.

- **Stage 1** runs once for each server. It compares the tool lists of consecutive releases and records what happened to each removed tool in a *tool mapping table*.
- **Stage 2** runs on a project. It finds the stale tool names and rewrites each one by looking it up in the table. Then it checks the permissions and undoes every edit that would give the agent more permissions than before.

<p align="center">
  <img src="docs/approach-overview.png" alt="Overview of MapFix" width="820"/>
</p>

- `mapfix/repair.py` is Stage 2.
- `mapfix/stage1/` is Stage 1. Its [`README.md`](mapfix/stage1/README.md) gives the steps to rebuild the table.
- `mapfix/tables/` holds the tool mapping table built for the servers in the dataset (848 removed tool names).

## Dataset

The dataset was collected from GitHub and the package registries in October 2026. It covers 49 MCP servers, 4,900 downstream projects and five coding agents (Claude Code, Codex, Cursor, GitHub Copilot and OpenCode).

| File | Rows | Description |
|---|---|---|
| `servers.json` | 49 servers | The servers (44 packages and 5 remote servers) and how many repositories use each |
| `releases.json` | 45 packages | Release history of each package |
| `tool_lists/` | 2,655 releases | Tool list of each release, read from the running server |
| `updates.jsonl` | 2,220 | Pairs of consecutive releases |
| `tool_changes.jsonl` | 8,248 | Tools and parameters added, removed or changed in each update |
| `removed_tools.jsonl` | 851 | Each removed tool, the tools that replace it and its drift category |
| `deleted_tools.jsonl` | 289 | Each deleted tool and the option that makes it available again, if there is one |
| `release_notes.jsonl` | 118 | What the release notes say about the removed tools |
| `projects.jsonl` | 4,900 | The sampled projects (100 per server) with their agents and version pins |
| `projects_with_tool_names.jsonl` | 1,035 | The projects that contain hard-coded tool names, with the names |
| `stale_tool_names.jsonl` | 2,623 | Stale tool names in 218 projects, with file and position |

For the description of every field, see [`dataset/README.md`](dataset/README.md).

Notes:

- A remote server has no release history of its own. It uses the history of the package from the same operator, so the files contain 45 packages for 49 servers. The paper counts per server and per analysis sample, so its numbers differ from the row counts above. `study/rq1/reproduce_tables.py` computes the numbers of the paper from these files.
- Removed tools are counted in three ways. `removed_tools.jsonl` has 851 rows, one per removed tool in each update of a package. The paper counts a shared package history once for each server and reports 930 removed tools. The tool mapping table has 848 rows, one per package and tool name, because three tool names are removed in two updates.
- The labels in `removed_tools.jsonl`, `release_notes.jsonl` and `stale_tool_names.jsonl` come from two labelers and an adjudicator. The labeling instructions are in `dataset/codebooks/`.
- The tool lists come from public releases of the servers, and the project entries name public GitHub repositories. Each server and each repository keeps its own license.

## License

The code in this repository is released under the MIT License. See [`LICENSE`](LICENSE).
