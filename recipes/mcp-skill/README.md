---
name: mcp-skill
description: A project skill around a repeated MCP server workflow (which tools, in which order, what to report)
signal: the same MCP server tools are called in the same sequence again and again
---
# mcp-skill

Integrations of public skill sets and MCP servers come later; this recipe only wraps a server you already use.

## Steps
1. Decide the placeholders: `<component>`, `<skill-name>`, `<routing-row>`, `<description>` (as in command-skill),
   `<server>` (the MCP server name) and `<tool>` (its main tool, `mcp__<server>__<tool>`).
2. Fill the placeholders in `files/` and copy it to the project dir.
3. Edit `SKILL.md`: list the tools in call order, the inputs each needs and what to report.
4. Allow the tools you trust with `permissions.allow` in the config (draft, apply-config); never put a secret
   into the skill.
5. Add `<component>` to `components`, render. Check `.claude/skills/<skill-name>/SKILL.md` and the CLAUDE.md row.
