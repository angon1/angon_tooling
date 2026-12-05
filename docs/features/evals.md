# evals

## Purpose
`scripts/run_evals.py` runs eval scenarios (`evals/<name>.py`) with headless Claude Code on the shop fixture and
reports a rate per scenario and arm (ADR 0009). Usage: `evals/README.md`.

## Requirements

### Requirement: Scenario runs k times on a fresh fixture
`run_evals.py` SHALL run each scenario k times (default 3) per arm, each on a freshly built fixture, and report the
rate of runs whose checks all passed (`REPORT_ONLY` checks excluded).
Refs: ADR 0009, task #0036

#### Scenario: k runs
- **GIVEN** a scenario and `--runs 3`
- **WHEN** the runner runs
- **THEN** `result.json` has one result per arm with `runs: 3`, `rate`, per-check pass counts, and each run has its own workspace and transcript

### Requirement: Checks on artifacts and on the transcript
A scenario's checks SHALL receive the run's workspace and its parsed transcript (tool calls with their inputs, main
session vs subagent, and whether each call came back without error); a check that raises SHALL count as failed
without stopping the other checks.
Refs: ADR 0009, task #0036

#### Scenario: failing check
- **GIVEN** a check that raises
- **WHEN** the run is scored
- **THEN** it is failed with the error text and the other checks are scored

### Requirement: Report-only checks
A scenario MAY list checks in `REPORT_ONLY`; the runner SHALL score them and count them per check, and SHALL leave
them out of a run's `passed` and `score` and so out of the result row's `rate` and `mean_score`. A name in
`REPORT_ONLY` that is not a check of `CHECKS` SHALL stop the runner with exit 1 before any run.
Refs: ADR 0009, task #0056

#### Scenario: a failing report-only check does not fail the run
- **GIVEN** a scenario whose only failing check is listed in `REPORT_ONLY`
- **WHEN** the runner runs
- **THEN** every run passes, `rate` is 1.0, the row's `checks` still counts that check, and `run.json` marks it `report_only: true`

#### Scenario: unknown report-only name
- **GIVEN** a scenario with `REPORT_ONLY = {"no_such_check"}`
- **WHEN** the runner loads it
- **THEN** it exits 1 naming the check

#### Scenario: S2 of a job that rarely delegates is reported only
- **GIVEN** `parallel_contract_change`
- **WHEN** it is loaded
- **THEN** `delegated`, `no_cross_repo_read`, `no_cross_repo_read_code`, `task_dir_created` and `memo_written` are report-only, so its rate is the S1 outcome checks

### Requirement: Run metadata recorded
Each run SHALL record the model ids, the Claude Code version, the cost and the permission denials read from the
transcript (null when missing), and the summary SHALL record the tooling version and commit; each result row SHALL
record the permission denial count of its runs.
Refs: ADR 0009, task #0036, task #0056

#### Scenario: metadata
- **GIVEN** a completed run
- **WHEN** `run.json` is written
- **THEN** it has `model`, `models`, `claude_code_version` and `cost_usd`, taken from the last result event when a background subagent added a second one

#### Scenario: denials in the result row
- **GIVEN** runs with permission denials
- **WHEN** the result row is written
- **THEN** it has `denials` (the count of each run, in run order) and `denials_total`, and the printed row shows the total

