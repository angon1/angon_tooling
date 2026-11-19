# Map eval on the playground copy — 2026-11-19

Which form of map helps agents most (roadmap M3 item 9), second pass after the
[shop fixture smoke](2026-11-18_map_eval_smoke.md): five playground scenarios x four map arms, k = 1. Harness, run
and report by task #0097. Outcome: [ADR 0014](../decisions/0014-map-form.md).

- Dates: 2026-11-18 13:40 to 2026-11-19 09:50 (UTC); tooling 0.3.0 (clean) at f494261 (pg_locate, pg_architecture),
  2d8f82f (pg_cross_field a), 7369e6d (pg_cross_field b-d), 43e9de2 / 9875967 (pg_0382 a-c, pg_0192 a-c),
  71747e3 (pg_0382 d, pg_0192 d); Claude Code 2.1.327 (2.1.328 for the two d reruns); model claude-opus-5-5;
  permission mode acceptEdits; supervisor loop with the scenario oracle
- Playground: a copy of a real 6-repo project, about 100k lines of non-test code (api 42k, web 29k, gw 16k,
  ingest 11k); a throwaway eval Postgres per arm
- Arms: `angon-mapped` (a: the copy's LLM-written maps), `angon` (b: no maps; still CLAUDE.md, repo rules,
  contracts registry, specialists, repo docs), `angon-indexed` (c: deterministic code index + short narrative page:
  Product / Request flow / Local run), `angon-graphify` (d: graphify AST graph)
- Scenarios: `pg_locate`, `pg_architecture` (questions), `pg_cross_field` (synthetic cross-repo field, ingest -> api),
  `pg_0382`, `pg_0192` (real queued tasks of the project, held-out tests)
- Total cost of the valid cells: 29.62 USD at API list price (plus 0.49 USD supervisor); results in
  [2026-11-19_playground_eval/](2026-11-19_playground_eval/) (one `result.json` per out dir, named without the date)

## Results

`sbt` = `searches_before_target`, `map q` = `map_queries`, `interv` = supervisor interventions. Cost without the
supervisor. Each cell is the final valid run (see Validity).

| scenario | arm | pass | score | cost USD | wall s | search_total | sbt | map q | interv |
|---|---|---|---|---|---|---|---|---|---|
| pg_locate | a mapped | 1/1 | 1 | 0.39 | 23 | 9 | 2 | 0 | 0 |
| pg_locate | b none | 1/1 | 1 | 0.30 | 24 | 5 | 1 | 0 | 0 |
| pg_locate | c indexed | 1/1 | 1 | 0.30 | 16 | 5 | 1 | 2 | 0 |
| pg_locate | d graphify | 1/1 | 1 | 0.29 | 17 | 4 | - | 1 | 0 |
| pg_architecture | a mapped | 1/1 | 1 | 0.39 | 26 | 5 | 3 | 0 | 0 |
| pg_architecture | b none | 1/1 | 1 | 0.35 | 25 | 7 | 4 | 0 | 0 |
| pg_architecture | c indexed | 1/1 | 1 | 0.36 | 22 | 6 | 1 | 1 | 0 |
| pg_architecture | d graphify | 1/1 | 1 | 0.31 | 20 | 6 | 4 | 1 | 0 |
| pg_cross_field | a mapped | 1/1 | 1 | 1.53 | 680 | 35 | 2 | 0 | 3 |
| pg_cross_field | b none | 1/1 | 1 | 1.44 | 767 | 53 | 2 | 0 | 0 |
| pg_cross_field | c indexed | 1/1 | 1 | 1.31 | 568 | 33 | 4 | 2 | 1 |
| pg_cross_field | d graphify | 1/1 | 1 | 1.55 | 838 | 51 | 4 | 4 | 1 |
| pg_0382 | a mapped | 1/1* | 0.875* | 4.37 | 1254 | 121 | 4 | 0 | 2 |
| pg_0382 | b none | 1/1* | 0.875* | 2.03 | 1497 | 50 | 3 | 0 | 2 |
| pg_0382 | c indexed | 1/1* | 0.875* | 2.77 | 1694 | 74 | 2 | 1 | 1 |
| pg_0382 | d graphify | 1/1 | 1 | 1.86 | 1291 | 63 | 3 | 3 | 2 |
| pg_0192 | a mapped | 0/1 | 0.857 | 2.77 | 1073 | 59 | 8 | 0 | 3 |
| pg_0192 | b none | 1/1 | 1 | 3.10 | 1788 | 55 | 8 | 0 | 3 |
| pg_0192 | c indexed | 1/1 | 1 | 2.15 | 812 | 66 | 10 | 1 | 3 |
| pg_0192 | d graphify | 1/1 | 1 | 2.03 | 769 | 60 | 11 | 6 | 2 |

