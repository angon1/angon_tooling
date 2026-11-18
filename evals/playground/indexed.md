
# Code index (map variant (c), eval)

- Before Glob/Grep, ask the code index: `python3 .claude/angon/bin/code_index.py query "<words>"` (one line per hit: symbol, kind, repo/file:line, first doc line); narrow or list without words with `--repo R`, `--kind function`, `--name 'create|update'`, `--names-only`.
- For one symbol and its direct neighbours (members, importers, contract edges, callers in other repos): `python3 .claude/angon/bin/code_index.py explain <symbol>` (full docstring too; `repo:name` when it is ambiguous).
- For the overview (product, request flow, local run) read `docs/index/narrative.md`.
- Exit 3 = ambiguous (candidates listed), exit 4 = no match: then fall back to Glob/Grep.
- The maps (`docs/project-map.md`, `docs/repos/`, `docs/api-contracts.md`, `docs/change-recipes.md`) stay unfilled on purpose here: ignore "never mapped" in the session status and do not run the map skills.