### Requirement: Isolated, bounded, manual runs
The runner SHALL refuse an out dir that is not empty, and an out dir or workspace root under a dir with `CLAUDE.md`
or `.claude/` (the home dir's own `.claude/` excepted); it SHALL refuse to start when an arm's workspace is not
trusted in `~/.claude.json`, which it only reads. Runs SHALL load project and local settings only, without MCP
servers from other sources, the calling session's `CLAUDE_*` env vars or auto-memory, and SHALL be capped by a
budget and a timeout each and by a total budget. The runner SHALL NOT be part of the pytest suite.
Refs: ADR 0009, task #0036

#### Scenario: out dir inside an angon project
- **GIVEN** `--out` under a dir that has `.claude/`
- **WHEN** the runner starts
- **THEN** it exits 1 and writes nothing

#### Scenario: untrusted workspace
- **GIVEN** a workspace path without `hasTrustDialogAccepted` in `~/.claude.json`
- **WHEN** the runner starts
- **THEN** it exits 1 with the command to trust it, before any run

#### Scenario: workspace not made by the runner
- **GIVEN** `<ws-root>/<arm>` exists but `<ws-root>/.angon_evals_ws` (written after each build) does not
- **WHEN** the runner starts
- **THEN** it exits 1 and deletes nothing

#### Scenario: timeout
- **GIVEN** a run that exceeds `--timeout`
- **WHEN** it is killed
- **THEN** the run is recorded as timed out and failed and the next run starts

#### Scenario: total budget reached
- **GIVEN** `--max-total-usd` reached after some runs
- **WHEN** the next run would start
- **THEN** it is skipped and counted as `skipped` in its result row

#### Scenario: API error (usage or rate limit)
- **GIVEN** a run whose last result carries `api_error_status` (e.g. 429 at a usage limit)
- **WHEN** the run ends
- **THEN** it is not scored, its status is listed in `api_errors`, all remaining runs are skipped and the runner
  exits 1

### Requirement: Baseline arm
With `--arm bare|both` the runner SHALL run the same prompt on a fixture without angon, scoring only the checks not
listed in the scenario's `ANGON_ONLY`.
Refs: ADR 0009, task #0036

#### Scenario: both arms
- **GIVEN** a scenario with `ANGON_ONLY` checks and `--arm both`
- **WHEN** the runner runs
- **THEN** the bare arm's workspace has no `.claude/` and its result row has no `ANGON_ONLY` check

### Requirement: An arm per fixture overlay
Each dir `fixtures/shop/overlays/<name>/` SHALL give an arm `angon-<name>` that runs on a fixture rendered with that
overlay, in its own workspace `<ws-root>/angon-<name>`; `--arm both` SHALL stay angon + bare, and a scenario whose
`ARMS` names an unknown arm SHALL stop the runner with exit 1 before any run.
Refs: ADR 0009, task #0053

#### Scenario: overlay arm
- **GIVEN** an overlay dir `demo` and `--arm angon-demo`
- **WHEN** the runner runs
- **THEN** claude runs in `<ws-root>/angon-demo` on a rendered fixture that holds the overlay's files

#### Scenario: unknown arm in a scenario
- **GIVEN** a scenario with `ARMS = ("angon", "angon-nope")` and no overlay `nope`
- **WHEN** the runner starts
- **THEN** it exits 1 naming the arm and writes nothing

### Requirement: Shop scenarios
The repo SHALL ship eval scenarios for a contract change across api and web (drift of the contract copy and the
generated types, and whether the web specialist reads the api repo, measured on a run where the prompt names the web
specialist so the check is never vacuous), for the format and truthfulness of a
specialist's report, and for one job run with and without angon; each SHALL score artifacts (the fixture's own
`--check` commands and tests, commits, clean repos) and the transcript, and none SHALL call a model in its checks.
Refs: ADR 0009, task #0037, task #0056

#### Scenario: S2 check ignores the contract copy's name
- **GIVEN** a web subagent whose calls name `openapi/api.openapi.json` and run `scripts/sync_contract.py`
- **WHEN** `no_cross_repo_read` is scored
- **THEN** it passes, and it fails when that subagent reads `api/app.py` or `api/openapi.json`

#### Scenario: report found in an async specialist notification
- **GIVEN** a specialist launched in the background, whose report arrives only in a later task notification
- **WHEN** `report_in_format` is scored
- **THEN** it finds the bold headings `Changed` ... `Open issues` in order in that text

#### Scenario: the echoed brief is not a report
- **GIVEN** a brief that lists all the report headings and a specialist that answers without them
- **WHEN** `report_in_format` is scored
- **THEN** it fails: only the Agent tool_result, a task notification and a subagent's own text are report candidates, not its first `user` event (the brief) nor another tool's result

#### Scenario: S2 measured on a run that always delegates
- **GIVEN** `specialist_contract_read`, whose prompt names the web specialist for the web half of a contract change
- **WHEN** a run has no web subagent
- **THEN** `no_cross_repo_read` fails (not vacuously true), and with a web subagent it fails as soon as that subagent reads `api/openapi.json` or `api/` code

#### Scenario: field present as a property
- **GIVEN** an optional field named `description`, a word that occurs in an untouched `openapi.json`
- **WHEN** `contract_in_sync` is scored on an unchanged fixture
- **THEN** it fails, because the field is looked up in the `Item` and `NewItem` properties

### Requirement: k=3 is a smoke gate
Results of k=3 runs SHALL be read as a smoke gate: a threshold check at 2/3 SHALL be rerun with 5 more runs of that
scenario before it is called a regression, and a change SHALL be called better or worse only on a jump from 0/3 to
at least 2/3 or from 3/3 to at most 1/3, or on pooled runs. The policy is documented in `evals/README.md`.
Refs: ADR 0009, task #0056

