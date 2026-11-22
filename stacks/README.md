# Stacks

A stack is compact, opinionated knowledge about one technology. You assign stacks per repo in
`.claude/angon.config.json` (`repos[].stacks`). `angon.py discover` suggests them from the detected technology tokens
(`repos[].tech`), and `angon-init` confirms them with the user. Empty repos get theirs from the project description.

Format:
```
---
description: one line
tech_tokens: comma, separated, tokens   # matched against the tech detected by `discover`
---
## Rules        # short, imperative; goes into the repo's path-scoped rule (.claude/rules/angon-repo-<alias>.md)
## Knowledge    # longer reference; goes into the repo specialist agent's prompt only
```

Keep Rules short. They are loaded into the context of any agent (coordinator or specialist) that reads files of
that repo; the specialist agent only points to the repo rule, so a rule is never in its context twice.
Add a stack by dropping a file here (or in a project's `angon_local/stacks/`) and re-rendering.
