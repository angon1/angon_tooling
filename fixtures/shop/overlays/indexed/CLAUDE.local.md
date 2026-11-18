# Code index (map variant (c))

- Before Glob/Grep, ask the code index: `python3 .claude/angon/bin/code_index.py query "<words>"` (one line per hit: symbol, kind, repo/file:line, first doc line).
- For one symbol and its direct neighbours (members, importers, contract edges, callers in other repos): `python3 .claude/angon/bin/code_index.py explain <symbol>` (`repo:name` when it is ambiguous).
- For the overview (product, request flow, local run) read `docs/index/narrative.md`.
- Exit 3 = ambiguous (candidates listed), exit 4 = no match: then fall back to Glob/Grep.
- The repo maps under `docs/repos/` stay unfilled on purpose here: ignore "never mapped" in the session status and do not run the map skills.
