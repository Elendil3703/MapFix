# Dataset

This folder holds the dataset of the empirical study. It has an upstream part (the servers, their releases and their tool lists) and a downstream part (the projects and the stale tool names in them). All data were collected from GitHub and the package registries in October 2026.

## Conventions

- A server ID is written as `source:name`. The source is `npm:`, `pypi:`, `docker:`, `git:` or `remote:`.
- A remote server has no release history of its own. Its `package` field in `servers.json` names the package of the same operator whose history stands in for it.
- Agent names: `claude` (Claude Code), `codex`, `cursor`, `vscode` (GitHub Copilot in VS Code), `opencode`. `shared` marks a file that every agent reads, such as `AGENTS.md`.
- An *update* is a pair of consecutive releases on the main release line of a server. Releases that fail to start are skipped, so a failed start never appears as a removed tool.
- JSONL files hold one JSON object per line.

## Upstream

### `servers.json`

One JSON object.

| Field | Meaning |
|---|---|
| `min_owners`, `min_releases` | Inclusion thresholds: at least 100 distinct GitHub owners declare the server, and a package has at least 5 stable releases |
| `local` | The 44 package servers. Each has `owners` and `repos` (owners and repositories that declare it), `clients` (agents whose configuration files declare it), `stable_releases`, `first` and `last` (dates of the first and the latest release), and `mcp_subcommand` (the package is a general CLI and MCP is one of its subcommands) |
| `remote` | The 5 remote servers, each with the `package` that stands in for its history |
| `considered` | Every candidate that meets the owner threshold, including the excluded ones. `history` says whether the release history can be replayed |

### `releases.json`

Keys are the 45 packages. Each value lists the stable releases of the package with `version` and `published`. Pre-releases are not included.

### `tool_lists/<package>.jsonl.gz`

One row per release: the result of installing the release in a container, starting the server and reading its tool list. The file name is the server ID with `@` removed and `:` and `/` replaced by `_`. For example, `npm:@playwright/mcp` is stored in `npm_playwright_mcp.jsonl.gz`.

| Field | Meaning |
|---|---|
| `version`, `published` | The release |
| `status` | `ok`, or the failure: `install_fail`, `start_fail`, `init_error`, `list_error` |
| `tools` | The tool list. Each tool has `name`, `description`, `inputSchema` and `annotations` |
| `initialize` | The response of the server to the MCP `initialize` request |
| `cutoff`, `deps` | Dependencies are resolved as of 24 hours after the release. `deps` records the versions that the direct dependencies resolve to |
| `network` | `offline`: the server starts without network access. `online`: it starts only with network access |

The 45 files hold 2,655 rows, and 2,321 of them have the status `ok`. For a CLI in which MCP is a subcommand, early releases have no MCP server. `_stopped.json` records the release at which the collection stops for each such package.

Print the number of tools in each release of a server:

```bash
python3 -c "import gzip, json; [print(r['version'], r['status'], len(r.get('tools') or [])) for r in map(json.loads, gzip.open('dataset/tool_lists/npm_playwright_mcp.jsonl.gz', 'rt'))]"
```

### `updates.jsonl`

One row per update (2,220 rows).

| Field | Meaning |
|---|---|
| `server`, `from`, `to`, `from_date`, `to_date` | The two releases |
| `skipped_between` | Number of releases between the two that are skipped because they fail to start |
| `n_from`, `n_to` | Number of tools in the two tool lists |
| `n_changes` | Number of rows of this update in `tool_changes.jsonl` |
| `network` | Network setting of the two starts |
| `comparable` | `false` when the two releases are started in different working directories |

### `tool_changes.jsonl`

One row per changed tool and kind of change (8,248 rows), with `server`, `from`, `to`, `to_date`, `tool`, `kind` and `detail`.

| `kind` | Meaning |
|---|---|
| `tool_added`, `tool_removed` | The name is present in only one of the two tool lists |
| `description_changed` | Same name, different description |
| `param_added`, `param_removed` | A property of `inputSchema` is present in only one of the two |
| `param_required`, `param_optional` | A property becomes required or optional |
| `param_type_*` | The accepted JSON types of a property change |
| `schema_other_changed` | `inputSchema` differs in another way, such as an enum |
| `annotations_changed` | The tool annotations differ |

### `removed_tools.jsonl`

One row per removed tool (851 rows). Two labelers label the tools of the new release that replace each removed tool, and a third labeler adjudicates their disagreements (`codebooks/removed_tools.md`, `codebooks/adjudication.md`). The drift category follows from these replacements.

