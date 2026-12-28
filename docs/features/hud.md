# hud

## Purpose
An optional status line for the coordinator session: the in-progress task(s) with the next step, the model, the context
use, the branch of the task's repos and their open pull requests. The component `hud` (off by default) renders a `statusLine` entry in
`.claude/settings.json` and `.claude/angon/bin/statusline.py`; the logic is `angon/hud.py`, the task data comes from
`angon/tasks/current.py`, the PR cache is `angon/prs.py`. Decided by: project owner, 2026-11-17, tasks #0066, #0067, #0068. Refs: ADR 0012.

## Requirements

### Requirement: Optional component
The `hud` component SHALL be off unless enabled in the config, SHALL require `tasks` and `handoff` (the usage guard tells the agent to offer `/angon-handoff`), and when enabled SHALL render the
`statusLine` settings entry (`refreshInterval` 30) and `.claude/angon/bin/statusline.py`.
Refs: ADR 0012 · task #0066

#### Scenario: not enabled
- **GIVEN** a config whose packages and components do not enable `hud`
- **WHEN** the project is rendered
- **THEN** `.claude/settings.json` has no `statusLine` and there is no `statusline.py`

#### Scenario: enabled
- **GIVEN** `hud` enabled (package `statusline` or `components`)
- **WHEN** the project is rendered
- **THEN** `statusLine` is a `command` entry running `statusline.py` with `refreshInterval` 30

### Requirement: Task lines
The HUD SHALL print one line per in-progress task, lowest id first, as `NNNN · title · next: step` (`NNNN` is the task id, a ticket id like `3241-1` included), where the step is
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
The HUD SHALL print the model name and the context use (`Opus · ctx 34%`, green below 70 %, yellow from 70 %, bold red
from 85 %, no colour with `NO_COLOR`), `ctx -` when the use is unknown, and the branch (`*` when tracked files changed) of
each repo of the shown tasks, at most two, marking a repo that is on another branch than its task's
(`src main ≠ task branch feature/0066-x`). Each repo SHALL be read in its task's checkout: the worktree slot when
task.json records one (label `src#1`, one line per slot), else the configured repo path (ADR 0029). With no
task it SHALL show the branch of the working directory's repo. Git SHALL be called once per checkout with a 1 s timeout.
Refs: ADR 0012, ADR 0029 · task #0066 · task #0076 · task #0213

#### Scenario: context not known yet
- **GIVEN** stdin with `"used_percentage": null`
- **WHEN** the status line runs
- **THEN** the line reads `Opus · ctx -`

#### Scenario: wrong branch
- **GIVEN** task `0001` expects `feature/0001-t` and its repo is on `main`
- **WHEN** the status line runs
- **THEN** the git line reads `src main ≠ task branch feature/0001-t`

#### Scenario: two tasks on one worktree repo
- **GIVEN** tasks 0001 and 0002 on repo web (`worktrees: 2`) in slots `worktrees/web-1` and `web-2`, web-2 dirty
- **WHEN** the status line runs
- **THEN** the git lines read `web#1 feature/0001-t` and `web#2 feature/0002-u*`, with no `≠ task branch`