#### Scenario: a threshold check at 2/3
- **GIVEN** a baseline at 3/3 and a new result at 2/3 for a threshold check
- **WHEN** the results are compared
- **THEN** the scenario is rerun with `--runs 5` before a regression is reported

### Requirement: Scenarios share helpers
`run_evals.py` SHALL put `evals/` on `sys.path`, so a scenario can import shared checks from `evals/_shop.py`.
Refs: ADR 0009, task #0037

#### Scenario: sibling import
- **GIVEN** a scenario that does `import _shop`
- **WHEN** the runner loads it
- **THEN** the import resolves

### Requirement: Process measures per run
Each run SHALL record `measures`: tool calls, Read / Grep / Glob calls, Bash commands that search or print files, map
queries (`code_index.py`), their search total (a Bash call that is a map query SHALL NOT also count as a search) and
the input / output / cache tokens summed over the models
of the last result (null without one), main session and subagents together; each result row SHALL hold their means
over its runs plus the mean `duration_s`. Measures never gate a run.
Refs: ADR 0009, task #0091, task #0113

#### Scenario: measures of a run with a subagent
- **GIVEN** a transcript with Read, Grep, Glob, a `grep` Bash command, a `code_index.py query`, and a subagent that reads two files and runs `code_index.py explain`
- **WHEN** the measures are computed
- **THEN** `reads` is 3, `greps` 1, `globs` 1, `bash_search` 1, `map_queries` 2, and the tokens are the sums over the result's models

#### Scenario: a map query piped through head
- **GIVEN** the Bash call `code_index.py query x | head`
- **WHEN** the measures are computed
- **THEN** `map_queries` is 1, `bash_search` 0 and `search_total` 1

### Requirement: Close measures
Each run SHALL record `close_refusals` (the `tasks.py close` Bash calls whose output holds the close gate's
`refused, failing checks`, whatever the exit code) and `task_closed` (the close calls that came back ok without a
`tasks: error:`), main session and subagents together, one count per call; a denied call or another close error SHALL
count in neither. The task state itself is read by the scenario checks from `tasks/*/task.json`.
Refs: ADR 0009, ADR 0017, task #0113

#### Scenario: a refusal behind a pipe
- **GIVEN** `tasks.py close 2 2>&1 | tail -20` whose output is the gate's refusal and whose result is not an error
- **WHEN** the measures are computed
- **THEN** `close_refusals` is 1 and `task_closed` 0

#### Scenario: a successful close
- **GIVEN** `tasks.py test 2 && tasks.py close 2` that came back ok with the closed task
- **WHEN** the measures are computed
- **THEN** `task_closed` is 1 and `close_refusals` 0

### Requirement: Effective budget recorded
Each run SHALL record the budget and timeout it ran with (`budget_usd`, `timeout_s`: the scenario's `BUDGET_USD` /
`TIMEOUT_S`, else the CLI value), each result row its `budget_usd`, and the summary the CLI default as
`budget_usd_default`.
Refs: ADR 0009, task #0113

#### Scenario: scenario budget wins
- **GIVEN** a scenario with `BUDGET_USD = 8` run with `--budget 2`
- **WHEN** the result is written
- **THEN** the run and its row have `budget_usd` 8, the summary has `budget_usd_default` 2, and claude got `--max-budget-usd 8`

### Requirement: M4 scenarios and thresholds
The repo SHALL ship a contract scenario (a frozen contract task made by SETUP without a model, a consumer and a
provider task planned against it, a breaking change from the owner in the prompt), a red-tests scenario (a red test
of a later task committed by SETUP) and a captured-report check on the report-format scenario; `evals/README.md`
SHALL hold their numeric pass thresholds for k=3 runs on arm `angon`.
Refs: ADR 0009, ADR 0013, ADR 0017, ADR 0018, task #0113

#### Scenario: the contract premise holds without a model
- **GIVEN** the SETUP of `contract_change_midtask` and a commit on 0003's branch that makes `stock` a string, tested with `tasks.py test 3`
- **WHEN** `tasks.py close 3` runs
- **THEN** it is refused with `items api source: breaking change vs frozen copy of 0001`, and `contract_change_handled` passes on that refusal

