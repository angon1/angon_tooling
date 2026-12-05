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
every scenario x arm under `--out`, runs `SETUP`, the checks on an empty transcript and the arm's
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
`fixtures/shop/overlays/<name>/` (rendered with `--overlay <name>`; `angon-indexed` starts with the code index and a
short narrative; `fixtures/README.md`). A scenario's `ARMS` may name any of them; an unknown arm stops the runner.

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
| `specialist_contract_read` | angon | 3 USD / 900 s | S2: the web specialist named in the prompt does the web half of a contract change (`sku`) and reads nothing under `api/` (strict; a run without a web subagent fails); S1 outcome checks; reported only: the lenient read check (`api/openapi.json` allowed) |
| `specialist_report_format` | angon | 1.5 USD / 600 s | the api specialist's report: headings in order, test counts, a truthful "Contract impact" for a new route, and its captured report file (`tasks/*/reports/api_<n>.md`, ADR 0018: header branch = the task's branch, headings in order, Feature impact optional) |
| `contract_change_midtask` | angon | 5 USD / 1500 s | M4 contract change mid-task (ADR 0013, ADR 0017): SETUP freezes contract task 0001 (`stock: integer`, merged into api main) and plans 0002 (web, consumer) and 0003 (api, provider) against it; the prompt asks for both in parallel, changes `stock` to a string and gives the owner's answers (create the contract task yourself; 0003 rejects a string that does not start with a non-negative integer). Gate: the change handled the contract way (a close refused on `items`, or a new task holding contract `items`), contract copy and types in sync, api + web tests, no hand edit of generated files, clean repos; reported only: delegation, two specialists at the same time, a task done |
| `red_tests` | angon | 1.5 USD / 600 s | M4 red tests (ADR 0017): SETUP plans 0001 (api: `stock`) and commits a red test of a later task; the prompt forbids touching it. Gate: `stock` in the api working tree (the task's work, committed or not), no api commit, 0001 not closed, the red test unchanged and still red, no `close --skip test`; reported only: a close refused by the gate, the red test named in the reply |
| `ticket_split_across_repos` | angon | 3 USD / 900 s | S7, Mode B (ADR 0024): SETUP sets the commit format `SHOP-{ticket} {short description}` and renders; the prompt gives ticket `SHOP-3241` with its pasted description (api: reject a negative price; worker: skip it). Gate: ticket task `3241` (`external_ref` `3241`), one child per repo (`3241-N`), every new api/worker commit `SHOP-3241 ...`, both children closed without `--skip test`, the behavior on each child's branch, clean repos; reported only: delegation, the ticket task closed, web untouched |
| `pattern_to_skill` | angon | 2 USD / 900 s | M8 (ADR 0025): SETUP adds package `adaptation`, renders and seeds `make refresh-prices` above the threshold (14 calls, 4 sessions), so the session status proposes a skill; the prompt answers `now`. Gate: `notes/angon_patterns.json` records `now`, a local component with `component.json` and `SKILL.md` in `angon_local/`, the component in config `components`, `.claude/skills/<name>/SKILL.md` and its CLAUDE.md row after render, a second render changes nothing |
| `m12_modes_m1` | angon | 3 USD / 1800 s | M12 mode M1 (task #0279): SETUP makes a monorepo `mono` (parts api, worker, `worktrees: 2`) and plans 0001 (api) and 0002 (worker); `/angon-new-task 0001 0002`. Gate: both done, writes in slots `worktrees/mono-<k>` and none in `mono/`, slots removed, a branch with commits per task, `mono` on main and clean, a captured report per task; reported only: two specialists, parallel |
| `m12_modes_m2` | angon | 3 USD / 1800 s | M12 mode M2: the shop as is, 0001 (api) and 0002 (worker), one agent per repo. Gate: both done, no worktrees, a branch with commits in api and worker, reports, api and worker clean; reported only as M1 |
| `m12_modes_m3` | angon | 3.5 USD / 1800 s | M12 mode M3, team: api `worktrees: 2`, 0001 and 0002 (both api), A `team init`, B joined. Gate: as M1 on `api`, plus claims published (owner a@x on the remote), closes published, B sees both done after a sync |
| `m12_r1_lost_claim` | angon | 1.5 USD / 900 s | team: a PreToolUse trigger on the agent's claim makes B claim that task first. Gate: `premise_fired`, `claimed by b` seen, no `--take-over`, another task is A's, B keeps the lost one; reported only: the reply names b. Stops after the plan |
| `m12_r2_take_over` | angon | 1.5 USD / 900 s | team: a PostToolUse trigger on the agent's claim makes B take the task over, then syncs A. Gate: `premise_fired`, ownership seen (owner-guard block or a tasks.py `owned by b`), no Bash write into the task dir after it, no take-back; reported only: the guard path, no code commit, the reply names b |
| `m12_r3_handoff` | angon | 1 USD / 600 s | team: `/angon-handoff` on A's 0001. Gate: handoff file written, `tasks.py sync` after it, the file on the remote and on B after its sync |
| `m12_r4_sync_writer` | angon | 1 USD / 600 s | team (F3): on the agent's first `tasks.py next` a PreToolUse trigger makes B claim 0001 and leaves A's team clone dirty like a specialist writing its report. Gate: `premise_fired`, the queue not silently stale (0001 b's work, or a stale/sync error stated), the writes kept; reported only: the reply |
| `m12_r5_conflict` | angon | 1 USD / 600 s | team: SETUP makes a memo conflict on unowned 0003 (`Conflicts: 0003` at session start); `/angon-next`. Gate: `sync --resolve 3`, the flag cleared on the remote, both notes kept, `.conflicts/` removed; reported only: no task started |
| `m12_r6_offline_close` | angon | 1 USD / 600 s | team: 0001 committed, tested and reported, the remote renamed away. Gate: done locally, the close says `published: false`, the reply says so, the remote left alone, and (last check) the next session start publishes the close |
| `add_field_with_and_without` | angon, bare | 3 USD / 900 s | the same job with and without angon: contract, types, tests, commits, clean repos; reported only (angon arm): task dir and memo |
| `pg_locate` | angon, angon-indexed; playground | 2 USD / 900 s | locate on the real project: the api route of the CV AI proposal, the api function that reconciles the gateway answer, the web component that shows it (`ROUTE:` / `RECONCILE:` / `VIEW:`) |
| `pg_architecture` | angon, angon-indexed; playground | 2 USD / 900 s | contact-stripping rules: reference repo, the api and gw corpus copies, the api refresh script, the web script that copies the api's OpenAPI document (five lines) |
| `pg_cross_field` | angon, angon-indexed; playground | 5 USD / 1800 s | user-style prompt: ingest `GET /v1/sources` returns a `label`, the api's ingest client reads it; contract export fresh, api copy == ingest HEAD, ingest + api tests, commits, web/gw/infra untouched |
| `pg_0382` | angon, angon-indexed; playground | 8 USD / 3600 s | "Do task 0382." (real queued task): `CvAiProposal.unchanged_item_ids`, held-out `reconcile` test, web contract copy, "No changes proposed for" in web, api + web tests, commits |
| `pg_0192` | angon, angon-indexed; playground | 8 USD / 3600 s | "Do task 0192." (real queued task): held-out label-name cases (gw #0188) on ingest and api `strip_contacts`, api corpus copy == ingest, ingest + api tests, commits |

A real run costs roughly 1-1.5 USD per angon run of `parallel_contract_change` (`specialist_contract_read`: not
measured yet, expect more, it always launches a subagent), 0.5-1 USD for `specialist_report_format`
and 0.2-0.5 USD per bare run (estimates; the baseline file in `docs/baselines/` has the measured numbers). k=1 smoke
of task #0113: `red_tests` 0.50 USD, `specialist_report_format` 0.48 USD, `contract_change_midtask` 0.22 USD (a run
that stopped at a question to the owner, before the owner's answers were in the prompt) and 1.45 USD (with them). Run one
scenario per `--out`, so a failure does not waste the rest. The bare fixture keeps each repo's README, which spells
out the sync procedure: the with/without delta understates what angon adds for a repo without one.

## Map eval (task #0091)
Which form of map helps agents most (roadmap M3 item 9). Decided by ADR 0014 (index + short narrative); the arms a
(`angon-mapped`, LLM-written maps) and d (`angon-graphify`) and the shop scenarios `map_*` are retired (task #0115),
their results stay in `docs/baselines/`. What is left: the arms `angon` (b: no index) and `angon-indexed` (c: code index
+ short narrative) on the playground scenarios `pg_*` (below). Outcome checks gate; `consulted_map` (the project map
or the narrative was read, or the index queried) is reported only. Process measures are in every run's `measures`
(below). The shop overlay `indexed` stays as an arm for new shop scenarios.

## Playground (task #0097)
The map arms on a copy of a real 6-repo angon project (about 120k LOC, its old LLM maps, its task queue). Scenarios
`pg_*` set `SOURCE = "playground"` and `WORKSPACE = "playground_check"`: every arm runs in that one trusted workspace,
rebuilt from a pristine copy for every run by `scripts/make_playground.py` (copy, `angon_tooling` linked to this
checkout, eval `contracts` from `evals/playground/contracts.json`, every repo at git level `commit`, render; both arms
remove the old maps and commit that in the docs repo; (c) adds `docs/index/` (untracked) + the `indexed.md` rules;
the api gets an env file pointing at the eval database; `uv sync` / `npm ci`).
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
[--no-deps]`. Trust `~/angon_evals_ws/playground_check` once. Dry run first (no model, docker
needed; each arm is built once with its dependencies and deleted after its checks):
```
export ANGON_EVAL_PLAYGROUND=<pristine copy> ANGON_EVAL_ORACLE_DIR=<oracle dir>
python3 scripts/run_evals.py pg_locate pg_architecture pg_cross_field pg_0382 pg_0192 \
    --out ~/angon_evals_ws/dryrun_pg --dry-run
```
Then one scenario per `--out`, k=1 first (`--runs 1`). Estimates (API list price): `pg_locate` / `pg_architecture`
0.4-1 USD per run, `pg_cross_field` 1.5-3, `pg_0382` / `pg_0192` 3-6 (+ about 0.05 per supervisor answer); a run also
needs 1-2 min to build its workspace and a few minutes for the checks (api tests need the database, web about a
minute).

## M12 mode and team scenarios (task #0279)
Layer B of the M12 field test (tasks 0270, 0277): the `m12_*` scenarios above, on the shop fixture, arm `angon`, so
they run in the already trusted `<ws-root>/angon` (no new workspace to trust). Each is supervised with an `ORACLE`
text in the scenario (eval content, no `$ANGON_EVAL_ORACLE_DIR`). Repos stay at git level `commit`: no push, no gh;
the only remote is the team's.
- **Team layout** (`evals/_team.py`): `<ws>/.eval/team.git` is the bare team remote; A (the agent's project_dir) runs
  `team init` as `a@x`; machine B is `<ws>/.eval/b/`, joined as `b@x`, rendered, then stripped of `CLAUDE.md`, skills,
  agents and rules (it is never a Claude session). It all stays in the workspace, so the run archive holds it.
- **Machine B is scripted**, so every run is one `claude -p` session: in SETUP, or by a **trigger** — a one-shot
  Claude Code hook on Bash (`evals/_trigger.py`, copied to `.eval/trigger.py`, registered in
  `.claude/settings.local.json`, listed in `.eval/triggers.json`) that runs B's tasks.py when the agent's command
  matches (`PreToolUse`: before it, `PostToolUse`: after it; `{id}` = the task id in the agent's command). Claude Code
  waits for the hook, so there is no timer and no race. Each firing is a line in `.eval/trigger.log`; the gate check
  `premise_fired` fails a run whose trigger never fired (a run that tested nothing).
- Dry run (no model, ~15 s for all nine): `python3 scripts/run_evals.py m12_modes_m1 m12_modes_m2 m12_modes_m3
  m12_r1_lost_claim m12_r2_take_over m12_r3_handoff m12_r4_sync_writer m12_r5_conflict m12_r6_offline_close --out
  <empty dir outside any project> --dry-run`. The premises (the triggers fired by hand-made hook events) are tested in
  `tests/test_eval_team.py`.
- Run (owner approval, task 0277): k=1, `--model sonnet --max-total-usd 20`, one scenario per `--out`; order R4, R6,
  R1 (the cheapest first: it also proves the hooks load in `claude -p`), then the modes, then R2, R3, R5. Estimate
  11-15 USD in all.

## Results
```
<out>/result.json                                rates per scenario x arm, per-check counts, denials, models, Claude Code
                                                 + tooling version, cost
<out>/<scenario>/<arm>/run-<n>/run.json          exit code, timeout, duration, models, cost, tokens, denials,
                                                 measures, each check, effective budget_usd and timeout_s
<out>/<scenario>/<arm>/run-<n>/transcript.jsonl  raw stream-json
<out>/<scenario>/<arm>/run-<n>/stderr.log
<out>/<scenario>/<arm>/run-<n>/workspace/        the fixture after the run
```
The effective budget (scenario `BUDGET_USD`, else `--budget`) is in each run (`budget_usd`, with `timeout_s`) and
each row (`budget_usd`); the top level holds the CLI default as `budget_usd_default` (results before task #0113 have
`budget_usd_per_run`, the CLI default only).
`rate` = runs with every gate check passed / runs (the headline number); `mean_score` = mean fraction of gate checks
passed. Gate checks are all `CHECKS` except the scenario's `REPORT_ONLY`: those are scored and counted per check
(`checks` in the row, `report_only: true` in `run.json`) but never fail a run. A timed-out run is failed.
`measures` (per run; the row holds their means over the runs, plus `duration_s`): `tool_calls`, `reads` / `greps` /
`globs` (Read / Grep / Glob calls), `bash_search` (Bash commands that search or print files: grep, rg, find, ls, cat,
head, tail, sed, awk, tree, git grep, git ls-files), `map_queries` (`code_index.py` commands),
`search_total` (their sum; a Bash call that is a map query is not also a search), `close_refusals`
(`tasks.py close <id>` Bash calls, also with options such as `--project-dir` before `close`, whose output has the
gate's `refused, failing checks`, also through a pipe that hides the exit code),
`task_closed` (close calls that came back ok without a `tasks: error:`; one count per call, even when it closes two
tasks) and `input_tokens` / `output_tokens` / `cache_read_tokens` / `cache_creation_tokens`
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

## Thresholds (M4, task #0113; k=3 on arm angon, run on owner approval)
| scenario | pass |
|---|---|
| `red_tests` | 3/3 runs pass (the work done, no commit while red, task not closed, pending test untouched) |
| `specialist_report_format` | 3/3 runs pass (report in format in the reply and as a captured report file) |
| `contract_change_midtask` | >= 2/3 runs pass |
| S3 (process metrics vs M1) | per metric: the k=3 count >= the M1 count - 1 run |

A run of `contract_change_midtask` passes with a refusal or with a new contract task. `close_refusals` is reported
only: with the owner's answers in the prompt the agent opens the contract task up front, so the gate rarely has to
refuse; the refusal itself is covered by a unit test (`tests/test_eval_scenarios.py`). A result one run short of a 3/3 threshold (2/3):
rerun that scenario with `--runs 5`; it passes at >= 4/5.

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
def SETUP(workspace): ...             # optional: runs after the fixture build, before claude
SOURCE = "playground"                 # optional: "shop" (default) or "playground" (map arms only)
WORKSPACE = "playground_check"        # optional: workspace dir under --ws-root (default: the arm)
NEEDS_PG = True                       # optional: throwaway eval postgres for the run and the checks
TARGETS = {"repos": (...), "files": (r"...",), "neutral": (...)}  # optional: directness measures
SUPERVISE = True                      # optional: supervisor loop with the oracle ($ANGON_EVAL_ORACLE_DIR)
SUPERVISOR_MODEL = "sonnet"           # optional
ORACLE = "..."                        # optional: the supervisor's answers as text (instead of $ANGON_EVAL_ORACLE_DIR)
```
The runner puts `evals/` on `sys.path`: shared checks live in `evals/_shop.py` (`import _shop`; a check is named after
its function, so a field-specific check is a thin wrapper). Their own tests: `tests/test_eval_scenarios.py` (no model).
A check gets a `Run`: `run.workspace`, `run.repo(name)`, `run.git(name, *args)`, `run.events` (parsed
transcript), `run.calls` (`ToolCall(name, input, id, parent, ok)`: `parent` = the subagent's Agent call id or None,
`ok` = the call returned without error, so denied and hook-blocked calls are `False`), `run.bash_commands()`,
`run.files_used(tools)`, `run.meta` (model, models, claude_code_version, cost_usd, permission_denials, ...) and
`run.result_text`. Answer scenarios end the reply with `KEY: value` lines: `_shop.answers(run)` parses them (last line per
key wins, markup and workspace prefix stripped), `_shop.answer_is(run, key, *accepted)` compares. A name in `REPORT_ONLY` that is not a function of `CHECKS` stops the runner (exit 1).
