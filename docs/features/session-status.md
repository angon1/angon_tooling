# session-status

## Purpose
The `[angon status]` block the SessionStart hook (`components/session-status/hooks/session_status.py`, logic: `angon/status.py`) adds to a new
session's context. This file covers what task #0109 added; the rest of the block (tasks, queue, repos, contracts, PRs to
retarget, version, stale instance) is documented in `hud.md`, `contracts.md` and `claude-code-compat.md`.

## Requirements

### Requirement: The block carries its own instruction
The first line of the block SHALL start with `[angon status]` and say to mention what needs the user's attention in
the first reply, and that a standing order never widens a repo's git level; `CLAUDE.md` only names the block.
Refs: ADR 0015 ("Carriers on demand (task #0139)"), task #0139

#### Scenario: first line
- **GIVEN** any project
- **WHEN** a session starts
- **THEN** the first line of the block holds "first reply" and "never widens"

### Requirement: Concurrent coordinator warning
The statusLine (`hud`, on every refresh) and session status SHALL touch an empty file
`.claude/angon/state/sessions/<session_id>` (logic `angon/sessions.py`; files older than one day are deleted then).
Both `hud` and `session-status` declare `sessions/*` (ADR 0022): render keeps the heartbeats while either is enabled.
Session status SHALL add one line when another session id was seen within 2 minutes:
`⚠ Another coordinator session is active in this project_dir (<first 8 chars of its id>, N min ago): two writers in one
repo collide. Tell the user before writing to a repo.` It SHALL say nothing after `/clear` (event `source` `clear`: the
previous id is the same session), and a heartbeat failure SHALL never break the status or the HUD. On SessionEnd the
same hook SHALL delete its own session's file and print nothing, so the next session does not warn about it.
Refs: task #0109 (review 7.3) · ADR 0022 · task #0131 · task #0187

#### Scenario: second session
- **GIVEN** a heartbeat file of session `other-session-42` touched 1 minute ago
- **WHEN** session `me-1` starts
- **THEN** the status has `⚠ Another coordinator session is active in this project_dir (other-se, 1 min ago): …`

#### Scenario: the previous session ended
- **GIVEN** session `old-1` touched its heartbeat and then ended (SessionEnd)
- **WHEN** session `new-3` starts within 2 minutes
- **THEN** `old-1`'s file is gone and there is no warning

#### Scenario: old heartbeat
- **GIVEN** the other session's file is older than 2 minutes, or the session starts after `/clear`
- **WHEN** session status runs
- **THEN** there is no warning

### Requirement: Standing orders
For each in-progress milestone whose `memo.md` has a `## Standing orders` section, session status SHALL print
`Standing orders (milestone <id> <title>, tasks/<dir>/memo.md):` and the section's non-blank lines verbatim, indented,
at most 10, then `… (N more lines in tasks/<dir>/memo.md)`. When an order covers starting the next task, `angon-next`
and `angon-new-task` (after a close) SHALL start it without the "Start?" question, naming the order. A standing order
never widens a repo's git level and never allows a merge.
Refs: task #0109 (review Y9, ADR 0005)

#### Scenario: orders shown
- **GIVEN** in-progress milestone 0001 `M4` whose memo has `## Standing orders` with `- push + PR after every task
  without asking`
- **WHEN** a session starts
- **THEN** the status has `Standing orders (milestone 0001 M4, tasks/0001_m4/memo.md):` followed by
  `  - push + PR after every task without asking`

#### Scenario: capped
- **GIVEN** the section has 14 non-blank lines
- **WHEN** a session starts
- **THEN** 10 lines are shown, then `  … (4 more lines in tasks/0001_m4/memo.md)`

#### Scenario: planned milestone
- **GIVEN** a planned (not started) milestone with a `## Standing orders` section
- **WHEN** a session starts
- **THEN** its orders are not shown

### Requirement: At most one pattern line
With the component `patterns` the block SHALL hold at most one `Pattern:` line (`patterns.md`), only at session
startup (source `startup` or none; not after `/compact`, `/clear` or a resume); a broken patterns or decisions file
SHALL never hide the rest of the block.
Refs: ADR 0025 · tasks #0165, #0167 · `tests/test_patterns.py`

#### Scenario: not after compact
- **GIVEN** a key over threshold and no decision
- **WHEN** the status is built with source `compact`, `clear` or `resume`
- **THEN** it has no `Pattern:` line

#### Scenario: invalid decisions file
- **GIVEN** invalid JSON in `notes/angon_patterns.json`
- **WHEN** a session starts
- **THEN** the block renders with a one-line `Patterns unavailable: …` note

