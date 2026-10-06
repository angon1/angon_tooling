# Stack profiles

A profile is compact, opinionated knowledge about one technology. You assign profiles per repo in
`.claude/angon.config.json` (`repos[].profiles`). `angon.py discover` suggests them from detected stack tokens,
and `angon-init` confirms them with the user. Empty repos get theirs from the project description.

Format:
```
---
description: one line
stack_tokens: comma, separated, tokens   # matched against the stack detected by `discover`
---
## Rules        # short, imperative; goes into the repo's path-scoped rule (.claude/rules/angon-repo-<alias>.md)
## Knowledge    # longer reference; goes into the repo specialist agent's prompt only
```

Keep Rules short. They are loaded into the coordinator's context whenever it touches files of that repo.
Add a profile by dropping a file here and re-rendering.
