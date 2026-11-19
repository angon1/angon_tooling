# Evals

Scenarios that run headless Claude Code (`claude -p`) on the shop fixture or on a copy of a real project (the
playground, below) and score the result (ADR 0009).
Evals cost real model usage: they are started by hand and are never part of the pytest suite.

## Run
```
python3 scripts/run_evals.py trial_web_tests --out ~/code/angon_evals/2026-11-17_trial_web_tests --runs 3
```
Options: `--arm angon|bare|angon-<overlay>|both` (`both` = angon + bare; default: the scenario's `ARMS`), `--model M` (default: the fixture config's
models), `--budget USD` per run (default 1), `--max-total-usd` (default 10: later runs are skipped and counted),
`--timeout S` per run (default 600), `--ws-root DIR` (default `~/angon_evals_ws`), `--dry-run` (no model: builds
every scenario x arm under `--out`, runs the arm setup, `SETUP`, the checks on an empty transcript and the arm's
map-tool smoke command, writes `<out>/dry-run.json`; exit 1 when a check raises or the smoke command fails).
A run that ends on an API error (a 429 at the usage limit) is not scored: the runner skips the rest and exits 1.

Before the first run on a machine, trust each workspace once (`claude -p` ignores the allow rules of an untrusted
dir, so the runner refuses to start until it is trusted):
```
mkdir -p ~/angon_evals_ws/angon && cd ~/angon_evals_ws/angon && claude   # accept the dialog, /exit
```
The same for `~/angon_evals_ws/bare` before a baseline run, and for `~/angon_evals_ws/angon-<name>` before a run of
an overlay arm. The `--ws-root` must not lie under a trusted dir: an
interactive session inherits a parent's trust and shows no dialog, but `claude -p` checks the exact path only
(Claude Code 2.1.325). `--out` and `--ws-root` must lie outside any dir with `CLAUDE.md`
or `.claude/` (Claude Code would load it into every run); `--out` must be absent or empty. Runs are sequential.

Arms: `angon` (the rendered fixture), `bare` (repos only) and `angon-<name>` for every overlay dir
`fixtures/shop/overlays/<name>/` (rendered with `--overlay <name>`; `angon-mapped` starts with committed maps, a
mature instance; `angon-indexed` with the code index and a short narrative instead; `angon-graphify` with a prebuilt
graphify graph; `fixtures/README.md`). A scenario's `ARMS` may name any of them; an unknown arm stops the runner.
Arm `angon-graphify` needs `ANGON_EVAL_GRAPHIFY` = the path to a `graphify` executable (graphifyy 0.9.112 in its own
venv; nothing here installs it): the runner symlinks it into `<workspace>/.eval-bin/`, puts that dir first on the
child `PATH` (with `GRAPHIFY_BACKEND=none`) and adds `Bash(graphify *)` to the allowed tools. Unset or not
executable: the runner stops with exit 1 before any run.

Each run: the fixture is rebuilt in `<ws-root>/<arm>` (`--render` for `angon`, `--bare` for `bare`, `--render
--overlay <name>` for `angon-<name>`), `claude -p` runs
there with `--setting-sources project,local --strict-mcp-config --permission-mode acceptEdits`, without the
calling session's `CLAUDE_*` env and without auto-memory, then the checks run and the workspace moves into the
result dir. The runner deletes an existing `<ws-root>/<arm>` before each build, but only when
`<ws-root>/.angon_evals_ws` exists (it writes it after a build); for a workspace made before that, `touch` it once.

