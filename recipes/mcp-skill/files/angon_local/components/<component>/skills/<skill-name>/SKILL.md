---
name: <skill-name>
description: <description>
---
# <skill-name>

Workflow on the MCP server `<server>`.

1. Call `mcp__<server>__<tool>` with the inputs the request names; ask when one is missing.
2. Read the result before the next call; do not repeat a call that failed the same way twice.
3. Report what was done and the result in a few lines, without pasting raw output.
