# MapFix, Stage 1: building the tool mapping table

Stage 1 runs once for each server. It reads the tool lists of all releases (`dataset/tool_lists/`) and writes the tool mapping table and the option files in `mapfix/tables/`.

## Steps

| Script | Step in the paper | Output |
|---|---|---|
| `1_match_tools.py` | Steps 1 to 3: rule-based matching, description matching, drift category assignment | `data/mappings.jsonl`: the mapping of each removed tool in one update |
| `2_chain_mappings.py` | Step 4: mapping chaining | `data/chained_mappings.jsonl`: the mapping of each removed tool in the newest release |
| `3a_probe_options.py` | Step 5: option probing | `data/option_probing/`: the options of each server and the tool list under each option value |
| `3b_convert_probe_output.py` | Step 5 | `switches.json` and `switch_tool_lists.jsonl` |
| `4_build_table.py` | Final table | `tool_mapping_table.jsonl` |

## Rebuild the table

**1. Install the packages for the description matching.**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r mapfix/stage1/requirements.txt
```

The first run of `1_match_tools.py` downloads the embedding model `BAAI/bge-small-en-v1.5` (about 64 MB) into the cache folder.

**2. Run the steps.**

```bash
mkdir -p out
python mapfix/stage1/1_match_tools.py dataset out/cache out/mappings.jsonl
python mapfix/stage1/2_chain_mappings.py dataset out/mappings.jsonl out/chained_mappings.jsonl
python mapfix/stage1/3b_convert_probe_output.py mapfix/stage1/data/option_probing/servers mapfix/stage1/data/option_probing/starts out
python mapfix/stage1/4_build_table.py out/chained_mappings.jsonl out/switch_tool_lists.jsonl out/switches.json out/tool_mapping_table.jsonl
```

**3. Compare with the tables in this repository.**

```bash
cmp out/tool_mapping_table.jsonl mapfix/tables/tool_mapping_table.jsonl
cmp out/switches.json mapfix/tables/switches.json
cmp out/switch_tool_lists.jsonl mapfix/tables/switch_tool_lists.jsonl
```

`cmp` prints nothing when the files are identical.

## Option probing

`3a_probe_options.py` starts each server in a container with different option values and records the tool list of each start. It needs Docker and network access. The steps above do not rerun it: `3b_convert_probe_output.py` reads the recorded output in `data/option_probing/`.

To rerun the probing, set `HARVEST_SPEC` and `PROBE_SCRIPT` to `harvest_spec.json` and `probe.py` in `study/rq1/collection/4_tool_extraction/`, and build the image from `Dockerfile.harvest` in the same folder. See the docstring of the script for the options.

The field `stage` in the recorded output marks the servers used while we developed the probing (`stage1`, `stage1-final`) and the servers probed afterwards without changes to the script (`stage2`).

## Names in the files

The files use the working names of the study: `fate` is the drift category of a removed tool, `default_off` means disabled by default, and a `switch` is a server option.
