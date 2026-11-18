# graphify (map variant (d))

This project has a code knowledge graph at `docs/graph/merged.json` (graphify, AST only, repos api, web, worker).

- Run `graphify query "<question>" --graph docs/graph/merged.json` from the project dir before your first grep, search or source-file read for a codebase question, and put this rule in every subagent prompt that explores code. Read raw files only for lines the graph or an earlier read already located.
- Use `graphify explain "<concept>" --graph docs/graph/merged.json` for one node and its neighbours, `graphify path "<A>" "<B>" --graph docs/graph/merged.json` for relationships.
- Node ids carry the repo (`api::app_handle`); `src=` paths are relative to that repo. The graph has no edges between repos: check cross-repo links (contracts) in the code.
- The repo maps under `docs/repos/` stay unfilled on purpose here: ignore "never mapped" in the session status and do not run the map skills.
