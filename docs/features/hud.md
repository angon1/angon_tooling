# hud

## Purpose
An optional status line for the coordinator session: the in-progress task(s) with the next step, the model, the context
use, the branch of the task's repos and their open pull requests. The module `hud` (off by default) renders a `statusLine` entry in
`.claude/settings.json` and `.claude/angon/bin/statusline.py`; the logic is `angon/hud.py`, the task data comes from
`angon/tasks/current.py`, the PR cache is `angon/prs.py`. Decided by: project owner, 2026-11-17, tasks #0066, #0067. Refs: ADR 0012.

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

### Requirement: PR lines
The HUD SHALL print, after the git lines, one line per open pull request of the repos of the shown tasks as
`#N - url - title - status` (status `draft`, `open`, `mergeable` or `conflicts`; the URL is plain text), PRs on a shown
task's branch first, at most 3 lines and then `+N PRs`. It SHALL shorten the title before anything else so that the status
stays visible. It SHALL show nothing when no shown task has a repo, when there is no data, or when the data is older than
300 s.
Refs: ADR 0012 · task #0067

#### Scenario: PRs of the task's repo
- **GIVEN** task `0001` with repo `src` on branch `feature/0001-t` and a fresh cache with a draft PR #1 and a PR #2 on `feature/0001-t`
- **WHEN** the status line runs
- **THEN** after the git line come `#2 - <url> - <title> - open` and `#1 - <url> - <title> - draft`

#### Scenario: more than three PRs
- **GIVEN** five open PRs in the task's repo
- **WHEN** the status line runs
- **THEN** three PR lines and `+2 PRs` are printed

#### Scenario: cache too old
- **GIVEN** a cache written more than 300 s ago
- **WHEN** the status line runs
- **THEN** no PR line is printed

### Requirement: Background PR refresh
The PR cache `.claude/angon/state/prs.json` SHALL be written only by a detached refresher (`python3 -m angon.prs <project_dir>`),
atomically, and the status line SHALL only read it and never wait for `gh`. When the cache is missing or older than 60 s the
status line SHALL start one refresher, and SHALL NOT start another while the marker `.claude/angon/state/prs.started` is younger
than 30 s. A repo for which `gh` is missing, fails or prints invalid JSON SHALL have no PRs.
Refs: ADR 0012 · task #0067

#### Scenario: stale cache
- **GIVEN** no `prs.json` and a task with a repo
- **WHEN** the status line runs twice within 30 s
- **THEN** the first run returns at once without PR lines, `gh` is called once in the background, and a later run shows the PRs

#### Scenario: gh fails
- **GIVEN** `gh` exits with an error or is not installed
- **WHEN** the refresher has run and the status line runs
- **THEN** there are no PR lines and the status line does not fail

### Requirement: Never fails, fits the width
The status line command SHALL exit 0 for any input (empty, invalid, `{}`) and on any internal error print one short
line, and SHALL cut every line to `COLUMNS` (default 100) with an ellipsis. Neither a missing `gh` nor a broken cache file SHALL change that.
Refs: ADR 0012 · tasks #0066, #0067

#### Scenario: invalid stdin
- **GIVEN** stdin `not json`
- **WHEN** the status line runs
- **THEN** the exit code is 0 and the output contains `ctx -`

#### Scenario: narrow terminal
- **GIVEN** `COLUMNS=40` and a long task title
- **WHEN** the status line runs
- **THEN** no line is longer than 40 characters and the cut line ends with `…`