### Requirement: Usage line
The HUD SHALL append the usage of the 5h and the weekly window to the model/context line as `5h 72% ↻14:30 · 7d 31%`
(`↻` is the local time the 5h window resets), from the `rate_limits` of the statusLine input. Each window's value SHALL be
coloured yellow from 70 % and bold red from its warn level (90 % for both windows; fixed, task #0145); below 70 % the 5h value is green and the 7d
value dim; no colour with `NO_COLOR`. It SHALL show nothing
for a window that is absent (API-key users, before the first API response) or whose `resets_at` has passed.
Refs: ADR 0012 · task #0068 · task #0124

#### Scenario: both windows
- **GIVEN** `rate_limits` with `five_hour` 72 % and `seven_day` 31 %
- **WHEN** the status line runs
- **THEN** the model line reads `Opus · ctx 34% · 5h 72% ↻<local HH:MM> · 7d 31%`

#### Scenario: no rate limits
- **GIVEN** stdin without `rate_limits` and without `cost`
- **WHEN** the status line runs
- **THEN** the model line reads `Opus · ctx 34%` and nothing about usage

### Requirement: Session cost without usage windows
When the usage line has no window (no usable `rate_limits`: API key, pay-per-token), the HUD SHALL append the session
cost `cost.total_cost_usd` of the statusLine input to the model/context line as `$1.23` (2 decimals), dim; with config
`hud.cost_warn_usd` (positive number, default null) yellow from 70 % of it and bold red at or over it. With usage
windows it SHALL show no cost; without a numeric cost it SHALL show nothing. A `hud.cost_warn_usd` that is not null or a
positive number SHALL stop render and `apply-config`. The usage guard is unchanged (silent without `rate_limits`).
Refs: ADR 0012 · task #0326

#### Scenario: API-key session
- **GIVEN** stdin with `cost.total_cost_usd` 1.2345 and no `rate_limits`
- **WHEN** the status line runs
- **THEN** the model line reads `Opus · ctx 34% · $1.23`

#### Scenario: warn level
- **GIVEN** `hud.cost_warn_usd` 1 and a session cost of 0.70, then 1.00
- **WHEN** the status line runs
- **THEN** the cost is yellow, then bold red

#### Scenario: claude.ai plan
- **GIVEN** stdin with `cost` and `rate_limits` windows
- **WHEN** the status line runs
- **THEN** the model line shows `5h`/`7d` and no cost

### Requirement: Contract drift line
With a `contracts` registry, the HUD SHALL print, after the model line, one line
`contract drift: <id> → <consumer alias> <drift|missing>, ...` (label dim, each entry bold red) when the contracts
state file records `drift` or `missing`. It SHALL read only the state file and never run the check. It SHALL print
nothing when the file is absent, every status is `ok` or `pending <task>`, or the file is stale (a recorded base sha
differs from the repo's current base sha: the next session start or `contracts.py check` refreshes it). Without
`contracts` there is no line.
Refs: ADR 0012 · ADR 0013 · task #0086

#### Scenario: drift recorded
- **GIVEN** a fresh state file with `items` → `web: drift`
- **WHEN** the status line runs
- **THEN** after the model line comes `contract drift: items → web drift`

#### Scenario: no alarm
- **GIVEN** a state file with only `ok` and `pending 0001`, or a stale one with `drift`
- **WHEN** the status line runs
- **THEN** no contract line is printed

### Requirement: PR lines
The HUD SHALL print, after the git lines, one line per open pull request of all configured repos (not only those of the shown tasks) as
`#N - url - title - status` (status `draft`, `open`, `mergeable`, `conflicts` or `retarget`; the URL is plain text unless `hud.short_pr_links`, below), PRs on a shown
task's branch first, at most `hud.max_prs` lines (integer >= 0, default 3) and then `+N PRs`; with 0 it SHALL print neither,
while the cache refresh still runs (the retarget reminder reads the cache). With `hud.pr_authors` the cache, and so the
lines and the count, hold only the PRs of these authors ("Background PR refresh"). An invalid `hud.max_prs` SHALL stop
render and `apply-config`; the status line itself SHALL fall back to the default. It SHALL shorten the title
before anything else so that the status stays visible. It SHALL show the lines also when no task is in progress or no shown task has a repo, and nothing when there
is no data or the data is older than 300 s.
Refs: ADR 0012 · task #0067, #0073, #0108, #0329

#### Scenario: PRs of the task's repo
- **GIVEN** task `0001` with repo `src` on branch `feature/0001-t` and a fresh cache with a draft PR #1 and a PR #2 on `feature/0001-t`
- **WHEN** the status line runs
- **THEN** after the git line come `#2 - <url> - <title> - open` and `#1 - <url> - <title> - draft`

#### Scenario: PRs of other repos and without a task
- **GIVEN** a fresh cache with open PRs of a repo no shown task uses, and no task in progress or a shown task without a repo
- **WHEN** the status line runs
- **THEN** those PRs are printed after the git lines

#### Scenario: more than three PRs
- **GIVEN** five open PRs in the cache and no `hud.max_prs`
- **WHEN** the status line runs
- **THEN** three PR lines and `+2 PRs` are printed

#### Scenario: PR section hidden
- **GIVEN** `hud.max_prs` 0 and five open PRs in the cache
- **WHEN** the status line runs
- **THEN** no PR line and no `+N PRs` is printed, and a stale cache is still refreshed

#### Scenario: stacked PR whose parent merged
- **GIVEN** a fresh cache with an open PR #5 of status `retarget`
- **WHEN** the status line runs
- **THEN** its line is `#5 - <url> - <title> - retarget` (bold magenta)

#### Scenario: cache too old
- **GIVEN** a cache written more than 300 s ago
- **WHEN** the status line runs
- **THEN** no PR line is printed

### Requirement: Failed checks in the PR line
With `hud.show_failed_checks` `true` (bool, default false) a PR line SHALL end with the PR's failed checks,
`✗ name, name +N`, in place of the status `mergeable` or `open`; `draft`, `conflicts` and `retarget` SHALL stay in front,
joined with ` · `. A PR without failed checks keeps its line. A name longer than 20 characters SHALL be cut in the middle
to 20 (first 10, `…`, last 9). The line SHALL name as many checks as fit the width, 1 to 3, and count the rest as `+N`;
the title is shortened or left out first. Each name SHALL be an OSC 8 hyperlink to its check (plain text without a URL,
and no link at all with `NO_COLOR`); clickable names need a terminal with OSC 8 support, and `FORCE_HYPERLINK=1` overrides
Claude Code's detection. Control characters SHALL be removed from names and URLs. The limits 20 and 3 are fixed.
The refresher SHALL add `statusCheckRollup` to the `gh pr list` fields and `failed_checks` (`[{name, url}]`) to the cached
PRs only when the key is `true`; failed means the same as in `tasks.py pr-state` (not passed, skipped, neutral or pending).
Of several entries with the same workflow and name only the newest by `startedAt` SHALL count, and a name SHALL be listed
once. A value that is not a bool SHALL stop render and `apply-config`. A change takes effect at the next refresh.
Refs: ADR 0012 · task #0329

#### Scenario: failed checks
- **GIVEN** `hud.show_failed_checks` `true` and a mergeable PR #18 whose checks `lint` and `build (windows-latest)` failed
- **WHEN** the refresher has run and the status line runs
- **THEN** its line is `#18 - <url> - <title> - ✗ lint, build (win…s-latest)`

#### Scenario: conflicts and a failed check
- **GIVEN** a cached PR of status `conflicts` with the failed check `govulncheck`
- **WHEN** the status line runs
- **THEN** its line ends with `conflicts · ✗ govulncheck`

#### Scenario: more failed checks than fit
- **GIVEN** a cached PR with five failed checks
- **WHEN** the status line runs in a wide terminal, then in a narrow one
- **THEN** the line ends with three names and ` +2`, then with fewer names and a larger `+N`, and never exceeds the width

#### Scenario: re-run turned green
- **GIVEN** a failed run of `lint` and a newer successful run of the same workflow and name
- **WHEN** the refresher runs
- **THEN** `lint` is not in `failed_checks`

#### Scenario: key off
- **GIVEN** no `hud.show_failed_checks`
- **WHEN** the refresher and the status line run
- **THEN** `gh` is not asked for the checks and the cache and the PR lines have none

### Requirement: Short PR links
With `hud.short_pr_links` `true` (bool, default false) a PR line SHALL start with `<alias>#N` as an OSC 8 hyperlink to the
PR in place of `#N - url` (`#N` when the project has one repo): `web#18 - title - status`. The title SHALL be shortened
first, as without the key. Control characters SHALL be removed from the URL. With `NO_COLOR` the line keeps the URL,
because a link cannot be printed. In a terminal without OSC 8 support the address is not visible, therefore the key is
off by default. A value that is not a bool SHALL stop render and `apply-config`; the status line itself SHALL treat it as false.
Refs: ADR 0012 · task #0348

#### Scenario: several repos
- **GIVEN** `hud.short_pr_links` `true`, repos with the aliases `src` and `web`, and an open PR #7 in each
- **WHEN** the status line runs
- **THEN** the lines are `src#7 - <title> - open` and `web#7 - <title> - open`, each number linked to its own PR

#### Scenario: no colours
- **GIVEN** `hud.short_pr_links` `true` and `NO_COLOR` set
- **WHEN** the status line runs
- **THEN** the line is `#7 - <url> - <title> - open` without escape codes

### Requirement: Background PR refresh
The PR cache `.claude/angon/state/prs.json` SHALL be written only by a detached refresher (`python3 -m angon.prs <project_dir>`),
atomically, and the status line SHALL only read it and never wait for `gh`. When the cache is missing or older than 60 s the
status line SHALL start one refresher (whatever the repos of the shown tasks), and SHALL NOT start another while the marker `.claude/angon/state/prs.started` is younger
than 30 s. A repo for which `gh` is missing, fails or prints invalid JSON SHALL have no PRs. Each cached PR SHALL
carry its base branch, and an open PR whose base is neither the repo's base branch (`repos[].base_branch`, else
`conventions.base_branch`, else `main`) nor the head of another open PR of the repo (its parent was merged or closed)
SHALL get status `retarget`. The flag stays a plain `retarget` (the cache keeps no target): the target and the
`gh pr edit` command come from `tasks.py pr-state <id>` (`retarget to <base>`, tasks feature "PR state from a
command"), which also covers a stacked child with no PR yet whose parent PR is merged.
The refresher SHALL fetch the newest 100 open PRs per repo. With `hud.pr_authors` (a non-empty list of GitHub logins
and/or `"@me"`, compared case-insensitively; null or absent: no filter) it SHALL cache only the PRs of these authors, after
`retarget` is computed on all fetched PRs; a PR without an author matches nobody. `"@me"` SHALL be the `gh` user on the
PR's host (`gh api user --hostname <host>`), asked at most once per host and refresh and only when needed; when that
fails `"@me"` matches nobody and the other logins still count. `"@me"` is the recommended value: the config is shared by
a team. Any other value SHALL stop render and `apply-config`; the refresher itself SHALL treat it as no filter. A changed
filter takes effect at the next refresh.
Refs: ADR 0012 · task #0067, #0073, #0108, #0237, #0329

#### Scenario: stale cache
- **GIVEN** no `prs.json` (with or without a task or its repo)
- **WHEN** the status line runs twice within 30 s
- **THEN** the first run returns at once without PR lines, `gh` is called once in the background, and a later run shows the PRs

#### Scenario: stacked PRs
- **GIVEN** open PRs `f1` (base `main`), `f2` (base `f1`) and `f3` (base `f0`, merged and gone)
- **WHEN** the refresher runs
- **THEN** `f3` has status `retarget`, `f1` and `f2` keep theirs

#### Scenario: only my PRs
- **GIVEN** `hud.pr_authors` `["@me"]`, `gh` logged in as `alice`, and open PRs by `Alice` and `bob`
- **WHEN** the refresher runs
- **THEN** the cache holds only the PR by `Alice`

#### Scenario: my PR stacked on a colleague's
- **GIVEN** `hud.pr_authors` `["alice"]` and a PR by `alice` whose base is the head of an open PR by `bob`
- **WHEN** the refresher runs
- **THEN** the cache holds only the PR by `alice`, and its status is not `retarget`

#### Scenario: gh user unknown
- **GIVEN** `hud.pr_authors` `["@me", "bob"]` and a failing `gh api user`
- **WHEN** the refresher runs
- **THEN** the cache holds the PRs by `bob`

### Requirement: Refresh right after a PR change
The `hud` component SHALL register a `PostToolUse` hook with matcher `Bash` (`pr_cache.py`) that, when the command
contains `gh pr create`, `ready`, `edit`, `close` or `reopen` (a text match), makes an existing `prs.json` due for
refresh: its `written_at` becomes at most now − 60 s (still shown, since it is younger than 300 s) and the marker
`prs.started` is removed, so the next status line run starts the refresher without waiting for the TTL or the guard.
The hook SHALL NOT call `gh`, SHALL print nothing, SHALL leave the cache alone for any other command and SHALL fail
open. The new PR then appears once the refresher has finished and the harness renders the status line again (on the
next conversation update, at the latest after `refreshInterval` 30 s).
Refs: task #0232

#### Scenario: gh pr create
- **GIVEN** a fresh `prs.json` and a `prs.started` marker younger than 30 s
- **WHEN** a Bash call `gh pr create --fill` completes
- **THEN** `prs.json` keeps its PRs with `written_at` at least 60 s old, the marker is gone, and `gh` is not called by the hook

#### Scenario: unrelated command
- **GIVEN** a fresh `prs.json`
- **WHEN** a Bash call `ls` completes
- **THEN** `prs.json` is unchanged and `gh` is not called

### Requirement: Retarget reminder at session start
Session status SHALL list the open PRs the cache (filtered by `hud.pr_authors`) flags `retarget`
(`<repo> #N <url> (base <branch>)`) under
`PRs to retarget`, reading only the cache (no `gh` call) and nothing when the cache is older than 300 s.
Refs: task #0108, #0329

#### Scenario: retarget PR in a fresh cache
- **GIVEN** a fresh cache with PR #5 of `svc-api` flagged `retarget` on base `feature/a`
- **WHEN** a session starts
- **THEN** the status has `PRs to retarget (…):` and `  - svc-api #5 <url> (base feature/a)`

#### Scenario: gh fails
- **GIVEN** `gh` exits with an error or is not installed
- **WHEN** the refresher has run and the status line runs
- **THEN** there are no PR lines and the status line does not fail

### Requirement: Usage state
The status line SHALL write the rate limits and a context block (`session_id`, used %, tokens, window size) atomically to
the project's `.claude/angon/state/usage.json` on every run, and SHALL NOT fail when it cannot. When the input has no
`rate_limits` the earlier windows SHALL stay with the time they were last received. A reader SHALL drop windows whose
`resets_at` has passed or that were last received more than 900 s ago, and SHALL treat a file written more than 900 s ago, a
missing file or a broken file as no data. Only the context block is tagged with a session (the last writer wins).
The `hud` component declares its state files (`usage.json`, `prs.json`, `prs.started`, `usage_warned_*.json`,
`sessions/*`) in `component.json` `state`: render deletes them when `hud` is disabled, and any of them not modified for
7 days (ADR 0022).
Refs: ADR 0012 · ADR 0022 · task #0068 · task #0131

#### Scenario: carried windows age out
- **GIVEN** rate limits received once, then only status line runs without `rate_limits` for more than 900 s
- **WHEN** a reader asks for the usage
- **THEN** it gets the context block and no windows

#### Scenario: stale state
- **GIVEN** a `usage.json` written 901 s ago
- **WHEN** a reader asks for the usage
- **THEN** it gets no data

#### Scenario: expired window
- **GIVEN** a state whose 5h `resets_at` is in the past and whose 7d window is still running
- **WHEN** a reader asks for the usage
- **THEN** only the 7d window is returned

### Requirement: Stop before the limit
The `hud` component SHALL register a `UserPromptSubmit` and a `PostToolUse` (all tools) hook (`usage_guard.py`, next to the handoff context monitor on `UserPromptSubmit`) that, when
the 5h `used_percentage` is at or above 90 %, or 85 % when this session's context is above 200k tokens, or the 7d
`used_percentage` is at or above 90 % (whatever the context size), injects one message naming each window at its level: start no new subagents, save the task memo now, offer
`/angon-handoff`. The message names how the context size was found (tokens from the statusLine, derived from used % and window
size, or unknown). On `UserPromptSubmit` the message is plain stdout; on `PostToolUse` it is a JSON `hookSpecificOutput.additionalContext`
(plain stdout does not reach the model there), so a long turn is warned mid-turn. A `PostToolUse` event with `agent_id` (a
tool call inside a subagent) SHALL print nothing and write no state; the main agent is warned on its next tool call. It SHALL
warn once per session, window and `resets_at` (state `.claude/angon/state/usage_warned_<session_id>.json`, shared by both
events), SHALL re-arm a window by its new `resets_at`, and SHALL print nothing on missing, stale or broken data
(fail open). The levels are fixed constants (`angon/usage.py`); a config that still sets `hud.usage_warn_at`,
`hud.usage_warn_at_high_context` or `hud.usage_warn_at_weekly` SHALL stop render and `apply-config` with a message to
delete the key. The message carries the whole instruction: the `CLAUDE.md` section "Session HUD" holds only the
memo-Plan line (task #0139).
Refs: ADR 0012 · task #0068 · task #0074 · task #0124 · task #0145 · task #0139

#### Scenario: at the threshold
- **GIVEN** a fresh state with the 5h window at 90 %
- **WHEN** the user submits a prompt
- **THEN** the hook prints one `[angon usage]` message; below 90 % it prints nothing

#### Scenario: a removed level key stops render
- **GIVEN** a config with `"hud": {"usage_warn_at": 80}`
- **WHEN** render runs
- **THEN** it exits 1 naming `hud.usage_warn_at` as removed and telling to delete the key

#### Scenario: high context
- **GIVEN** the 5h window at 87 % and this session's context at 250k tokens
- **WHEN** the user submits a prompt
- **THEN** the hook warns at the 85 % level

#### Scenario: once per window
- **GIVEN** the hook has warned for the current 5h `resets_at`
- **WHEN** the user submits another prompt, and later the window has a new `resets_at` at 90 % or more
- **THEN** the first prompt gets no message and the one in the new window does

#### Scenario: weekly window
- **GIVEN** the 7d window at 90 % (the 5h window absent or below its level), and later the 5h window at 92 % in the same 7d
  window
- **WHEN** the user submits a prompt each time
- **THEN** the first message names the weekly window, the second only the 5h window; a new 7d `resets_at` at 90 % or more
  warns again, and the 7d level stays 90 % in a context above 200k tokens

#### Scenario: mid-turn warning
- **GIVEN** the 5h window at 90 % or more and no warning yet for this `resets_at`
- **WHEN** the main agent finishes a tool call
- **THEN** the hook prints one JSON object with `additionalContext` holding the `[angon usage]` message

#### Scenario: subagent tool call skipped
- **GIVEN** the 5h window at 90 % or more and no warning yet
- **WHEN** a tool call inside a subagent finishes (the event has `agent_id`)
- **THEN** the hook prints nothing and writes no state, so the main agent still gets the warning on its next tool call

#### Scenario: shared once per window
- **GIVEN** the hook has warned on a `PostToolUse` event for the current `resets_at`
- **WHEN** the user submits a prompt (or the reverse order)
- **THEN** the second event stays silent

### Requirement: Colours
The HUD SHALL colour its lines when `NO_COLOR` is not set. Labels and separators are dim: ` · `, ` - `, `next: `,
`ctx `, `5h `, `7d `, the `↻HH:MM` reset time, the repo label and ` ≠ task branch `. Content: the task id bold cyan
(title and step plain); the model name bold green; the ctx/usage values coloured by level (see above); the branch name
green, bold red when it is not the task's branch (the expected branch plain), the dirty `*` yellow; a PR's `#N` cyan,
its URL bright blue (ANSI 94), a linked `alias#N` cyan, the title plain and its status `mergeable` green, `conflicts` red, `draft` dim (`open`
plain); `✗` and the names of failed checks red, their `, `, ` +N` and the ` · ` before them dim. Every coloured span and
every hyperlink SHALL be closed, also when `fit` cuts a line inside it, and the cut SHALL count visible characters only
(no colour codes, no OSC 8 sequences). With `NO_COLOR` the output SHALL contain no escape codes, hyperlinks included.
Refs: task #0075 · task #0076 · task #0329

#### Scenario: coloured line
- **GIVEN** a task `0066` with a next step on a wrong, dirty branch, and an open PR with conflicts
- **WHEN** the status line runs
- **THEN** the id is bold cyan, `next: ` dim and the step plain, the branch bold red, `*` yellow, ` ≠ task branch `
  dim and the expected branch plain, `#N` cyan, the URL bright blue and `conflicts` red

#### Scenario: NO_COLOR
- **GIVEN** `NO_COLOR` is set
- **WHEN** the status line runs
- **THEN** the output has no escape codes and equals the uncoloured text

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
