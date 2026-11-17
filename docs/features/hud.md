# hud

## Purpose
An optional status line for the coordinator session: the in-progress task(s) with the next step, the model, the context
use and the branch of the task's repos. The module `hud` (off by default) renders a `statusLine` entry in
`.claude/settings.json` and `.claude/angon/bin/statusline.py`; the logic is `angon/hud.py`, the task data comes from
`angon/tasks/current.py`. Decided by: project owner, 2026-11-17, task #0066. Refs: ADR 0012.

## Requirements

### Requirement: Optional module
The `hud` module SHALL be off unless enabled in the config, SHALL require `tasks`, and when enabled SHALL render the
`statusLine` settings entry (`refreshInterval` 30) and `.claude/angon/bin/statusline.py`.
Refs: ADR 0012 · task #0066

#### Scenario: not enabled
- **GIVEN** a config without `hud` in `modules`
- **WHEN** the project is rendered
- **THEN** `.claude/settings.json` has no `statusLine` and there is no `statusline.py`

#### Scenario: enabled
- **GIVEN** `hud` in `modules`
- **WHEN** the project is rendered
- **THEN** `statusLine` is a `command` entry running `statusline.py` with `refreshInterval` 30

### Requirement: Task lines
The HUD SHALL print one line per in-progress task, lowest id first, as `NNNN · title · next: step`, where the step is
the first unchecked item under `## Plan` of the task's memo (the `- [ ] ...` placeholder and a missing step are left
out). Plan containers (types `roadmap` and `milestone`) SHALL never be listed. It SHALL list at most `hud.max_tasks` tasks (positive integer, default 2) and then `+N more`.
Refs: task #0066

#### Scenario: one task
- **GIVEN** task `0001` in progress whose memo Plan starts with `- [x] a` then `- [ ] write the thing`
- **WHEN** the status line runs
- **THEN** the first line is `0001 · <title> · next: write the thing`

#### Scenario: plan containers
- **GIVEN** a roadmap and a milestone in progress and one feature task in progress
- **WHEN** the status line runs
- **THEN** only the feature task is listed and there is no `+N more`

#### Scenario: more tasks than the limit
- **GIVEN** four tasks in progress and no `hud.max_tasks`
- **WHEN** the status line runs
- **THEN** two task lines and `+2 more` are printed

### Requirement: Model, context and branch
The HUD SHALL print the model name and the context use (`Opus · ctx 34%`, yellow from 70 %, red from 85 %, no colour
with `NO_COLOR`), `ctx -` when the use is unknown, and the branch (`*` when tracked files changed) of each repo of the
shown tasks, at most two, marking a repo that is on another branch than its task's (`src main ≠ feature/0066-x`). With no
task it SHALL show the branch of the working directory's repo. Git SHALL be called once per repo with a 1 s timeout.
Refs: ADR 0012 · task #0066

#### Scenario: context not known yet
- **GIVEN** stdin with `"used_percentage": null`
- **WHEN** the status line runs
- **THEN** the line reads `Opus · ctx -`

#### Scenario: wrong branch
- **GIVEN** task `0001` expects `feature/0001-t` and its repo is on `main`
- **WHEN** the status line runs
- **THEN** the git line reads `src main ≠ feature/0001-t`

### Requirement: Never fails, fits the width
The status line command SHALL exit 0 for any input (empty, invalid, `{}`) and on any internal error print one short
line, and SHALL cut every line to `COLUMNS` (default 100) with an ellipsis.
Refs: ADR 0012 · task #0066

#### Scenario: invalid stdin
- **GIVEN** stdin `not json`
- **WHEN** the status line runs
- **THEN** the exit code is 0 and the output contains `ctx -`

#### Scenario: narrow terminal
- **GIVEN** `COLUMNS=40` and a long task title
- **WHEN** the status line runs
- **THEN** no line is longer than 40 characters and the cut line ends with `…`