### Requirement: Worktree slots in the Repos lines
For a task with a `worktree` record (ADR 0029), the main checkout of that git root SHALL NOT be checked against the
task's branch (it stays on the base); instead each slot SHALL get its own line after the root's line:
`  - <repo> slot <slot> (task <dir>): <branch>, clean|N uncommitted change(s)`, with
` — ⚠ in-progress task expects branch <b>` when the slot is on another branch, or `MISSING (no worktree at <slot>/)`
when its dir is gone. The root's own line SHALL warn ` — ⚠ main checkout of a worktree root is off its base <base>
(tasks work in worktrees/; git -C <root> checkout <base>)` when the root has `repos[].worktrees` and its main checkout
is on another branch (ADR 0029 decision 3 holds only while it stays on the base), unless the `expects branch` warning
already applies.
Refs: ADR 0029 · task #0213 · task #0237

#### Scenario: task in a slot
- **GIVEN** task 0001 on repo web (`worktrees: 2`) in slot `worktrees/web-1` with one changed file, web on `main`
- **WHEN** a session starts
- **THEN** the block has `  - web: main, clean` with no `expects branch`, and
  `  - web slot worktrees/web-1 (task 0001_t): feature/0001-t, 1 uncommitted change(s)`

#### Scenario: slot on another branch or gone
- **GIVEN** slot `worktrees/web-1` switched to `other` and the dir of task 0002's slot `worktrees/web-2` deleted
- **WHEN** a session starts
- **THEN** the web-1 line ends with `⚠ in-progress task expects branch feature/0001-t` and the web-2 line reads
  `MISSING (no worktree at worktrees/web-2/)`

#### Scenario: main checkout off its base
- **GIVEN** repo web with `worktrees: 2`, task 0001 in slot `worktrees/web-1`, and web's main checkout on `stray`
- **WHEN** a session starts
- **THEN** the block has `  - web: stray, clean — ⚠ main checkout of a worktree root is off its base main (tasks work
  in worktrees/; git -C web checkout main)`

### Requirement: Unlisted repos
The block SHALL hold one line `Unlisted repo <dir>/: ...` for each directory directly in project_dir that has its own
`.git` (dir or file) and is not part of the layout: not the first path segment of a configured repo, not a tooling dir
(`angon_tooling`, `angon_local`, `tasks`, `notes`, `docs`, `worktrees`), not the team repo (first segment of
`team.path`, task #0258), not a rendered or seeded entry, not a
dot-dir, and not in `layout.keep_in_project_dir`. The line SHALL tell the coordinator to ask the user whether to add
the repo to the config (config draft → apply-config → render) and, if not, to add its name to
`layout.keep_in_project_dir`. Detection reads the file system only (no git call); the line shows after `/compact`
and `/clear` too.
Refs: task #0240 (idea #0041)

#### Scenario: new clone
- **GIVEN** repos svc-api, svc-web in the config and a git repo `svc-new/` in project_dir
- **WHEN** a session starts
- **THEN** the block has exactly one line starting `Unlisted repo svc-new/:` and none for svc-api or svc-web

#### Scenario: not reported
- **GIVEN** `angon_tooling/.git`, `worktrees/svc-web-1/.git`, `data/` without `.git`, `.hidden/.git`, and a monorepo
  part `mono/api` in the config with `mono/.git`
- **WHEN** a session starts
- **THEN** the block has no `Unlisted repo` line for any of them

#### Scenario: kept on purpose
- **GIVEN** `svc-new/` with `.git` and `layout.keep_in_project_dir: ["svc-new"]`
- **WHEN** a session starts
- **THEN** the block has no `Unlisted repo` line

### Requirement: Team lines
With the `team` key (ADR 0031) session status SHALL pull and publish the team repo at session start (source startup,
resume, clear or none; never after `/compact`), each network call bounded by 10 s, rebuild the derived files, and
print `Team: synced <age> (N unpublished)` (`just now` after its own sync), or when the remote is unreachable
`Team: offline — last sync <age>, N unpublished; nothing lost, the next sync publishes them`; a sync failure
SHALL never break the block. Tasks in progress, worktree slots and expected branches SHALL count only tasks owned by
the current developer or by nobody; other owners' in-progress tasks SHALL be one `Also in progress: <id> (<owner>;
<repos>), …` line, followed by one line per overlap. A `Conflicts: <ids>[, notes] — tasks.py sync --resolve <id|notes>`
line SHALL name my or unowned tasks flagged `conflict` and `notes` while `notes/.conflicts/` exists, and a `Set aside`
line the task dirs holding `.conflicts/` copies that no listed flag covers. With `team.backend` `drive` the line SHALL be
`Team: drive folder <remote> (synced by its client; claims are best effort)` (nothing is pulled; task #0267). Without
`team` none of these lines appear and nothing syncs.
Refs: ADR 0031 · tasks #0265, #0267 · `tests/test_team_sync_points.py`, `tests/test_team_drive.py`

#### Scenario: synced at start
- **GIVEN** machine A with an unpublished note
- **WHEN** a session starts on A
- **THEN** the remote has the note and the block has `Team: synced just now (0 unpublished)`

#### Scenario: offline at start
- **GIVEN** an unreachable team remote and one unpublished commit
- **WHEN** a session starts
- **THEN** the block has `Team: offline — last sync …, 1 unpublished; …` and the rest of the block

#### Scenario: no sync after compact
- **GIVEN** one unpublished commit
- **WHEN** the status is built with source `compact`
- **THEN** nothing is sent and the block has `Team: synced <age> (1 unpublished)`

#### Scenario: another developer's work
- **GIVEN** A's task 0001 on api in progress, touching `p`, and B's task 0002 on api touching `p`
- **WHEN** a session starts on B
- **THEN** Tasks in progress lists only 0002, the block has `Also in progress: 0001 (a; api)` and a line
  `0002 and 0001 (a) both touch p`, and no slot or branch line comes from 0001

#### Scenario: conflicts shown (T13)
- **GIVEN** B's `notes/x.md` lost to A's version in a sync
- **WHEN** a session starts on B
- **THEN** the block has `Conflicts: notes — tasks.py sync --resolve <id|notes>`, gone after
  `tasks.py sync --resolve notes`

#### Scenario: solo
- **GIVEN** no `team` key
- **WHEN** a session starts
- **THEN** the block has no Team, Also in progress, Conflicts or Set aside line
