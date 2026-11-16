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

#### Scenario: timeout
- **GIVEN** a run that exceeds `--timeout`
- **WHEN** it is killed
- **THEN** the run is recorded as timed out and failed and the next run starts

#### Scenario: total budget reached
- **GIVEN** `--max-total-usd` reached after some runs
- **WHEN** the next run would start
- **THEN** it is skipped and counted as `skipped` in its result row

### Requirement: Baseline arm
With `--arm bare|both` the runner SHALL run the same prompt on a fixture without angon, scoring only the checks not
listed in the scenario's `ANGON_ONLY`.
Refs: ADR 0009, task #0036

#### Scenario: both arms
- **GIVEN** a scenario with `ANGON_ONLY` checks and `--arm both`
- **WHEN** the runner runs
- **THEN** the bare arm's workspace has no `.claude/` and its result row has no `ANGON_ONLY` check
