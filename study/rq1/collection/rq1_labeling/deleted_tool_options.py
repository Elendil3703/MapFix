"""Paper Section 4.1.2 (deleted tools): does a configuration option of the new release make the deleted
tool available again (disabled by default), or does no option do so (fully removed)?

We read the code of the new release of every update that deletes tools and record the option together with
the place in the code or the documentation that decides it. A tool counts as disabled by default only when
the user of the server can enable it with an option of the server: a command-line option, an environment
variable, a configuration file or the credentials that the server asks for. A tool that remains in the
code but that the server does not register, or that appears only when another program or an IDE is
present, is fully removed.

Reads and rewrites dataset/deleted_tools.jsonl (fields disabled_by_default, option, evidence).
Usage (from the repository root): python3 study/rq1/collection/rq1_labeling/deleted_tool_options.py
"""
import json

PATH = "dataset/deleted_tools.jsonl"
SERENA = "git:https://github.com/oraios/serena"
# (server, new release): (option, evidence, deleted tools that the option does not enable)
OPTIONS = {
    ("docker:ghcr.io/github/github-mcp-server", "v0.18.0"):
        ("--toolsets", "pkg/github/tools.go: GetDefaultToolsetIDs lists five toolsets; README.md lists the toolset of each tool", set()),
    (SERENA, "v0.1.4"): ("included_optional_tools, --context", "src/serena/tools: ToolMarkerOptional; resources/config/contexts: excluded_tools", set()),
    (SERENA, "v1.0.0"): ("included_optional_tools, --context", "src/serena/tools: ToolMarkerOptional; resources/config/contexts/claude-code.yml", set()),
    (SERENA, "v1.1.0"): ("--context", "resources/config/contexts/claude-code.yml: excluded_tools", set()),
    ("npm:@playwright/mcp", "0.0.31"): ("--caps", "lib/tools/pdf.js: capability 'pdf'", {"browser_generate_playwright_test"}),
    ("npm:exa-mcp-server", "0.3.4"): ("--tools", "build/tools/researchPaperSearch.js: enabled: false; build/index.js", set()),
    ("npm:exa-mcp-server", "0.3.6"): ("--tools", "build/tools/companyResearch.js: enabled: false; build/index.js", set()),
    ("npm:exa-mcp-server", "2.0.6"): ("enabledTools", ".smithery/index.cjs: enabledTools", set()),
    ("npm:exa-mcp-server", "3.2.1"): ("enabledTools", "smithery/stdio/index.cjs: enabledTools", set()),
    ("npm:firebase-tools", "14.21.0"): ("--only", "lib/mcp/tools/crashlytics/index.js: feature crashlytics", set()),
    ("npm:mongodb-mcp-server", "0.1.1"): ("apiClientId, apiClientSecret", "dist/tools/atlas/atlasTool.js: verifyAllowed", set()),
    ("npm:nx-mcp", "0.21.0"): ("--no-minimal", "main.js: option minimal, default true", set()),
    ("npm:task-master-ai", "0.37.2"): ("TASK_MASTER_TOOLS", "dist: getToolsConfiguration, default core; toolRegistry", set()),
    ("npm:xcodebuildmcp", "2.0.0"): ("XCODEBUILDMCP_ENABLED_WORKFLOWS, XCODEBUILDMCP_DEBUG", "manifests/workflows/*.yaml", set()),
}

rows = [json.loads(line) for line in open(PATH, encoding="utf-8")]
for r in rows:
    option, evidence, without = OPTIONS.get((r["server"], r["to"]), (None, None, set()))
    on = option is not None and r["tool"] not in without
    r.update(disabled_by_default=on, option=option if on else None, evidence=evidence if on else None)
with open(PATH, "w", encoding="utf-8") as f:
    f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
print(sum(r["disabled_by_default"] for r in rows), "of", len(rows), "deleted tools are disabled by default")
