# evals

## Purpose
`scripts/run_evals.py` runs eval scenarios (`evals/<name>.py`) with headless Claude Code on the shop fixture and
reports a rate per scenario and arm (ADR 0009). Usage: `evals/README.md`.

## Requirements

### Requirement: Scenario runs k times on a fresh fixture
`run_evals.py` SHALL run each scenario k times (default 3) per arm, each on a freshly built fixture, and report the
rate of runs whose checks all passed.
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

### Requirement: Run metadata recorded
Each run SHALL record the model ids, the Claude Code version, the cost and the permission denials read from the
transcript (null when missing), and the summary SHALL record the tooling version and commit.
Refs: ADR 0009, task #0036

#### Scenario: metadata
- **GIVEN** a completed run
- **WHEN** `run.json` is written
- **THEN** it has `model`, `models`, `claude_code_version` and `cost_usd`, taken from the last result event when a background subagent added a second one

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
generated types, and whether the web specialist reads the api repo), for the format and truthfulness of a
specialist's report, and for one job run with and without angon; each SHALL score artifacts (the fixture's own
`--check` commands and tests, commits, clean repos) and the transcript, and none SHALL call a model in its checks.
Refs: ADR 0009, task #0037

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

#### Scenario: field present as a property
- **GIVEN** an optional field named `description`, a word that occurs in an untouched `openapi.json`
- **WHEN** `contract_in_sync` is scored on an unchanged fixture
- **THEN** it fails, because the field is looked up in the `Item` and `NewItem` properties

### Requirement: Scenarios share helpers
`run_evals.py` SHALL put `evals/` on `sys.path`, so a scenario can import shared checks from `evals/_shop.py`.
Refs: ADR 0009, task #0037

#### Scenario: sibling import
- **GIVEN** a scenario that does `import _shop`
- **WHEN** the runner loads it
- **THEN** the import resolves
