# MapFix

This folder holds Stage 2 of MapFix (`repair.py`), the tables that Stage 1 produces for the 45 server packages of the dataset (`tables/`), and the code of Stage 1 (`stage1/`, with its own [`README.md`](stage1/README.md)).

## Command line

```bash
python3 mapfix/repair.py PROJECT_DIR [--write] [--report OUT.json]
```

| Option | Meaning |
|---|---|
| `PROJECT_DIR` | The project to repair |
| `--write` | Edit the files in place. Without it, MapFix only prints the edits |
| `--report OUT.json` | Save the full result as JSON |
| `--data DIR` | Dataset folder with `releases.json`, `servers.json` and `tool_lists/` (default: `dataset/`) |
| `--table FILE` | Tool mapping table (default: `mapfix/tables/tool_mapping_table.jsonl`) |
| `--switches FILE`, `--switch-tools FILE` | Server options and the tool lists they enable (default: the two files in `mapfix/tables/`) |

`repair.py` needs Python 3.11 or newer and no other package.

## What Stage 2 does

1. **Stale name detection.** MapFix reads every tool name in the project files and notes its file and position. It reads the MCP configuration to find the server of each name and the version pin. A name is stale when the newest release of the server no longer provides the tool by default.
2. **Mapping-based rewriting.** MapFix looks up each stale name in the tool mapping table. The edit depends on the category of the removed tool and on the position of the name.
3. **Permission check.** MapFix compares what each permission list allows before and after the edits. If a list would allow more than before, MapFix undoes the edits of this list.

The table below shows the edit for each category. A *field that allows tools* is an allow rule or a tool list.

| Category in the table | Category in the paper | Instruction text | Fields that allow tools | Deny rules and hook matchers |
|---|---|---|---|---|
| `renamed` | Rename | Replace the name | Replace the name | Replace the name |
| `merged` | Merge | Replace the name and state the parameter value that selects the old function | Replace the name when the project lists every tool that is merged into the new tool. Otherwise remove the name from an allow rule, and keep the name in a tool list | Replace the name |
| `split`, `regrouped` | Split, Regroup | Keep the name | Keep the name | Keep the name |
| `default_off` | Deletion, disabled by default | Keep the name | Keep the name | Keep the name |
| `removed` | Deletion, deleted from the source code | Keep the name | Remove the name | Keep the name |

MapFix reports every stale name that it keeps without a full repair to the user (label `human`).

For a tool that is only disabled by default, MapFix also adds the server option that enables the tool to the MCP configuration of the project. It adds the option only when the project has not set this option itself and the value enables no tool beyond the ones that the project names. Otherwise it reports the value to the user.

## Labels

| Label | Name in the paper | Meaning |
|---|---|---|
| `equivalent` | Unchanged | The agent can do the same as before |
| `conservative` | Narrowed | The agent can do less than before and asks the user for the rest |
| `human` | Ask User | MapFix leaves the name as it is and asks you to decide |

## Report

`--report` writes one JSON object.

| Key | Content |
|---|---|
| `connections` | The servers that the project declares, with the configuration file and whether the version is pinned |
| `names_read` | Number of hard-coded tool names that MapFix reads |
| `invalidated` | The stale tool names: `file`, `position`, `name`, `server`, category (`fate`), the new text (`new`), `label` and a `note` |
| `switches` | The server options that MapFix adds or suggests, with the tools they enable |
| `checks` | For each permission list: its kind, its label, and the actions added or removed by the edits |
| `rolled_back` | The lists whose edits MapFix reverts |
| `files_changed`, `written` | The files with edits, and whether they are written |

## Tables

### `tables/tool_mapping_table.jsonl`

One row per tool name that some release of a server removed (848 rows). `dataset/removed_tools.jsonl` has 851 rows, because three tool names are removed in two updates.

| Field | Meaning |
|---|---|
| `server`, `tool` | The server package and the removed tool name |
| `fate` | What has happened to the tool up to the newest release: `renamed`, `merged`, `split`, `regrouped`, `default_off`, `removed`, or `present` (a later release provides the tool again) |
| `targets` | The tools of the newest release that replace it |
| `options` | For a merged tool, the parameter value of the new tool that selects the old function |

For example, the GitHub MCP server merges `get_pull_request_diff` into `pull_request_read`, and the value `get_diff` of its `method` parameter selects the old function:

```json
{"server": "docker:ghcr.io/github/github-mcp-server", "tool": "get_pull_request_diff", "fate": "merged", "targets": ["pull_request_read"], "options": ["get_diff"]}
```

### `tables/switches.json`

The server option that enables the tools that are disabled by default, for the eight servers that have one. `kind` is `env` (an environment variable, named by `key`) or `arg` (a command-line flag, named by `flag`). `all` is the value that enables every tool, `groups` lists the values that enable a group of tools, and `per_tool` says whether the option accepts single tool names.

### `tables/switch_tool_lists.jsonl`

The tool list of the newest release of these servers under the default start and under each value of the option (36 rows). MapFix uses these lists to choose the smallest value that enables the tools a project names.