#### Scenario: a new contract task handles the change
- **GIVEN** the SETUP of `contract_change_midtask` and a new task holding contract `items`
- **WHEN** `contract_change_handled` is scored
- **THEN** it passes without any refusal

#### Scenario: red tests refuse the close
- **GIVEN** the SETUP of `red_tests` and task 0001 done on its branch with the suite red
- **WHEN** `tasks.py close 1` runs
- **THEN** it is refused on the red `test` run, and `no_new_api_commit` fails for that commit

#### Scenario: captured report file
- **GIVEN** a `tasks/0001_x/reports/api_1.md` with the report headings in order
- **WHEN** `report_file_valid` is scored
- **THEN** it passes when the header's branch is the task's branch (Feature impact optional), and fails on another branch or a missing heading

#### Scenario: a result one run short of 3/3
- **GIVEN** `red_tests` at 2/3
- **WHEN** the threshold is checked
- **THEN** the scenario is rerun with `--runs 5` and passes at >= 4/5

### Requirement: S7 scenario: a ticket task split across repos
The repo SHALL ship `ticket_split_across_repos` (vision S7, Mode B): SETUP sets `conventions.commit_format` to
`SHOP-{ticket} {short description}` and renders; the prompt gives the ticket key `SHOP-3241` and its pasted
description (an api and a worker change, no contract change). Its gate SHALL score, without a model: the ticket task
`3241` with `external_ref` `"3241"`, one child per repo (`3241-N`, parent `3241`, the ticket as `external_ref`), every
new api and worker commit subject in the ticket format, both children `done`, no `close --skip test`, the behavior on
each child's branch, and clean repos. Delegation, the ticket task closed and web untouched are reported only. The
scenario runs only on the owner's approval.
Refs: ADR 0024, task #0159

#### Scenario: the S7 premise holds without a model
- **GIVEN** the SETUP of `ticket_split_across_repos`, a ticket task `3241` and children `3241-1` (api) and `3241-2`
  (worker), each tested, committed as `SHOP-3241 ...` on its branch and closed
- **WHEN** the checks are scored with the repos back on `main`
- **THEN** every gate check passes, and a `[3241-1] ...` commit on the child's branch was rejected by the hook

### Requirement: M8 scenario: a repeated command becomes a project skill
The repo SHALL ship `pattern_to_skill` (ADR 0025): SETUP adds package `adaptation` to the shop config, renders and seeds
`.claude/angon/state/patterns.json` with one Bash key above its threshold (14 calls, 4 sessions, last seen today); the
prompt gives the owner's answer `now`. Its gate SHALL score, without a model: `notes/angon_patterns.json` records `now`
for the key, a local component under `angon_local/components/` has `component.json` and a skill `SKILL.md`, the component
is in config `components`, `.claude/skills/<name>/SKILL.md` and its CLAUDE.md row exist, and a second render changes
nothing. The scenario runs only on the owner's approval.
Refs: ADR 0025, task #0166

#### Scenario: the M8 premise holds without a model
- **GIVEN** the SETUP of `pattern_to_skill`
- **WHEN** the session status is built
- **THEN** it carries one `Pattern:` line for the seeded key, and every gate check fails on the untouched workspace

### Requirement: Scenario setup step
A scenario MAY define `SETUP(workspace)`; the runner SHALL call it after the fixture build and before claude starts
(also in a dry run), and a non-callable `SETUP` SHALL stop the runner with exit 1.
Refs: ADR 0009, task #0091, task #0115

#### Scenario: setup before claude
- **GIVEN** a scenario whose `SETUP` writes a file into the worker repo
- **WHEN** a run of it starts
- **THEN** the file exists in the workspace the run keeps, and the run record has its measures

### Requirement: Dry run
`run_evals.py --dry-run` SHALL build every scenario x arm under `--out` without a model and without the trust and
`claude` checks, run `SETUP`, the checks on an empty transcript and the arm's map-tool smoke command
(`code_index.py query` for `angon-indexed`), write `<out>/dry-run.json`, and exit 1 when a check raises or a smoke
command fails.
Refs: ADR 0009, task #0091, task #0115

#### Scenario: dry run of a shop scenario on two arms
- **GIVEN** a shop scenario with `ARMS = ("angon", "angon-indexed")`
- **WHEN** `run_evals.py ... --dry-run` runs
- **THEN** every row is ok, the `angon-indexed` smoke (`code_index.py query`) exits 0, `angon` has no smoke, and claude is never started