| Field | Meaning |
|---|---|
| `server`, `from`, `to`, `to_date`, `tool` | The update and the removed tool |
| `targets` | The tools of the new release that replace the removed tool. Empty when no tool replaces it |
| `class` | Drift category of the change (see the table below) |
| `group` | The change that the tool belongs to, written as `<update>/<n>`. Removed tools that share a replacement form one change |
| `dispatch` | `true` when a replacement selects the old function through a parameter such as `action` or `method` |
| `params_changed` | For a rename: `true` when the parameter names or the required set differ |
| `adjudicated` | Note of the adjudicator when the two labelers disagree, otherwise `null` |
| `note`, `pair_summary` | Short reasons written by the labeler for the tool and for the update |
| `restored_in` | A later release that provides the tool again, if any |

| `class` | Drift category in the paper | Removed tools | Replacements |
|---|---|---|---|
| `1→1` | Rename | 1 | 1 |
| `n→1` | Merge | 2 or more | 1 |
| `1→n` | Split | 1 | 2 or more |
| `n→m` | Regroup | 2 or more | 2 or more |
| `1→0` | Deletion | 1 | 0 |

### `deleted_tools.jsonl`

One row per deleted tool (289 rows, the `1→0` rows above).

| Field | Meaning |
|---|---|
| `server`, `from`, `to`, `tool` | The update and the deleted tool |
| `disabled_by_default` | `true` when a configuration option of the new release makes the tool available again. `false` when the tool is fully removed |
| `option` | The option, or `null` |
| `evidence` | The place in the code or the documentation of the new release that shows the option, or `null` |
| `in_new_code` | Whether the code of the new release contains the name of the tool as a quoted string |
| `code_size` | Size of the code that is searched for the name, in characters |

### `release_notes.jsonl`

One row per server and update that removes tools (118 rows). An update of a package that also backs a remote server appears a second time under the remote server. Two labelers label the release notes of the update (`codebooks/release_notes.md`).

| Field | Meaning |
|---|---|
| `server`, `from`, `to`, `bump` | The update and the kind of version change |
| `n_removed` | Number of removed tools |
| `sources` | Where the release notes are found, such as a GitHub release or a changelog section |
| `notice` | `none`: no release notes are found. `silent`: the notes do not mention the removed tools. `generic`: the notes mention the change but do not list every removed tool. `named`: the notes list every removed tool |
| `n_named_exact` | Number of removed tools whose exact name appears in the notes |
| `migration` | `yes` when the notes name a replacement for at least one removed tool |
| `breaking_label` | `yes` when the notes mark the update as breaking |

## Downstream

### `projects.jsonl`

One row per (server, project) pair: 4,900 rows from 4,535 repositories, 100 projects for each of the 49 servers. The sample takes one repository per owner and draws 100 owners at random for each server.

| Field | Meaning |
|---|---|
| `server`, `repo`, `owner` | The server and the GitHub repository that declares it |
| `agents` | The agents whose configuration files in this project declare the server |
| `files` | These configuration files, such as `.mcp.json` or `.cursor/mcp.json` |
| `pin` | Version pin of the server: `exact`, `range`, `latest-tag` (`@latest`), `no-version`, or `remote` (a remote server cannot be pinned). When the files disagree, the tightest pin is kept |
| `pins` | The pin in each file |

### `projects_with_tool_names.jsonl`

One row per project whose files contain at least one tool name of its server (1,035 rows).

| Field | Meaning |
|---|---|
| `server`, `repo` | The project |
| `positions` | Where the names are written. The values are those of `position` in `stale_tool_names.jsonl`, and also `ask` and `deny` (ask and deny rules) |
| `tools` | The tool names |

### `stale_tool_names.jsonl`

One row per stale tool name and file (2,623 rows in 218 projects). A tool name is stale when the newest release of the server no longer provides the tool by default, the project does not pin the server, and an agent of the project loads the file.

| Field | Meaning |
|---|---|
| `server`, `repo` | The project |
| `agent` | The agent that reads the file |
| `path` | The file that holds the name |
| `position` | Where the name is written: `allow` (allow rule), `tool_list` (tool list of a subagent or an agent file), `allowed_tools` (tool list of a skill or a command), `hook` (hook matcher), `text` (instruction text) |
| `alias` | The name under which the project declares the server |
| `tool` | The stale tool name |
| `prose` | `true` when the name is written without the `mcp__<server>__` prefix. Two labelers check that such a name refers to a tool of this server (`codebooks/tool_names_in_text.md`) |
| `pin` | Version pin of the server in this project |

## Codebooks

| File | Labels that follow it |
|---|---|
| `codebooks/removed_tools.md` | `targets` in `removed_tools.jsonl` |
| `codebooks/adjudication.md` | Adjudication of disagreements between the two labelers |
| `codebooks/release_notes.md` | `notice`, `migration` and `breaking_label` in `release_notes.jsonl` |
| `codebooks/tool_names_in_text.md` | Tool names written without the server prefix in `stale_tool_names.jsonl` |