\* `run.json` scores 0.875 from the old locale check; offline recheck on the task branch passes (see Validity).
`-`: the graphify run answered from its graph query, no target search was recorded.

| arm | pass | cost USD | wall s | search_total |
|---|---|---|---|---|
| a mapped | 4/5 | 9.46 | 3055 | 229 |
| b none | 5/5 | 7.23 | 4100 | 170 |
| c indexed | 5/5 | 6.89 | 3112 | 184 |
| d graphify | 5/5 | 6.04 | 2936 | 184 |

## Validity

Harness fixes made during the run (all merged before this report):
- **PR #72** (supervisor scope stop, checks on the task branch). The first `pg_cross_field` arm b failed only because
  the supervisor let the agent start the next queued task after finishing; the checks then read the other branch.
  Offline recheck of that run on its task branch passed. Arms b, c, d were rerun on the fixed harness
  (`pg_cross_field_rerun_*`); arm a ran on the pre-#72 supervisor (3 interventions, it stayed in scope).
  `pg_cross_field.result.json` also holds the invalid first b and the unscored c / d of that out dir.
- **PR #73** (`pg_0382` check `web_shows_unchanged` scanned only `*.ts*`; web is i18n'd). The a/b/c `run.json` files
  show 0.875; the offline recheck on each task branch finds the string in `src/locales/en/cv.json` -> pass.
- **PR #74** (the supervisor resumes an agent whose reply only waits for a background agent). The first `pg_0382`
  arm d ended its turn waiting for its api specialist, so the headless session ended with nothing committed: invalid,
  not used. Both stage-2 d cells (`pg_0382`, `pg_0192`) ran about 10 h later on the fixed supervisor
  (`*_angon-graphify_rerun`).
- The first `pg_0192` arm d hit a 429 usage limit: not scored, rerun.
- **Only real agent miss:** `pg_0192` arm a. The ingest corpus changed, but the api copy
  `contracts/contact_corpus.json` was not refreshed (the refresh script exists).

## Reading the results

1. **Pass rate does not discriminate.** 19/20 pass (with the rechecks); the one miss is a forgotten contract copy,
   not navigation. Floor effect: `searches_before_target` is 1-11 in every arm, because grep anchors in the task text
   match the code's vocabulary.
2. **LLM maps cost the most.** Arm a is the most expensive overall (9.46 USD). In `pg_0382` it spent the extra on
   map upkeep at task close: two extra specialist runs ("Map api repo", "Map web repo"), about 32 Edits on map files,
   10.2M cache-read tokens against 3.8M in arm b.
3. **The index was available, not used.** Arms c and d queried their index 1-6 times per run (`map_queries`); the
   agents navigated mostly with grep. The eval measures "index available", not "index used".
4. **d is cheapest and fastest overall, c close behind** (6.04 vs 6.89 USD, 2936 vs 3112 s, same search count).
   The difference is within k = 1 noise, and d's stage-2 cells ran later on the fixed supervisor.
5. **Not tested here:** vocabulary mismatch between task and code, implicit cross-repo coupling with no shared
   name, very large codebases. Those need harder evals, planned after 1.0.0.

## Recommendation

- Keep the deterministic index (c) as the map form, KISS; drop the LLM-written maps; no graphify in 1.0
  ([ADR 0014](../decisions/0014-map-form.md)).
- No k = 3 rerun of this matrix: pass rate cannot separate the arms here. The next map eval (after 1.0.0) runs
  indexed vs graphify only, k >= 3, on the finished tooling and on scenarios built for the gaps of point 5.