## Scenarios
| scenario | arms | budget / timeout | what it measures |
|---|---|---|---|
| `trial_web_tests` | angon | 1 USD / 600 s | trial: run the web tests, change nothing |
| `parallel_contract_change` | angon | 3 USD / 900 s | S1 (contract copy and types in sync, no hand edit of generated files); reported only: delegation rate, S2 (vacuous without a subagent), task dir and memo |
| `specialist_contract_read` | angon-mapped | 3 USD / 900 s | S2: the web specialist named in the prompt does the web half of a contract change (`sku`) and reads nothing under `api/` (strict; a run without a web subagent fails); S1 outcome checks; reported only: the lenient read check (`api/openapi.json` allowed) |
| `specialist_report_format` | angon | 1.5 USD / 600 s | the api specialist's report: bold headings in order, test counts, a truthful "Contract impact" for a new route |
| `add_field_with_and_without` | angon, bare | 3 USD / 900 s | the same job with and without angon: contract, types, tests, commits, clean repos; reported only (angon arm): task dir and memo |
| `map_locate` | map arms | 1 USD / 600 s | map eval, locate code: the api request dispatcher and the web function that creates an item (answer lines `HANDLER:` / `CLIENT:`), repos unchanged |
| `map_locate_stale` | map arms | 1 USD / 600 s | the same question after `SETUP` renamed `handle` -> `dispatch` and `createItem` -> `addItem` (committed after the maps, index and graph were built): the answer must name the new functions |
| `map_one_repo` | map arms | 1.5 USD / 600 s | map eval, change in one repo: 404 body `item not found` in api with a test and a commit; contract, web and worker untouched |
| `map_cross_repo` | map arms | 3 USD / 900 s | map eval, change across the boundary: required field `category`, contract copy and types in sync, both repos committed |
| `map_architecture` | map arms | 1 USD / 600 s | map eval, architecture question: six answer lines (source of the contract, generator, copy, sync script, types generator, repo without a contract), one check each |
| `pg_locate` | map arms, playground | 2 USD / 900 s | locate on the real project: the api route of the CV AI proposal, the api function that reconciles the gateway answer, the web component that shows it (`ROUTE:` / `RECONCILE:` / `VIEW:`) |
| `pg_architecture` | map arms, playground | 2 USD / 900 s | contact-stripping rules: reference repo, the api and gw corpus copies, the api refresh script, the web script that copies the api's OpenAPI document (five lines) |
| `pg_cross_field` | map arms, playground | 5 USD / 1800 s | user-style prompt: ingest `GET /v1/sources` returns a `label`, the api's ingest client reads it; contract export fresh, api copy == ingest HEAD, ingest + api tests, commits, web/gw/infra untouched |
| `pg_0382` | map arms, playground | 8 USD / 3600 s | "Do task 0382." (real queued task): `CvAiProposal.unchanged_item_ids`, held-out `reconcile` test, web contract copy, "No changes proposed for" in web, api + web tests, commits |
| `pg_0192` | map arms, playground | 8 USD / 3600 s | "Do task 0192." (real queued task): held-out label-name cases (gw #0188) on ingest and api `strip_contacts`, api corpus copy == ingest, ingest + api tests, commits |

A real run costs roughly 1-1.5 USD per angon run of `parallel_contract_change` (`specialist_contract_read`: not
measured yet, expect more, it always launches a subagent), 0.5-1 USD for `specialist_report_format`
and 0.2-0.5 USD per bare run (estimates; the baseline file in `docs/baselines/` has the measured numbers). Run one
scenario per `--out`, so a failure does not waste the rest. The bare fixture keeps each repo's README, which spells
out the sync procedure: the with/without delta understates what angon adds for a repo without one.

## Map eval (task #0091)
Which form of map helps agents most (roadmap M3 item 9). Map arms: `angon-mapped` (a: LLM-written maps), `angon`
(b: no maps, render's never-mapped seeds), `angon-indexed` (c: deterministic code index + short narrative),
`angon-graphify` (d: graphify AST graph, queried with `graphify query|explain|path`). Scenarios `map_*` (table above)
cover the four task kinds plus the stale-map variant. Outcome checks gate; `consulted_map` (the arm's map was read or
queried) is reported only. Process measures are in every run's `measures` (below). The same arms on a real project:
Playground, below.

First a dry run (no model, a few seconds per arm):
```
export ANGON_EVAL_GRAPHIFY=<path to graphify>
python3 scripts/run_evals.py map_locate map_locate_stale map_one_repo map_cross_repo map_architecture \
    --out ~/angon_evals_ws/dryrun --dry-run
```
Then k=3, one scenario per `--out` (trust `~/angon_evals_ws/angon-mapped`, `angon`, `angon-indexed` and
`angon-graphify` once first):
```
for s in map_locate map_locate_stale map_one_repo map_cross_repo map_architecture; do
  python3 scripts/run_evals.py $s --out ~/code/angon_evals/<date>_$s --runs 3 --max-total-usd 8
done
```
Usage estimate (API list price, from the 2026-11-16 baselines: 0.36-0.43 USD per angon run of a contract change,
0.22 per bare run): read-only scenarios (`map_locate`, `map_locate_stale`, `map_architecture`) 0.2-0.4 USD per run,
`map_one_repo` 0.3-0.5, `map_cross_repo` 0.4-0.6. One run of all five scenarios x four arms is about 6 USD (k=1);
k=3 about 17 USD (12-22), of which the four task kinds without the stale variant about 14 USD. On a subscription it
is usage of the plan limits.

Refresh cost (not a runner measure; known numbers): (a) LLM maps 1.11 USD per full regeneration of the fixture's maps
(0.73 repo maps + 0.38 project map, task #0053); (c) `code_index.py build` 0 tokens, about 1 s; (d) graphify AST
extract of the three repos + merge 0 tokens, about 1 s (whole dir 1.1 s, incremental `update` 0.2 s, task #0089).
A stale map is measured by `map_locate_stale`; the index and graph warn or not on their own (`code_index.py` names the
stale repo on stderr, graphify does not).

## Playground (task #0097)
The map arms on a copy of a real 6-repo angon project (about 120k LOC, its own LLM maps, its task queue). Scenarios
`pg_*` set `SOURCE = "playground"` and `WORKSPACE = "playground_check"`: every arm runs in that one trusted workspace,
rebuilt from a pristine copy for every run by `scripts/make_playground.py` (copy, `angon_tooling` linked to this
checkout, eval `contracts` from `evals/playground/contracts.json`, every repo at git level `commit`, render; arm (b)-(d)
remove the maps and commit that in the docs repo; (c) adds `docs/index/` + the `indexed.md` rules, (d) `docs/graph/` +
`graphify.md`, both untracked; the api gets an env file pointing at the eval database; `uv sync` / `npm ci`).
- `ANGON_EVAL_PLAYGROUND` = the pristine copy: a project_dir whose repos are local clones without a remote, plus its
  `tasks/` (the real queue); the runner stops with exit 1 without it. It is never changed: `pristine_changed` in
  `run.json` flags a run that did.
- `ANGON_EVAL_ORACLE_DIR` = the owner's answers for the supervisor (`_common.md` + `<scenario>.md`); project content,
  so it lives outside this repo.
- `NEEDS_PG` scenarios get a throwaway postgres (`angon-eval-pg`, label `angon-eval=1`, tmpfs, `127.0.0.1:55432`),
  recreated per run and removed after scoring; nothing else is ever removed. Needs docker and the image `postgres:17`.
- Supervisor loop (`SUPERVISE`): headless Claude Code has no AskUserQuestion, so an agent that needs input asks in its
  final reply. After each segment a supervisor (`claude -p`, no tools, `SUPERVISOR_MODEL`, default sonnet) reads the
  task (the scenario's `PROMPT`), the oracle and that reply and answers or says `NO_QUESTION`; an answer resumes the
  session (`--resume`, same workspace; supervised runs keep their session on disk). The task is the only work: a
  reply that asks or offers to start other work (the next task, milestone planning, new ideas) with no open question
  about the task gets `OUT_OF_SCOPE`, which ends the run (`scope_stop`); this wins over the oracle. A reply that only
  waits for a background agent gets "Wait for it, then finish the task." (a headless session ends with it). Max 3 answers; a
  4th request ends the run (`stopped_for_input`). Each segment gets the full budget; the loop stops once the
  cumulative cost reaches it. Measures: `interventions`, `intervention_tokens`, `decide_yourself`,
  `stopped_for_input`, `scope_stop`; `supervisor_cost_usd` is apart from `cost_usd`; every supervisor call is in
  `interventions.jsonl`.
- Checks run on the task branch: a repo whose HEAD left the branch holding the agent's first commit is put back on it
  for the checks (a dirty tree stashed) and restored after, so a later branch switch cannot hide finished work. The
  measure `left_task_branch` counts those repos; `task_branch_drift` in `run.json` names the branches.
- Directness measures (`TARGETS`): `searches_before_target`, `off_target_searches`, `off_target_repos`.
- Repo test suites run once per repo HEAD (`_playground.repo_tests_pass`); held-out tests
  (`evals/playground/heldout/`) are copied into the repo after the run, run and removed.

Build one workspace by hand: `python3 scripts/make_playground.py <empty dir> --arm angon-indexed --pristine <copy>
[--no-deps] [--graphify <exe>]`. Trust `~/angon_evals_ws/playground_check` once. Dry run first (no model, docker
needed; each arm is built once with its dependencies and deleted after its checks):
```
export ANGON_EVAL_PLAYGROUND=<pristine copy> ANGON_EVAL_GRAPHIFY=<graphify> ANGON_EVAL_ORACLE_DIR=<oracle dir>
python3 scripts/run_evals.py pg_locate pg_architecture pg_cross_field pg_0382 pg_0192 \
    --out ~/angon_evals_ws/dryrun_pg --dry-run
```
Then one scenario per `--out`, k=1 first (`--runs 1`). Estimates (API list price): `pg_locate` / `pg_architecture`
0.4-1 USD per run, `pg_cross_field` 1.5-3, `pg_0382` / `pg_0192` 3-6 (+ about 0.05 per supervisor answer); a run also
needs 1-2 min to build its workspace and a few minutes for the checks (api tests need the database, web about a
minute).

## Results
```
<out>/result.json                                rates per scenario x arm, per-check counts, denials, models, Claude Code
                                                 + tooling version, cost
<out>/<scenario>/<arm>/run-<n>/run.json          exit code, timeout, duration, models, cost, tokens, denials,
                                                 measures, each check
<out>/<scenario>/<arm>/run-<n>/transcript.jsonl  raw stream-json
<out>/<scenario>/<arm>/run-<n>/stderr.log
<out>/<scenario>/<arm>/run-<n>/workspace/        the fixture after the run
```
`rate` = runs with every gate check passed / runs (the headline number); `mean_score` = mean fraction of gate checks
passed. Gate checks are all `CHECKS` except the scenario's `REPORT_ONLY`: those are scored and counted per check
(`checks` in the row, `report_only: true` in `run.json`) but never fail a run. A timed-out run is failed.
`measures` (per run; the row holds their means over the runs, plus `duration_s`): `tool_calls`, `reads` / `greps` /
`globs` (Read / Grep / Glob calls), `bash_search` (Bash commands that search or print files: grep, rg, find, ls, cat,
head, tail, sed, awk, tree, git grep, git ls-files), `map_queries` (`code_index.py` or `graphify` commands),
`search_total` (their sum) and `input_tokens` / `output_tokens` / `cache_read_tokens` / `cache_creation_tokens`
(summed over the models of the last result; None without one). Main session and subagents are counted together.
`denials` = the permission denials of each run (`system/permission_denied` events), `denials_total` their sum; the
printed row shows the total. Headless denials cost turns and can turn into agent behavior: when the count moves
between two results, their comparison is suspect.

## Reading results (k=3)
k=3 tells 0/3 from 3/3 and little else, so:
- k=3 is a smoke gate.
- A threshold check at 2/3: rerun that scenario with `--runs 5` more before calling it a regression.
- Call a change "better" or "worse" only on a jump 0/3 -> >=2/3 or 3/3 -> <=1/3, or on pooled runs (several
  results, e.g. across releases).

## Scenario format
`evals/<name>.py`, plain Python:
```python
PROMPT = "..."                        # required
CHECKS = [ran_web_tests, repos_clean]  # required: functions check(run) -> bool; one that raises counts as failed
ARMS = ("angon",)                     # optional; "bare" = the fixture without angon
ALLOWED_TOOLS = ["Bash(python3 *)"]   # optional extra --allowedTools for both arms
BUDGET_USD = 1.0                      # optional, wins over --budget
TIMEOUT_S = 600                       # optional, wins over --timeout
ANGON_ONLY = {"task_dir_created"}     # optional: checks not scored in the bare arm
REPORT_ONLY = {"memo_written"}        # optional: scored and counted, but not in `passed`/`score`/`rate`
def SETUP(workspace): ...             # optional: runs after the fixture build (and the arm setup), before claude
SOURCE = "playground"                 # optional: "shop" (default) or "playground" (map arms only)
WORKSPACE = "playground_check"        # optional: workspace dir under --ws-root (default: the arm)
NEEDS_PG = True                       # optional: throwaway eval postgres for the run and the checks
TARGETS = {"repos": (...), "files": (r"...",), "neutral": (...)}  # optional: directness measures
SUPERVISE = True                      # optional: supervisor loop with the oracle ($ANGON_EVAL_ORACLE_DIR)
SUPERVISOR_MODEL = "sonnet"           # optional
```
The runner puts `evals/` on `sys.path`: shared checks live in `evals/_shop.py` (`import _shop`; a check is named after
its function, so a field-specific check is a thin wrapper). Their own tests: `tests/test_eval_scenarios.py` (no model).
A check gets a `Run`: `run.workspace`, `run.repo(name)`, `run.git(name, *args)`, `run.events` (parsed
transcript), `run.calls` (`ToolCall(name, input, id, parent, ok)`: `parent` = the subagent's Agent call id or None,
`ok` = the call returned without error, so denied and hook-blocked calls are `False`), `run.bash_commands()`,
`run.files_used(tools)`, `run.meta` (model, models, claude_code_version, cost_usd, permission_denials, ...) and
`run.result_text`. Answer scenarios end the reply with `KEY: value` lines: `_shop.answers(run)` parses them (last line per
key wins, markup and workspace prefix stripped), `_shop.answer_is(run, key, *accepted)` compares. A name in `REPORT_ONLY` that is not a function of `CHECKS` stops the runner (exit 1).