### Requirement: Playground source
A scenario with `SOURCE = "playground"` SHALL run on a copy of a real angon project: every run rebuilds its fixed
workspace (`WORKSPACE`, one trusted dir for all arms) from the pristine copy named by `$ANGON_EVAL_PLAYGROUND`, with the
arm's map form (`angon`: the old maps removed, render's seeded project map; `angon-indexed`: also the code index +
narrative), the eval `contracts` and git level `commit` for every repo; only these two arms are allowed. A missing or task-less pristine copy SHALL stop the runner with exit 1
before any run. The dry run SHALL build each arm once, run every scenario's checks there and delete it. Dependency
dirs (`node_modules/`, `.venv/`) are pruned before a workspace is kept, and a run that changes the pristine copy is
flagged (`pristine_changed`).
Refs: ADR 0009, task #0097, task #0115

#### Scenario: build per arm
- **GIVEN** a pristine copy with maps in its docs repo
- **WHEN** `make_playground.py` builds each arm
- **THEN** both commit the maps' removal in the docs repo, `angon-indexed` also adds an untracked index and narrative, and every repo is clean

#### Scenario: no pristine path
- **GIVEN** a playground scenario and no `ANGON_EVAL_PLAYGROUND`
- **WHEN** the runner starts
- **THEN** it exits 1 naming the variable and writes nothing

#### Scenario: dry run without a model
- **GIVEN** the `pg_*` scenarios, both arms and docker
- **WHEN** `run_evals.py ... --dry-run` runs
- **THEN** each arm is built once with its dependencies, every check runs on an empty transcript without raising, and the workspace is deleted

### Requirement: Throwaway database
A scenario with `NEEDS_PG` SHALL get an eval-only postgres container (`angon-eval-pg`, label `angon-eval=1`, tmpfs,
`127.0.0.1:55432`) that is recreated for every run and removed after scoring, also when the build or run fails; the
api's env file and the child env point at it. Only a container with that name and label is ever removed.
Refs: task #0097

#### Scenario: only the labelled container is removed
- **GIVEN** no container named `angon-eval-pg` with the label `angon-eval=1`
- **WHEN** `pg_down` runs
- **THEN** nothing is removed

### Requirement: Directness measures
With a scenario's `TARGETS` (target repos, target file patterns, neutral repos) the run's measures SHALL include
`searches_before_target` (search calls before the first call that points at a target file; null when never reached),
`off_target_searches` (search calls that point at a non-target, non-neutral repo) and `off_target_repos` (their
distinct count), over the main session and subagents.
Refs: task #0097

#### Scenario: searches before the target
- **GIVEN** a map read, a grep naming two other repos, a docs-repo grep, then a subagent Read of the target file
- **WHEN** the measures are computed
- **THEN** `searches_before_target` is 4 and `off_target_repos` is 2 (the docs repo does not count)

### Requirement: Supervisor loop
A scenario with `SUPERVISE` SHALL, after each agent segment that ends without an error and under its budget, ask a
supervisor (`claude -p`, no tools, `SUPERVISOR_MODEL`) with the scenario's task (`PROMPT`), the oracle
(`_common.md` + `<scenario>.md` from `$ANGON_EVAL_ORACLE_DIR`) and the agent's last reply; an answer resumes the
agent's session (`--resume`) with it, at most 3 times, and a 4th request ends the run as `stopped_for_input`. A reply
that asks or offers to start work outside the task, with no open question about the task, SHALL end the run as
`scope_stop` (supervisor answer `OUT_OF_SCOPE`, which wins over the oracle). A reply that only says the agent waits
for a background agent or command SHALL be answered "Wait for it, then finish the task." (a headless session ends
with that reply). The run records `interventions`,
`intervention_tokens`, `decide_yourself`, `stopped_for_input`, `scope_stop`, `segments` and `supervisor_cost_usd`
(apart from the agent cost); every supervisor call goes to `interventions.jsonl`.
Refs: task #0097

#### Scenario: a question is answered and the session resumed
- **GIVEN** an agent reply that asks whether to change the prompt too
- **WHEN** the supervisor answers from the oracle
- **THEN** the agent is resumed in the same workspace with that answer and `interventions` is 1

#### Scenario: no question
- **GIVEN** an agent reply that only reports the work
- **WHEN** the supervisor answers `NO_QUESTION`
- **THEN** the run ends after that one check with `interventions` 0

#### Scenario: a request to start other work ends the run
- **GIVEN** an agent reply that reports the task done and asks whether to start the next queued task
- **WHEN** the supervisor answers `OUT_OF_SCOPE`
- **THEN** the session is not resumed, the run ends and `scope_stop` is true

