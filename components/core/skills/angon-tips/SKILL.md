---
name: angon-tips
description: Show the user what angon gives them in this project — one line per enabled component, then the skills with their triggers, the hooks and what they do, and the make targets of one component on request. Use when the user asks what tools, skills, commands or hooks there are, what triggers them, or how to use angon here.
argument-hint: "[<component>]"
---

# angon-tips

Arguments: `$ARGUMENTS`

Run `make -f .claude/angon/tips.mk` (no argument) or `make -f .claude/angon/tips.mk m=<component>` and show
the output as it is. If `make` is missing, read `.claude/angon/tips.mk` and show its text for that part instead.
After the index, offer to expand one component; for a question about one skill or hook, open its file under
`.claude/skills/` or `.claude/angon/hooks/` and answer in a few lines.
