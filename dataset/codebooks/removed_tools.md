# Codebook: where did each removed MCP tool go?

Each sheet `pair_NNN.md` compares two consecutive releases of one MCP server.
It lists the tools **Removed** (name absent in the new version), the tools **Added**
(name absent in the old version), and the tools whose name is **Unchanged**.
Each tool shows its parameters (`*` = required) and its description.

For every removed tool, decide what a user who relied on it would find in the new version.
Judge by what the tool does (description and parameters), not by name similarity alone.
The `hint:` line is a naive automatic guess based on word overlap; it is often wrong
(it over-reports `split`). Do not trust it.

| code | meaning |
|---|---|
| `rename` | Exactly one Added tool does the same thing, and no other removed tool goes to it. Parameter names and the required set are identical. |
| `rename_params` | As `rename`, but parameters differ (added, removed, renamed, or required changed). |
| `merge` | The function is now one operation of an Added tool that also takes over at least one other removed tool, usually chosen by a parameter such as `action`, `operation`, `command`, `intent`. |
| `split` | The function is now divided across two or more Added tools. |
| `absorbed` | The function is now provided by a tool listed under Unchanged (e.g. through a new parameter). |
| `deleted` | No tool in the new version provides the function. |
| `unclear` | The sheet does not give enough information to decide. |

Rules:
- A removed tool gets exactly one code.
- If several removed tools go to the same Added tool, all of them are `merge` (not `rename`).
- `targets` lists the tool(s) the function went to (empty for `deleted` / `unclear`).
- A near-identical tool with a namespace/prefix change (e.g. `get_issue` → `github_get_issue`) is a rename.
- If the whole server seems to have hidden many tools by default (e.g. most tools vanish and few are added), still code each as `deleted` unless an Added/Unchanged tool clearly provides it, and say so in the pair summary.

Output: append one JSON object per line to your output file, one line per removed tool:
`{"pair": 46, "tool": "<removed tool name>", "code": "merge", "targets": ["<tool>"], "note": "<≤15 words why>"}`
and, after the tools of each pair, one line
`{"pair": 46, "summary": "<one sentence on what happened in this release>"}`.
`pair` is the number in the sheet's title. Every removed tool in each sheet must have a line.