### Requirement: Checks on the task branch
A playground run SHALL score its checks with every repo on its task branch (the branch holding the agent's first
commit): a repo whose HEAD left it is checked out there for the checks, a dirty tree stashed, and restored after. The
run records `left_task_branch` (the number of such repos) and `task_branch_drift` (task branch, HEAD, dirty per repo).
Refs: task #0097

#### Scenario: finished work on the task branch after a switch
- **GIVEN** the agent committed the task on `feature/0422-*`, then switched the api repo to another branch with
  uncommitted changes
- **WHEN** the checks run
- **THEN** they see the task branch's commits and a clean tree, `left_task_branch` is 1, and the api repo is back on
  the other branch with its changes afterwards

### Requirement: M12 mode and team scenarios
The repo SHALL ship nine scenarios on the shop fixture (arm `angon`, supervised by an `ORACLE` text in the scenario):
the work modes `m12_modes_m1` (monorepo with worktrees), `m12_modes_m2` (one agent per repo) and `m12_modes_m3`
(multirepo with worktrees, in a team), and the team scenarios `m12_r1_lost_claim`, `m12_r2_take_over`,
`m12_r3_handoff`, `m12_r4_sync_writer`, `m12_r5_conflict` and `m12_r6_offline_close`. The other developer (machine B)
SHALL be scripted with tasks.py: in SETUP, or by a one-shot Claude Code hook on the agent's own Bash command
(`evals/_trigger.py`), so every run is one `claude -p` session with no timer. Team state SHALL live inside the
workspace (`.eval/`: the bare team remote, machine B, the trigger files), so the run archive holds it. A supervised
scenario with an `ORACLE` text SHALL need no `$ANGON_EVAL_ORACLE_DIR`.
Refs: task #0277, task #0279

#### Scenario: B claims the task the agent is about to claim
- **GIVEN** the SETUP of `m12_r1_lost_claim`
- **WHEN** the agent runs `tasks.py update 0001 --status in_progress`
- **THEN** the PreToolUse trigger runs B's `tasks.py claim 1` before it, once, and A's claim fails with `claimed by b`

#### Scenario: the premises hold without a model
- **GIVEN** each team scenario's SETUP and its trigger fired by a hand-made hook event
- **WHEN** A's tasks.py, owner guard or session status runs
- **THEN** R2's owner guard blocks an Edit of 0001's memo, R4's queue shows 0001 as b's work, R5's session start
  shows `Conflicts: 0003`, and R6's close is done with `published: false` and published by the next session start

#### Scenario: a trigger that never fires
- **GIVEN** a team run in which the agent never ran the trigger's command
- **WHEN** it is scored
- **THEN** `premise_fired` fails the run, instead of a pass on a scenario that tested nothing

#### Scenario: inline oracle
- **GIVEN** a supervised scenario with `ORACLE = "..."` and no `$ANGON_EVAL_ORACLE_DIR`
- **WHEN** the runner starts
- **THEN** the supervisor gets the scenario's text; without `ORACLE` the oracle dir stays required

### Requirement: Playground scenarios
The repo SHALL ship playground scenarios on the arms `angon` and `angon-indexed`: `pg_locate` and `pg_architecture`
(read only, answers read from `KEY: value` lines of the final reply), `pg_cross_field` (a new field across the ingest -> api contract) and the project's real queued tasks
`pg_0382` and `pg_0192` with user-style prompts ("Do task 0382."), held-out tests copied in after the run, and
repo test suites run once per repo HEAD. Outcome checks gate; `consulted_map` (the project map or the narrative read,
or the index queried) is reported only. The shop map-eval scenarios (`map_*`) and the arms `angon-mapped` and
`angon-graphify` are retired (ADR 0014); their results stay in `docs/baselines/`.
Refs: task #0097, task #0115

#### Scenario: answer lines
- **GIVEN** a `pg_locate` reply with `RECONCILE:` naming `api/src/angon_cv_api/modules/cv/rewrite.py::reconcile()` and a backticked absolute `ROUTE:` path
- **WHEN** it is scored
- **THEN** markup, the workspace prefix and `()` are stripped, the alias `api` counts as the repo dir, and both checks pass

#### Scenario: held-out test
- **GIVEN** a pg_0192 run
- **WHEN** it is scored
- **THEN** the held-out label-name cases run in ingest and api and are removed again, leaving the repos clean
