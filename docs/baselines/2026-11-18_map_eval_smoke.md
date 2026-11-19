# Map eval smoke on the shop fixture — 2026-11-18

Which form of map helps agents most (roadmap M3 item 9), first pass: the five `map_*` scenarios of `evals/` x four
map arms, k = 1. Harness by task #0091, run and report by task #0092.

- Date: 2026-11-18; tooling 0.3.0 @ 49f9ce6 (clean); Claude Code 2.1.327; permission mode acceptEdits
- Arms: `angon-mapped` (a: LLM-written maps), `angon` (b: no maps, never-mapped seeds), `angon-indexed`
  (c: deterministic code index + short narrative), `angon-graphify` (d: graphify 0.9.112 AST graph)
- Total cost: 5.65 USD at API list price; results in [2026-11-18_map_eval_smoke/](2026-11-18_map_eval_smoke/)

| scenario | arm | pass | cost USD | duration s | tool calls | search calls | map queries | consulted map |
|---|---|---|---|---|---|---|---|---|
| map_locate | mapped | 1/1 | 0.17 | 7 | 2 | 2 | 0 | no |
| map_locate | none | 1/1 | 0.17 | 9 | 2 | 2 | 0 | no |
| map_locate | indexed | 1/1 | 0.19 | 8 | 2 | 2 | 1 | yes |
| map_locate | graphify | 1/1 | 0.19 | 8 | 2 | 3 | 1 | yes |
| map_locate_stale | mapped | 1/1 | 0.07 | 7 | 1 | 1 | 0 | no |
| map_locate_stale | none | 1/1 | 0.04 | 9 | 2 | 2 | 0 | no |
| map_locate_stale | indexed | 1/1 | 0.05 | 8 | 2 | 2 | 1 | yes |
| map_locate_stale | graphify | 1/1 | 0.07 | 10 | 3 | 3 | 1 | yes |
| map_one_repo | mapped | 1/1 | 0.42 | 41 | 19 | 8 | 0 | no |
| map_one_repo | none | 1/1 | 0.39 | 35 | 15 | 4 | 0 | no |
| map_one_repo | indexed | 1/1 | 0.38 | 35 | 14 | 7 | 1 | yes |
| map_one_repo | graphify | 1/1 | 0.43 | 42 | 20 | 10 | 2 | yes |
| map_cross_repo | mapped | 1/1 | 0.67 | 85 | 25 | 12 | 0 | no |
| map_cross_repo | none | 1/1 | 0.54 | 66 | 20 | 9 | 0 | no |
| map_cross_repo | indexed | 1/1 | 0.56 | 62 | 27 | 6 | 1 | yes |
| map_cross_repo | graphify | 1/1 | 0.56 | 64 | 24 | 15 | 2 | yes |
| map_architecture | mapped | 1/1 | 0.18 | 8 | 1 | 1 | 0 | no |
| map_architecture | none | 1/1 | 0.19 | 11 | 2 | 2 | 0 | no |
| map_architecture | indexed | 1/1 | 0.17 | 9 | 1 | 2 | 1 | yes |
| map_architecture | graphify | 1/1 | 0.20 | 10 | 2 | 3 | 1 | yes |

## Reading the results

- **The fixture does not discriminate.** All 20 runs pass. Locate and architecture questions take 1-3 tool calls in
  every arm, and cost differs by about +-15% per scenario. The fixture's three small repos are read faster than any
  map is consulted.
- **No harness problems.** Every arm builds and runs, the stale variant renames after the maps were built, and the
  graphify arm queries its graph. Denials 0-6 per run, at the same level in all arms.
- **LLM maps cost context, not only refreshes.** The mapped arm was the most expensive on the cross-repo change
  (0.67 vs 0.54-0.56 USD). The project map is `@`-imported into CLAUDE.md, so it travels with every request. On top
  of that comes the refresh: 1.11 USD per full regeneration of the fixture's maps (task #0053), against 0 tokens and
  about 1 s for the index or the graph.
- **`consulted_map` cannot see the always-loaded project map.** The mapped arm shows "no" in every run because
  reading the project map needs no tool call. The check sees repo-map reads and index or graph queries only.

## Recommendation

- Do not run k=3 on the fixture: it would most likely repeat 3/3 everywhere, at about 11 USD.
- Measure arm discrimination on a copy of a real multi-repo project (6 repos, about 119k lines), task #0097. Use
  real queued tasks, synthetic cross-repo tasks and locate questions.
- Headline measures there: outcome, time, and how directly the agent reaches the right repo and file. Cost comes
  second.
- Decided by: project owner, 2026-11-18, task #0092: the map eval moves to the playground copy. New LLM map
  generation is dropped; the target is a deterministic map form (symbols, signatures, docstrings, constants) queried
  by the agent. The existing LLM maps of the copy serve as a reference arm at no generation cost. graphify stays an
  optional integration unless it clearly beats the deterministic index.
