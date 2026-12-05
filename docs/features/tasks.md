# tasks

## Purpose
Task bookkeeping in `tasks/`: the dependency and parent graph, the queue (`next`), what closing a task unlocks
(`after_close`) and the status page. The logic is the `angon.tasks` library (`angon/tasks/`); `tasks.py`
(`components/tasks/bin/tasks.py`, logic: `angon/tasks/cli.py`) is its command line. This file covers the graph rules fixed in task #0025; the rest
of the capability is documented when a task changes it.

## Requirements

### Requirement: One task API
Reading, writing and querying task files, the tasks map and the queue SHALL go through the `angon.tasks` library;
`tasks.py` SHALL only parse arguments, call the library and print its result. A refused operation SHALL raise
`TaskError` before anything is written; `tasks.py` prints it as `tasks: error: <message>` and exits 1.
Refs: ADR 0010, task #0059

#### Scenario: same output before and after
- **GIVEN** the golden tasks project `tests/golden/tasks_project/`, rendered
- **WHEN** the steps of `scripts/golden.py` `TASK_STEPS` run with the instance's `tasks.py`
- **THEN** stdout, stderr, exit code and the files each step changed equal `tests/golden/tasks_cli.json`,
  recorded before `tasks.py` became a thin CLI (re-recorded by task #0083 for the busy-repo rule and `held`)

#### Scenario: library refusal
- **GIVEN** a plan whose third task has an unknown type
- **WHEN** `angon.tasks.ops.new_batch` runs
- **THEN** it raises `TaskError` (`tasks[2]: unknown type ...`) and no task dir exists

### Requirement: Dead dependencies are reported, never waited on
`next` and `after_close` SHALL list in `replan` every unfinished task whose own dependency is abandoned or
does not exist, and SHALL NOT list it as ready or waiting. Each one is fixed by removing or repointing the
dependency.
Refs: task #0025

#### Scenario: dependency abandoned
- **GIVEN** task 0002 is planned and depends on 0001
- **WHEN** `tasks.py update 0001 --status abandoned` runs
- **THEN** its `after_close.replan` is `{"0002": ["0001"]}`, and `next` reports 0002 in `replan`, not in
  `waiting`
- **AND** after `tasks.py update 0002 --depends-on ""` task 0002 is ready

### Requirement: Insert-before keeps the chain intact
`new --insert-before <id>` SHALL make `<id>` depend on the new task while keeping its other dependencies (those
the new task does not carry), and SHALL reject the call before creating anything when it would build a
dependency cycle.
Refs: task #0025

#### Scenario: explicit dependencies
- **GIVEN** 0003 depends on 0001 and 0002
- **WHEN** `tasks.py new --slug d --depends-on 1 --insert-before 3` creates 0004
- **THEN** 0003 depends on 0002 and 0004

### Requirement: A new plan container starts planned
`tasks.py new` without `--status` SHALL create a `roadmap` or `milestone` as `planned` (no branch) and a task of
any other type as `in_progress`; an explicit `--status` SHALL always win.
Refs: task #0297

#### Scenario: milestone without --status
- **WHEN** `tasks.py new --slug m1 --type milestone` runs
- **THEN** the task is `planned` with no branch, while `tasks.py new --slug fix --type bugfix --repos api` gives
  an `in_progress` task

### Requirement: No parent cycle
`update --parent` SHALL fail when the task would become its own (indirect) parent.
Refs: task #0025

#### Scenario: grandchild as parent
- **GIVEN** 0003 is a child of 0002, which is a child of 0001
- **WHEN** `tasks.py update 0001 --parent 3` runs
- **THEN** it exits 1 with "parent cycle" and 0001 is unchanged

### Requirement: Ideas do not block a parent
`after_close.parent_complete` SHALL ignore children with status `idea`, and SHALL never name a `backlog` parent.
Refs: task #0025

#### Scenario: idea under a milestone
- **GIVEN** milestone 0001 has a planned task 0002 and an idea 0003
- **WHEN** 0002 is set `done`
- **THEN** `after_close.parent_complete` names 0001

### Requirement: An idea without a parent goes under the Backlog
`tasks.py new --status idea` without `--parent` SHALL put the idea under the Backlog: the lowest-id unfinished task
of type `backlog`, created on first use (slug `backlog`, title `Backlog`, status `planned`, no parent, no repos). An
explicit `--parent` wins, and a `roadmap` or `milestone` idea stays at the top level. `backlog` SHALL NOT be a type
`new` or `update` accepts, and `update --type` SHALL refuse changing the Backlog's own type. The Backlog SHALL never be in `next` (ready, parallel, held, waiting, needs_planning,
ideas, replan), never be started by a child and never be `after_close.parent_complete`. A promoted idea stays under
the Backlog; `update --parent` moves it. A done or abandoned Backlog is replaced by a new one on the next idea.
Refs: task #0242, ADR 0030

#### Scenario: created once, reused
- **GIVEN** an empty project
- **WHEN** `tasks.py new --slug maybe --status idea` runs twice (`--slug later` the second time)
- **THEN** `0001_backlog` (type `backlog`, status `planned`) exists once and both ideas 0002 and 0003 have parent 0001

#### Scenario: explicit parent and container ideas
- **GIVEN** planned milestone 0001
- **WHEN** an idea is created with `--parent 1`, and a milestone idea without a parent
- **THEN** the first has parent 0001, the second has no parent, and no Backlog exists

#### Scenario: the Backlog's type cannot change
- **GIVEN** the Backlog 0001 with idea 0002
- **WHEN** `update 1 --type feature` runs
- **THEN** it fails with an error naming the Backlog and 0001 keeps type `backlog` (task #0252)

#### Scenario: the Backlog stays out of the queue
- **GIVEN** the Backlog 0001 with ideas 0002 and 0003
- **WHEN** `tasks.py next` runs
- **THEN** `ideas` lists 0002 and 0003, every other list is empty and `message` is "backlog done, waiting for new tasks"

#### Scenario: a promoted idea under the Backlog
- **GIVEN** the Backlog 0001 with idea 0002
- **WHEN** `update 2 --status planned --type bugfix --repos api`, then `update 2 --status in_progress`, then
  `update 2 --status abandoned` run
- **THEN** 0002 keeps parent 0001 and `next` picks it, the start has no `containers_started` or
  `containers_not_started`, 0001 stays `planned`, and `after_close.parent_complete` is null

### Requirement: A milestone whose children are all ideas needs planning
`next` SHALL list a planned milestone with no pending dependencies in `needs_planning` when none of its children
is planned work (children with status `idea` do not count), and a task whose only children are ideas SHALL be
work, not a container. One function, `angon.tasks.graph.readiness`, decides every task's state for `next` and
for the roadmap.
Refs: task #0076

#### Scenario: idea-only milestone
- **GIVEN** milestone 0002 is done, milestone 0003 depends on it and has only the idea children 0004 and 0005
- **WHEN** `tasks.py next` runs
- **THEN** `needs_planning` lists 0003 and nothing is ready

#### Scenario: task with an idea under it
- **GIVEN** planned task 0001 with no dependencies and an idea 0002 under it
- **WHEN** `tasks.py next` runs
- **THEN** 0001 is ready

### Requirement: Milestones form a DAG
`next` SHALL list in `needs_planning` every planned milestone with no pending dependency, so parallel roots are
planned together; a milestone with several dependencies SHALL wait for all of them. A milestone with status `idea`
SHALL never be in `needs_planning` (it is listed under `ideas`). A planned milestone with a pending dependency
SHALL be listed in `waiting` with what it waits on, as a task is, and its children SHALL NOT be ready.
Refs: task #0243, task #0249

#### Scenario: parallel roots
- **GIVEN** a roadmap batch with milestones 0002 and 0003 without dependencies, 0004 depending on both and an
  `idea` milestone 0005, all without tasks
- **WHEN** `tasks.py next` runs
- **THEN** `needs_planning` lists 0002 and 0003, and `ideas` lists 0005

#### Scenario: join
- **GIVEN** 0002 and its task are done, 0003 has a planned task
- **WHEN** `tasks.py next` runs
- **THEN** 0004 is not in `needs_planning`; once 0003 is done too, it is

#### Scenario: milestone with unmet dependencies
- **GIVEN** milestone 0002 has a planned task, milestones 0004 and 0005 depend on 0002, 0005 has task 0006
- **WHEN** `tasks.py next` runs
- **THEN** `waiting` lists 0004, 0005 and 0006 on 0002, and neither 0004 nor 0006 is in `needs_planning` or ready

### Requirement: Starting a task starts its containers
Setting a task `in_progress` (by `update`, or `new` under a parent) SHALL set its `planned` ancestors to
`in_progress` and list them, nearest first, in `containers_started`. Ancestors in any other status are left
as they are; `idea` and `blocked` ones are listed in `containers_not_started` so the user decides about them. A
`backlog` ancestor is neither started nor listed.
Refs: task #0025

#### Scenario: task under a milestone under a roadmap
- **GIVEN** roadmap 0001, milestone 0002 and task 0003, all planned
- **WHEN** `tasks.py update 0003 --status in_progress` runs
- **THEN** 0001 and 0002 are `in_progress` and the output has `containers_started: ["0002", "0001"]`

#### Scenario: idea or blocked container
- **GIVEN** roadmap 0001 is an `idea`, milestone 0002 is `blocked`, task 0003 under it is planned
- **WHEN** `tasks.py update 0003 --status in_progress` runs
- **THEN** 0001 and 0002 keep their status and the output has
  `containers_not_started: {"0002": "blocked", "0001": "idea"}`

### Requirement: The status page shows broken links
The status page SHALL mark a missing parent (`parent X missing`) and a missing dependency
(`after X (missing)`), and SHALL list tasks in a parent cycle under `## Broken links (parent cycle)`.
Refs: task #0025

#### Scenario: orphans and a cycle
- **GIVEN** task 0002's parent dir and task 0004's dependency dir were deleted, and 0005 and 0006 are each
  other's parent
- **WHEN** `tasks.py build-map` runs
- **THEN** 0002 shows `· parent 0001 missing`, 0004 shows `· after 0003 (missing)`, and 0005 and 0006 are
  listed under "Broken links (parent cycle)"

### Requirement: A batch is validated whole before anything is created
`tasks.py new-batch` SHALL check every task of the plan and its parent (slug, `ref`, `depends_on`, `type`,
repos, `status`) before it creates the first task dir; a plan with any error SHALL create nothing. A dependency
SHALL be an int (an earlier ref) or an existing task id in canonical form (`0007`, `3241`, `3241-1`; ADR 0024).
A task's optional `status` SHALL be `planned` (the default) or `idea`; an `idea` that is not a roadmap or milestone
SHALL be refused in a batch without `parent` or `parent_id` (ADR 0030: a parentless idea lives under the Backlog).
Refs: task #0026, #0243

#### Scenario: a bad third task
- **GIVEN** a plan whose third task has the slug `!!!`
- **WHEN** `tasks.py new-batch plan.json` runs
- **THEN** it exits 1 with `cannot derive a slug from '!!!'` and no task dir is created

#### Scenario: unknown type
- **GIVEN** a plan task with `"type": "bogus"` (not in `conventions.task_types` nor roadmap/milestone)
- **WHEN** `tasks.py new-batch plan.json` (or `tasks.py new --type bogus`) runs
- **THEN** it exits 1 with `unknown type 'bogus'` and no task dir is created

#### Scenario: ambiguous dependency
- **GIVEN** task 0001 exists and a plan task has `"depends_on": ["1"]`
- **WHEN** `tasks.py new-batch plan.json` runs
- **THEN** it exits 1 with `use 1 for a batch ref or "0001" for an existing task` and creates nothing

#### Scenario: an idea milestone
- **GIVEN** a roadmap plan whose milestone has `"status": "idea"`
- **WHEN** `tasks.py new-batch plan.json` runs
- **THEN** that milestone is created as `idea` and the others as `planned`

#### Scenario: a batch idea without a parent
- **GIVEN** a plan without `parent` or `parent_id` whose feature task has `"status": "idea"` (or another task has
  `"status": "done"`)
- **WHEN** `tasks.py new-batch plan.json` runs
- **THEN** it exits 1 with `an idea needs a parent in a batch` (`status must be planned or idea`) and creates nothing

### Requirement: A batch task's memo Goal is the plan's goal
A task created by `tasks.py new-batch` SHALL get under `## Goal` of its memo the plan entry's `goal` only; an
entry without `goal` SHALL get its `description` there. The `description` SHALL stay the one-liner in
`task.json`.
Refs: task #0229

#### Scenario: goal and a tag-like description
- **GIVEN** a plan task with `"description": "[M0 | S | sonnet]"` and `"goal": "Health endpoint and tooling."`
- **WHEN** `tasks.py new-batch plan.json` runs
- **THEN** its memo's `## Goal` holds only `Health endpoint and tooling.` and `task.json` keeps the description

### Requirement: Concurrent writers lose no updates
The write operations of the library (`new_task`, `new_batch`, `update_task`, used by `tasks.py new`,
`new-batch` and `update`) SHALL hold an exclusive lock on `tasks/.lock` (POSIX `flock`, freed when the process
ends) while they read and write task files.
Refs: task #0026, task #0059

#### Scenario: parallel touch
- **GIVEN** task 0001
- **WHEN** 20 processes run `tasks.py update 0001 --touch f<i>.py` at the same time
- **THEN** `touched` of 0001 holds all 20 paths

#### Scenario: parallel touch through the library
- **GIVEN** task 0001
- **WHEN** 8 threads call `angon.tasks.ops.update_task(..., "1", touch=["p<i>"])` at the same time
- **THEN** `touched` of 0001 holds all 8 paths

### Requirement: touch accumulates paths
`tasks.py update --touch` SHALL accept repeated flags and comma-separated values, and append each path to
`touched` once, in the order given.
Refs: task #0027

#### Scenario: repeats and commas
- **GIVEN** task 0001
- **WHEN** `tasks.py update 1 --touch a --touch b,c d` runs
- **THEN** `touched` of 0001 is `a, b, c, d`

### Requirement: update promotes an idea to real work
`tasks.py update <id> --type <type> --repos <a,b>` SHALL set the task's type and repos with the checks of `new`
(an unknown type or repo, or a plan container with repos, exits 1 and writes nothing) and derive the branch as
`new` does; a branch set by hand stays. The memo header line (Type / Repos / Branch) follows. The type SHALL
change only while the task is an `idea` or `planned`.
Refs: task #0233

#### Scenario: promote an idea
- **GIVEN** idea 0002 `some_idea` under the Backlog, with no type and no repos
- **WHEN** `tasks.py update 2 --status planned --repos api --type bugfix` runs
- **THEN** 0002 has type `bugfix`, repos `svc-api` and branch `bugfix/0002-some-idea`, and `next` can pick it

#### Scenario: type of started work
- **GIVEN** task 0001 is `in_progress` with type `feature`
- **WHEN** `tasks.py update 1 --type bugfix` runs
- **THEN** it exits 1 and 0001 keeps type `feature`

### Requirement: cleanup deletes only listed candidates
`tasks.py cleanup --delete <path> ...` SHALL remove exactly the paths that the plain `cleanup` lists, after
validating all of them first; a path that is not a candidate SHALL make it exit 1 and delete nothing. A task's
`tmp/` or `logs/` is removed whole, a `notes/scratch/` file or a top-level stray file alone. `logs/` of a
finished task is a candidate above 5 MB unless it holds `logs/KEEP`. A top-level directory candidate (a repo
cloned but not configured, a data dir, the old `envs/`) is listed with "decide by hand" and SHALL NOT be deleted:
`--delete` naming one exits 1 and deletes nothing. `worktrees/` (the task slots, ADR 0029) and the team repo
(the first segment of `team.path`, ADR 0031, task #0258) SHALL never be listed.
The rule `.claude/rules/angon-tasks.md` ("Keep project_dir clean") SHALL let the coordinator delete the `tmp/` of a
done or abandoned task without asking and SHALL ask the user once for every other candidate.
Decided by: project owner, 2026-11-16, task #0027, task #0050 · task #0213 · project owner, 2026-11-15, task #0228 ·
project owner, 2026-11-30, task #0247

#### Scenario: deletes a listed candidate
- **GIVEN** a finished task with a non-empty `tmp/` and a file in `notes/scratch/`
- **WHEN** `tasks.py cleanup --delete tasks/0001_x/tmp notes/scratch/a.json` runs
- **THEN** both are removed, one `removed <path>` line each, and `notes/scratch/` itself stays

#### Scenario: refuses a non-candidate
- **GIVEN** a listed candidate `stray.txt`
- **WHEN** `tasks.py cleanup --delete stray.txt docs` runs
- **THEN** it exits 1 naming `docs` and `stray.txt` is not deleted

#### Scenario: refuses a top-level directory
- **GIVEN** an unknown top-level directory `newrepo/` and a stray file `stray.txt`, both listed
- **WHEN** `tasks.py cleanup --delete newrepo/ stray.txt` runs
- **THEN** it exits 1 saying top-level directories are decided by hand, and neither is deleted

#### Scenario: tmp of a done or abandoned task goes without asking
- **GIVEN** done task 0001 and abandoned task 0002, each with a non-empty `tmp/`, and a file in `notes/scratch/`
- **WHEN** the coordinator runs the cleanup of "Keep project_dir clean" at a close or a handoff
- **THEN** it deletes `tasks/0001_x/tmp/` and `tasks/0002_y/tmp/` without asking, asks the user about
  `notes/scratch/a.json`, and records both outcomes in the memo

#### Scenario: worktree slots
- **GIVEN** task 0001 in slot `worktrees/web-1`
- **WHEN** `tasks.py cleanup` runs, then `tasks.py cleanup --delete worktrees/`
- **THEN** `worktrees/` is not listed, the delete exits 1 naming it as not a candidate, and the slot stays

### Requirement: closing a task records when
`tasks.py close <id>` SHALL write a `closed` timestamp (ISO, seconds) to `task.json`; a later `update --status`
SHALL remove it. Tasks closed before the field existed have none: readers fall back to `updated`.
Refs: task #0031 · task #0084

#### Scenario: closed is set and cleared
- **GIVEN** an in-progress task
- **WHEN** `tasks.py close 1` runs, then `tasks.py update 1 --status in_progress`
- **THEN** `task.json` has `closed` after the first call and no `closed` after the second

### Requirement: close is the one way to done
`tasks.py close <id>` SHALL be the only command that sets `done`: on green it writes `done` and `closed`, rebuilds
the map and prints the task with `after_close`, the output `update --status done` had. `update --status done` SHALL
be refused with a pointer to `close`; `abandoned` and every other status stay on `update`. A work task passes the
close gate first (requirements below), also without a `contracts` registry; containers (roadmap, milestone) run no
checks. A task that is already done, or abandoned, is refused (abandoned is final: `update --status in_progress`
reopens it). A task with a `worktree` record SHALL have its slots removed after the checks pass and before `done` is
written (`git worktree remove`, never forced; the branch stays; listed as `worktree_removed`): a slot it cannot remove
(dirty outside what the gate reads, e.g. outside a monorepo part) refuses close and writes nothing else. An
abandoned task keeps its slot (`tasks.py worktree remove <id>` removes it).
Refs: ADR 0013 · ADR 0017 · ADR 0029 · task #0084 · task #0106 · task #0114 · task #0213

#### Scenario: abandoned task refused
- **GIVEN** task 0001 set to `abandoned` with `update`
- **WHEN** `tasks.py close 1` runs
- **THEN** it exits 1 naming `abandoned`, and the task stays abandoned

#### Scenario: close removes the worktree
- **GIVEN** task 0001 in slot `worktrees/web-1`, tested and committed there
- **WHEN** `tasks.py close 1` runs
- **THEN** 0001 is done without `worktree`, `worktrees/web-1` is gone, the branch stays, and the output has
  `worktree_removed: [{"root": "web", "slot": "worktrees/web-1"}]`; a slot dir deleted by hand is listed with
  `missing: true`

#### Scenario: dirty slot refused
- **GIVEN** task 0001 in slot `worktrees/mono-1` of parts web and api, with an untracked `stray.txt` at the slot root
- **WHEN** `tasks.py close 1` runs
- **THEN** it exits 1 naming `worktree remove worktrees/mono-1 failed`, the task stays in progress and keeps its slot
  and record; a modified tracked file fails `uncommitted` first

#### Scenario: update done refused
- **GIVEN** an in-progress task 0001
- **WHEN** `tasks.py update 1 --status done` runs
- **THEN** it exits 1 naming `tasks.py close`, and `task.json` is unchanged

#### Scenario: close without contracts
- **GIVEN** a config without `contracts` and task 0002 with no diff, the last child of milestone 0001
- **WHEN** `tasks.py close 2` runs
- **THEN** 0002 is done with `closed`, `after_close.parent_complete` names 0001, and no state file is written

#### Scenario: container
- **GIVEN** an in-progress milestone in a project with a `contracts` registry
- **WHEN** `tasks.py close` runs on it
- **THEN** it is done and no contract check runs

### Requirement: test records a configured check run
`tasks.py test <id> [--repo R] [--check NAME]` SHALL run the configured command of each selected check verbatim in
the repo (default: `test` and `lint` of every task repo that configures them; `--check`: `test`, `lint` or a
`repos[].close_checks` name; in the task's working tree: its worktree slot when task.json records one, ADR 0029)
and append `{repo, check, cmd, head_sha, tree, ok, at}` to `task.json` `test_runs`
(`tree`: the working tree incl. uncommitted and untracked files; plus `env`, the path in `VIRTUAL_ENV` or else
`CONDA_PREFIX` when one is set, and no other env value), one line per run under the memo's `## Tests`
(``<time> tasks.py test: <repo> <check> OK|FAILED at <sha7> — `<cmd>` ``, plus `` in env `<env>` `` with `env`) and the output to
`logs/test_<alias>_<check>.log`. It SHALL print `{"runs", "ok"}`, each run with its last 3 non-empty output lines
as `summary` (a red run adds the last 20 output lines as `tail`) and exit 1 when a run is red. A repo outside the task or a check no selected repo configures is refused.
The newest `test` and `lint` records SHALL also gate commits on the task branch (`tasks.py commit-gate`, run by the
git pre-commit hook: see git-guard).
Refs: ADR 0017, ADR 0019, ADR 0029 · task #0106, task #0121, task #0122, task #0215, task #0211

#### Scenario: the record gates a commit
- **GIVEN** task 0001 on `web` with its branch checked out and a staged change
- **WHEN** `tasks.py commit-gate web` runs before and after a green `tasks.py test 1` of that tree
- **THEN** it first exits 1 with `angon pre-commit: blocked` and `test: no run` on stderr, then exits 0

#### Scenario: green run recorded
- **GIVEN** task 0001 on `web` with `test_command: "true"`
- **WHEN** `tasks.py test 1` runs
- **THEN** it exits 0, `test_runs` holds one record with the tree of the working tree, the memo's Tests section
  has ``web test OK at <sha7> — `true` ``, and `logs/test_w_test.log` exists

#### Scenario: a task in a worktree is tested in its slot
- **GIVEN** repo `web` with `worktrees: 2` and task 0001 in slot `worktrees/web-1` (main checkout on `main`)
- **WHEN** `tasks.py test 1` runs
- **THEN** the command runs in `worktrees/web-1` and the record holds that slot's HEAD and working tree

#### Scenario: run in a tool env names it
- **GIVEN** `VIRTUAL_ENV` (or `CONDA_PREFIX`) set to an env path in the environment of `tasks.py test`
- **WHEN** `tasks.py test 1` runs
- **THEN** the record has `env` with that path, the memo line ends with `` in env `<path>` ``, and no other env
  value is recorded

#### Scenario: green run prints a summary
- **GIVEN** `test_command` printing `a`, `b`, an empty line, `3 passed`, an empty line
- **WHEN** `tasks.py test 1` runs
- **THEN** the run's `summary` is `a`, `b`, `3 passed` (the counts line reaches the caller without the log)

#### Scenario: red run
- **GIVEN** `test_command: "echo boom; false"`
- **WHEN** `tasks.py test 1` runs
- **THEN** it exits 1 with `ok: false` and `boom` in the run's `tail`, the memo line says `FAILED`, and the record
  is kept next to earlier ones

### Requirement: close requires a green run at the branch tree
For every task repo with a diff (`git diff <base>...<task branch>` of the committed refs; a trunk repo: its
`touched` paths under the repo path; no branch ref or no repo dir: no diff; a dir that is not a git repo is
refused), `tasks.py close` SHALL require for `test` (when `test_command` is set) and `lint` (when `lint_command` is
set) a newest record that is green and whose `tree` equals the committed tree of the task branch (trunk: base). A
missing, red or stale record fails as `<repo> <check>: no run | red at <sha> | stale (...)` with the exact
`tasks.py test <id> --repo <alias> --check <check>` to run; a passing one reads `green (tree of <branch> HEAD)`.
A branch repo that is on its task branch with a dirty working tree (tracked changes or untracked, non-ignored files) SHALL fail as `<repo> uncommitted: uncommitted work
on <branch>: commit or stash, then tasks.py test <id>`, also when it has no diff; a task with a worktree slot
is read there, not in the main checkout (ADR 0029). `--skip <check> --reason "..."`
SHALL accept the check in every repo of the task, append `{check, reason, at}` to `close_skipped` and list the
skipped checks of the call as `skipped` in the output; `test`, `lint` and `uncommitted` are never skipped, and a
name that is no check, or that matches no row of the task, is refused. Close runs no test command.
Refs: ADR 0017 · ADR 0029 · task #0106 · task #0114 · task #0211 · task #0230

#### Scenario: test, then commit
- **GIVEN** task 0001 whose changes are tested with `tasks.py test 1` before they are committed
- **WHEN** they are committed exactly as tested and `tasks.py close 1` runs
- **THEN** the task is done and `checks` lists `web test` as `green (tree of <task branch> HEAD)`, the tree it
  validated, not the sha the run was made at

#### Scenario: a later commit makes the run stale
- **GIVEN** a green run, then another commit that changes a file
- **WHEN** `tasks.py close 1` runs
- **THEN** it exits 1 with `web test: stale` and writes nothing

#### Scenario: skip with a reason
- **GIVEN** a diff that changes `src/app.py` only, with a green test record
- **WHEN** `tasks.py close 1 --skip test-paths --reason "config only"` runs
- **THEN** the task is done, `close_skipped` holds `test-paths` with the reason and the output lists it in `skipped`

#### Scenario: test and lint are never skipped
- **GIVEN** a diff and no run
- **WHEN** `tasks.py close 1 --skip test --reason "suite needs the GPU box"` runs
- **THEN** it exits 1 with `--skip test: never skipped` and the `tasks.py test` command to run, and writes nothing

#### Scenario: clean tree and no diff needs nothing
- **GIVEN** a task branch without commits and a clean working tree
- **WHEN** `tasks.py close 1` runs
- **THEN** the task is done with no `checks`

#### Scenario: uncommitted work refused
- **GIVEN** a task branch without commits, checked out, with an uncommitted change or an untracked file
- **WHEN** `tasks.py close 1` runs
- **THEN** it exits 1 with `web uncommitted` and the fix (commit or stash, then `tasks.py test`), and writes nothing

#### Scenario: a task in a worktree closes from its slot
- **GIVEN** task 0001 in slot `worktrees/web-1` whose changes are tested and committed there, and an untracked file
  in the main checkout `web/`
- **WHEN** `tasks.py close 1` runs
- **THEN** the task is done; with an uncommitted change in the slot instead, it exits 1 with `web uncommitted`

#### Scenario: trunk repo
- **GIVEN** a trunk repo `web` and a task with `touched: ["web/src/app.py"]`
- **WHEN** `tasks.py close 1` runs without, then with a `tasks.py test 1` run at the base tree
- **THEN** the first call fails with `web test: no run`, the second closes the task

### Requirement: Monorepo parts are gated and branched per part and per git root
For a monorepo part (ADR 0026) the gate SHALL look only at the part: the diff (`-- <part>`, paths relative to the
part), the `uncommitted` row (`git status -- <part>`), the recorded `tree` of `tasks.py test`, the branch tree the
close gate compares it with, and the pre-commit gate (each part the staged change touches, at its subtree). A
plain repo keeps the whole-repo behavior. `tasks.py new`, `show` and `update --status in_progress` SHALL print
`branch_dirs: {dir: start}`: one dir per git root of the task's branch repos, where `angon-new-task` creates the one
task branch (`git checkout -b <branch> <start>`) and opens one PR (`--base <start>` without `origin/`). The start is
the recorded stacked `start_point` of that root, else the repo's own base branch (`repos[].base_branch`).
Refs: ADR 0026 · task #0170, task #0236

#### Scenario: a change in another part
- **GIVEN** parts `web` (`mono/web`) and `api` (`mono/api`), task 0001 on both, green `test` records for both
- **WHEN** a change in `mono/api` is committed
- **THEN** `changed_paths` lists it under `api` as `src/...` only, `web` stays green and `api` is stale

#### Scenario: pre-commit in a monorepo
- **GIVEN** the same task with a green `web` record and no change since
- **WHEN** a change under `mono/api` is staged and committed
- **THEN** the commit is blocked naming `--repo api` only; a commit that stages only the tested `web` tree passes

#### Scenario: one branch dir per root
- **GIVEN** task 0001 on `web` and `api`
- **THEN** `tasks.py show 1` has `branch_dirs: {"mono": "main"}`; a task on two plain repos lists both repo dirs

#### Scenario: a repo on develop
- **GIVEN** repo `web` with `base_branch: develop`, repo `api` on main, task 0002 on both depending on `done` task
  0001 whose `feature/0001-a` on api is not merged
- **WHEN** `tasks.py update 2 --status in_progress` runs
- **THEN** the output has `branch_dirs: {"api": "feature/0001-a", "web": "develop"}`, and `show 2` the same

### Requirement: Whole-repo operations run once per git root
Operations on a whole git repo SHALL run once per git root, not per monorepo part (ADR 0026), labeled like
`pr-state` (`<root> (<parts>)`; a single repo keeps its name): `angon-get-fresh-main.sh` (one row, one
checkout/fetch/fast-forward, after `git worktree prune`, which drops only the metadata of task slots whose dir is
gone, ADR 0029), the git hooks render installs (`manifest.git_hooks` lists the root), the session status
`Repos:` line, and the HUD's PR cache (`prs.refresh` runs `gh pr list` in the root dir). Plain repos are unchanged.
Refs: ADR 0026 · task #0171 · task #0213

#### Scenario: a monorepo with two parts
- **GIVEN** parts `web` (`mono/web`) and `api` (`mono/api`) of the git repo `mono`, with no remote
- **WHEN** `angon-get-fresh-main.sh` runs
- **THEN** it prints one row `mono (web, api)` with `no remote — checkout only`; with `web` selected, the row is `web`
- **AND** the session status shows `- mono (web, api): main, clean`, render installs the hooks in `mono/.git/hooks`
  once, and `prs.refresh` calls `gh` once, in `mono/`

### Requirement: close checks by changed path
`repos[].close_checks: [{name, command, paths}]` SHALL be required by close for a repo with a diff when one of its
`paths` globs (`*` crosses `/`) matches a changed path, or always when it has no `paths`; it is recorded with
`tasks.py test <id> --check <name>` and skipped with `--skip <name> --reason`. Render and `apply-config` SHALL
refuse an invalid entry (name `[a-z][a-z0-9-]{0,30}`, unique per repo, not a built-in check name; non-empty
command; `paths` a list of globs), every finding at once.
Refs: ADR 0017 · task #0106

#### Scenario: e2e on a source change
- **GIVEN** `close_checks: [{"name": "e2e", "command": "make e2e", "paths": ["src/*"]}]` and a branch that changes
  `src/app.py`
- **WHEN** `tasks.py close 1` runs with only a green `test` record
- **THEN** it fails with `web e2e: no run` and `--check e2e`; after `tasks.py test 1 --check e2e` it closes

#### Scenario: no e2e on a docs change
- **GIVEN** the same config and a branch that changes only `docs/y.md`
- **WHEN** `tasks.py close 1` runs with a green `test` record
- **THEN** the task is done and no `e2e` row exists

### Requirement: companion paths
When a repo's diff has a code path (not a test path, not `*.md`, not under `docs/`, not `VERSION`), close SHALL
require a changed path matching `repos[].test_paths` in a repo with a test command (check `test-paths`; default
globs cover `tests/`, `test/`, `test_*`, `*_test.*`, `*.test.*`, `*.spec.*`, `__tests__/`; `[]` turns it off), and
in a `repos[].spec: "openspec"` repo a changed `openspec/` path (`speckit`: `specs/`; check `spec`). Both are
skipped by name with a reason.
Refs: ADR 0017 · task #0106 · task #0144

#### Scenario: code without tests
- **GIVEN** a branch that changes `src/app.py` only, with a green test record
- **WHEN** `tasks.py close 1` runs
- **THEN** it fails with `web test-paths`; with `tests/test_app.py` also changed it closes; `--skip test-paths
  --reason "config only"` closes it too

#### Scenario: release-only diff
- **GIVEN** a branch that changes only `VERSION` and `CHANGELOG.md`, with a green test record
- **WHEN** `tasks.py close 1` runs
- **THEN** it closes with the `test` row only (no `test-paths` row)
Refs: task #0144

#### Scenario: OpenSpec not updated
- **GIVEN** a repo with `spec: "openspec"` whose branch changes code and tests but nothing under `openspec/`
- **WHEN** `tasks.py close 1` runs
- **THEN** it fails with `web spec`; with an `openspec/changes/...` path it closes; `--skip spec --reason` closes it

### Requirement: Specialist report capture
With the `tasks` component, a `SubagentStop` event of `angon-<alias>-specialist` SHALL write the agent's final text
verbatim to `tasks/NNNN_slug/reports/<alias>_<n>.md` (n = 1 + the highest existing n; a file is never overwritten,
except a blocked report by its re-stop) of its task: the single in-progress work task whose dir (`tasks/<dir>`) the
agent's brief (its first user message) names; else the in-progress work task with that repo, among several the one
whose own checkout (its worktree slot, else the repo, ADR 0029) is on its branch. Any other agent (not a locator/helper type) SHALL be captured to
`<agent_type>_<n>.md` only in the task its brief names. The text is the last `SubagentHandback` message in the
agent transcript, else `last_assistant_message`; a stop without a handback SHALL be written only while that agent
(agent_id) has no report in the task yet. A header written by the hook comes first: agent and agent_id,
repo, `branch`, `head` and `dirty` read from git at capture in the task's checkout (its slot when it has one), `captured` (UTC), `source` (`handback` |
`last_message`), then a `---` line. A specialist with no task, an unknown alias or no text SHALL write nothing and
print one `[angon report]` systemMessage. The hook SHALL always exit 0 (a format block is a stdout decision, see
the report format gate): bad input or any error writes nothing and prints nothing.
Refs: ADR 0018, ADR 0020, ADR 0029 · task #0107, task #0122, task #0194, task #0213, task #0214

#### Scenario: one task with the repo
- **GIVEN** task 0001 in progress with repo web (alias w) and `reports/w_1.md`
- **WHEN** `angon-w-specialist` stops with text T
- **THEN** `reports/w_2.md` holds the header (branch and HEAD of web) and T

#### Scenario: handback
- **GIVEN** a transcript whose last `SubagentHandback` message is M, after a stray text S, and no
  `last_assistant_message` in the event
- **WHEN** the agent stops
- **THEN** the report holds M with `source: handback`

#### Scenario: two tasks on one repo
- **GIVEN** tasks 0001 and 0002 in progress with repo web, web checked out on the branch of 0002
- **WHEN** `angon-w-specialist` stops with a brief that names no task dir
- **THEN** the report is written to 0002; with web on neither branch no file is written and one
  `[angon report] ... 2 work tasks in progress with repo web (0001, 0002), none on their branch: name the task dir
  (tasks/<dir>) in the brief` warning is printed

#### Scenario: two tasks on one worktree repo
- **GIVEN** tasks 0001 and 0002 in progress with repo web (`worktrees: 2`) in slots `worktrees/web-1` and `web-2`
- **WHEN** `angon-web-specialist` stops with a brief that names `tasks/0002_<slug>/`
- **THEN** the report is written to 0002 with the branch, HEAD and dirty state of `worktrees/web-2`; with no task
  dir in the brief both slots are on their branch, nothing is written and the warning says `2 on their branch`

#### Scenario: a monorepo part in a worktree slot
- **GIVEN** parts web and api of git root `mono` (`worktrees: 2`) and task 0001 on web in slot `worktrees/mono-1`
- **WHEN** `angon-web-specialist` stops
- **THEN** the header has the branch and HEAD of `worktrees/mono-1` (the part's git root is derived as on config
  load), not those of the main checkout on main, and close accepts the report

#### Scenario: the brief names the task
- **GIVEN** tasks 0001 and 0002 in progress and a general-purpose agent whose brief names `tasks/0002_<slug>/`
- **WHEN** it stops
- **THEN** its report is `0002/reports/general-purpose_1.md`; with no task dir in the brief nothing is written

#### Scenario: handback after a background wait
- **GIVEN** task 0001 in progress with repo web (alias w), web dirty
- **WHEN** `angon-w-specialist` ends a turn with "Waiting for the test run." and later stops with a handback
- **THEN** `reports/w_1.md` holds the waiting line (not blocked), `reports/w_2.md` the handback (`source: handback`),
  and a further stop without a handback writes nothing

### Requirement: Report format gate
On an implementation stop of `angon-<alias>-specialist` whose text is a `SubagentHandback` message (the repo is dirty, or HEAD differs from the `head` of its
newest report; no report yet: from the base branch tip; trunk: dirty only), the capture hook SHALL check the text for
the Markdown headings `## Changed`, `## Tests`, `## Contract impact`, `## Decision impact`, (`## Feature impact`
where the template renders it), `## Open issues` in this order; other headings are allowed. On a mismatch it SHALL
first write the report with a `format: off (...)` header line, then print `{"decision": "block", "reason": ...}`
naming the missing and out-of-order headings and the required list (a block that does not resume the agent still
leaves the report on disk). On the re-stop (`stop_hook_active`) of the same agent it SHALL overwrite that file: as-is
with one `[angon report]` systemMessage when still off, without the `format` line when fixed. A stop without a
handback and other agents are never blocked.
Refs: ADR 0020 · task #0122 · task #0114 · task #0194

#### Scenario: missing heading after a commit
- **GIVEN** task 0001 in progress with repo web (alias w) and a commit on its branch
- **WHEN** `angon-w-specialist` stops with a report without `## Contract impact`
- **THEN** `reports/w_1.md` holds the report with `format: off (missing ## Contract impact; ...)` and the hook
  blocks with `missing ## Contract impact` in the reason

#### Scenario: re-stop
- **GIVEN** the blocked `reports/w_1.md` and the same report with `stop_hook_active: true`
- **WHEN** the agent stops again
- **THEN** `reports/w_1.md` is overwritten with it as-is, no `w_2.md` is written, and one
  `[angon report] ... report format still off` warning is printed

#### Scenario: plan-only stop
- **GIVEN** a clean repo at the base branch tip and no report yet
- **WHEN** `angon-w-specialist` stops with a plan in any format
- **THEN** it is captured and not blocked

#### Scenario: extra headings
- **GIVEN** a report with the required headings in order plus `## Summary` and `## Commit`
- **WHEN** the specialist stops after a commit
- **THEN** it is captured and not blocked

#### Scenario: other agents
- **GIVEN** a commit on the task branch
- **WHEN** a `general-purpose` agent hands back text off the format
- **THEN** it is captured to `reports/general-purpose_1.md` and not blocked

Best effort: a `SubagentStop` of any other agent type (not `Explore`, `angon-code-searcher`, `angon-log-reader`,
`claude-code-guide`, `statusline-setup`, `fork`) SHALL be captured to `reports/<agent_type>_<n>.md` (header
without repo fields) when exactly one work task is in progress in the project; otherwise nothing is written and
nothing is printed. Close never checks these reports.
Refs: ADR 0018 · task #0107

#### Scenario: analysis subagent
- **GIVEN** one work task in progress
- **WHEN** a `general-purpose` subagent hands back M
- **THEN** `reports/general-purpose_1.md` holds M

#### Scenario: locator agent skipped
- **GIVEN** one work task in progress
- **WHEN** an `Explore` or `fork` agent stops, or any agent stops while two tasks are in progress
- **THEN** no file is written and nothing is printed

### Requirement: Close checks the specialist report
With the `specialists` component, close SHALL require, for every task repo whose diff has a code path (the
`test-paths` filter), a report `reports/<alias>_<n>.md` whose body has a `## Tests` heading; of these the newest
one SHALL have the header `branch` equal to the task branch (trunk: the base branch). `head` is information only.
The check is named `report`; `--skip report --reason "..."` covers a change the coordinator made itself and the
general-purpose fallback specialist.
Refs: ADR 0018 · task #0107

#### Scenario: green
- **GIVEN** a code change with a green test record and `reports/w_1.md` with `## Tests`, captured on the task branch
- **WHEN** `tasks.py close 1` runs
- **THEN** the task is done and `checks` lists `web report` green

#### Scenario: missing report
- **GIVEN** a code change and no report
- **WHEN** `tasks.py close 1` runs
- **THEN** it fails with `web report: no specialist report with a ## Tests section` naming `--skip report --reason`

#### Scenario: a follow-up does not hide the report
- **GIVEN** `reports/w_1.md` with `## Tests` and a later `reports/w_2.md` without it
- **WHEN** `tasks.py close 1` runs
- **THEN** `w_1.md` is the one checked and the task closes

#### Scenario: captured on another branch
- **GIVEN** the only report with `## Tests` was captured while web was on `main`
- **WHEN** `tasks.py close 1` runs
- **THEN** it fails with `reports/w_1.md was captured on main, not feature/0001-t`

#### Scenario: docs-only diff or specialists off
- **GIVEN** a diff of `docs/` and `*.md` paths only, or a config without the `specialists` component
- **WHEN** `tasks.py close 1` runs
- **THEN** no `report` row exists

#### Scenario: skipped with reason
- **GIVEN** a code change and no report
- **WHEN** `tasks.py close 1 --skip report --reason "done by the coordinator"` runs
- **THEN** the task is done and `close_skipped` holds `report`

### Requirement: stats report process metrics
`tasks.py stats [--as-of DATE|DATETIME] [--json]` SHALL read `tasks/` without writing anything and report over
closed tasks (status done, not roadmap/milestone, closed at or before `--as-of`; a date alone means the end of that
day; a task created after it is ignored): the number of closed tasks and of code tasks (feature, bugfix, hotfix,
refactor); of code tasks those whose memo `## Tests` section holds a test result (HTML comments ignored; a count
`<n> passed` / `<n> failed`, or `OK` / `FAILED`) and those with an `implementation_plan.md`; of closed tasks those with a `decisions.md` and those whose `decisions.md` has a
`User decided` line with a quote. `--json` SHALL print the same values as `as_of`, `process`, `outcome`,
`not_available`.
Refs: task #0031, task #0056

#### Scenario: counts on a synthetic tasks dir
- **GIVEN** closed tasks of several types, an open task and a milestone
- **WHEN** `tasks.py stats --json --as-of 2026-11-10` runs
- **THEN** the open task and the milestone are not counted and each process metric matches its definition

#### Scenario: a Tests section without a result does not count
- **GIVEN** a closed code task whose memo `## Tests` section holds only progress lines, no test count, `OK` or `FAILED`
- **WHEN** `tasks.py stats --json` runs
- **THEN** that task is not counted in `tests_in_memo`

#### Scenario: as-of cuts the history
- **GIVEN** a task closed at 2026-11-01T10:00 and a task created on 2026-11-05
- **WHEN** `tasks.py stats --as-of 2026-11-01T09:30` runs
- **THEN** it counts no closed task; with `--as-of 2026-11-01` the first task counts and the second is ignored

### Requirement: stats report outcome metrics
`stats` SHALL report the entries of `notes/angon_feedback.md`
(lines `- YYYY-MM-DD [category] ...`, dated at or before `--as-of`, a `a|b` or `a,b` category counted once per part)
in total and per category, per 10 closed tasks. A missing feedback file SHALL count as zero entries.
Refs: task #0031 · task #0145

#### Scenario: feedback per category
- **GIVEN** a feedback file with entries `[skill]` and `[hook|rule]`
- **WHEN** `tasks.py stats --json` runs
- **THEN** `entries` is 2 and skill, hook and rule each have `n` 1

#### Scenario: no feedback file
- **GIVEN** a project without `notes/angon_feedback.md`
- **WHEN** `tasks.py stats` runs
- **THEN** it reports 0 entries and does not fail

### Requirement: unavailable metrics are labeled
`stats` SHALL print "close checks green first time" and "red CI after a push" as `not available yet` and give them
as `null` in `--json`, listing both in `not_available`.
Refs: task #0031, task #0056

#### Scenario: not available
- **WHEN** `tasks.py stats` runs
- **THEN** two lines say `not available yet`

### Requirement: `stats --json` carries pattern counters
`tasks.py stats --json` SHALL add a `patterns` block (ADR 0025): `keys`, a list with `calls`, `sessions`, `first` and
`last` of each counted key, and `decisions`, a list with `answer` and `date` from `notes/angon_patterns.json`; each row
names its key reduced to the program (or `mcp__<server>`) plus `has_second` (a second token existed), and nothing else
from those files (no full key, no session ids). Empty lists when the files are missing; a broken decisions file gives
`"decisions": null` and an `error` text. The text output is unchanged.
Refs: ADR 0025 · tasks #0165, #0167 · `tests/test_patterns.py::test_stats_json_patterns_block`

#### Scenario: counters and decisions
- **GIVEN** counters and decisions, among them key `ssh prod-db.internal.acme.com`
- **WHEN** `tasks.py stats --json` runs
- **THEN** the output has `patterns` with program-level keys (`ssh`, `has_second: true`), counts, session counts and
  decisions, and the hostname appears nowhere

### Requirement: Contract tasks and contract refs
A task MAY hold `contract` (`{"<contract id>": null | "<sha256>"}`, a contract task) and `contract_ref`
(`{"<contract id>": "<contract task id>" | "base"}`), set by `tasks.py new|update --contract <id>[,<id>]` and
`--contract-ref <id>=<task|base>[,...]` or the new-batch keys `"contract": ["<id>"]` and
`"contract_ref": {"<id>": <earlier ref> | "<id>" | "base"}`. The system SHALL accept only registered contract ids,
refuse a task holding both keys for one id, refuse a ref to a task without
`contract.<id>`, add each referenced task to `depends_on`, and write neither key when it is unset (no migration).
`update` replaces a key (`''` removes it) and SHALL refuse to remove a frozen hash.
Refs: ADR 0013 · task #0082

#### Scenario: a ref adds the dependency
- **GIVEN** contract task 0001 with `contract.items`
- **WHEN** `tasks.py new --slug w --repos web --contract-ref items=1` runs
- **THEN** the new task has `contract_ref: {"items": "0001"}` and `depends_on: ["0001"]`

#### Scenario: invalid contract keys create nothing
- **GIVEN** a registry with `items` and task 0001 without `contract`
- **WHEN** `tasks.py new` gets `--contract nope`, or `--contract-ref items=1`, or both `--contract items` and
  `--contract-ref items=base`
- **THEN** it exits 1 naming the problem and no task dir is created

#### Scenario: batch refs become real ids
- **GIVEN** a plan whose ref 1 has `"contract": ["items"]` and ref 2 has `"contract_ref": {"items": 1}`
- **WHEN** `tasks.py new-batch` runs
- **THEN** task 2 stores `contract_ref.items` as task 1's real id and depends on it; a ref to a later task or to
  a task without `contract.items` refuses the whole plan

#### Scenario: a frozen hash stays
- **GIVEN** a task whose `contract.items` holds a hash
- **WHEN** `tasks.py update <id> --contract ''` runs
- **THEN** it exits 1 (frozen, immutable) and the hash is unchanged

### Requirement: Ready tasks are ranked by what they unblock
`next` and `after_close` SHALL order `ready` by the number of unfinished tasks (ideas excluded) that wait on the
task, directly or through other waiting tasks (own and inherited dependencies), most first, then by id; that order
drives `next` and the greedy `parallel` pick. A ready task that unblocks N > 0 tasks SHALL end its `why` with
`; unblocks N`. Only work tasks count as waiters (never milestones, roadmaps or parents with work children); a
pending dependency on such a container passes the wait on to its open work descendants, so a ready task inside
milestone M1 counts the work of every milestone that depends on M1. A container with no open descendants (a
milestone not decomposed yet) SHALL count as one waiter, since it stands for work not planned yet.
Refs: task #0235, task #0250, task #0293

#### Scenario: a blocker comes before a lower-id leaf
- **GIVEN** ready tasks 0001, 0002, 0003 and 0006 (no repos), 0004 waiting on 0003, 0005 waiting on 0004 and 0007
  waiting on 0006
- **WHEN** `tasks.py next` runs
- **THEN** `ready` is 0003, 0006, 0001, 0002, `next` is 0003 and its `why` ends with `; unblocks 2`

#### Scenario: work inside a milestone others depend on comes first
- **GIVEN** milestones M2 and M3 that depend on M1 and M4 with no dependencies, one planned task in each
- **WHEN** `tasks.py next` runs
- **THEN** the task of M1 comes before the task of M4 and its `why` ends with `; unblocks 2`

#### Scenario: an empty milestone waiting on M1
- **GIVEN** milestone M1 with ready task 0006, milestone M2 that depends on M1 and has no tasks yet, and milestone
  M3 with no dependencies and ready task 0005
- **WHEN** `tasks.py next` runs
- **THEN** `next` is 0006 and its `why` ends with `; unblocks 1`

### Requirement: The why names an unmerged dependency
`next` and `after_close` SHALL add to a ready task's `why`, before `; unblocks N`,
`; dependency <id> not merged (<ref>)` for each git root where the task would stack on a done dependency whose branch
is not merged (the check of "A task stacks on an unmerged dependency"), and `; done dependencies not merged and
diverging (one parent only)` when they diverge. Git is asked only for ready tasks with a branch and a done
dependency that has one; a merged or branchless dependency leaves the `why` unchanged.
Refs: task #0299

#### Scenario: done but unmerged dependency in next
- **GIVEN** 0001 on api done with its branch `feature/0001-a` not merged into main, and 0002 on api depending on it
- **WHEN** `tasks.py next` runs
- **THEN** the `why` of 0002 is `dependencies done (0001); repos api; dependency 0001 not merged (feature/0001-a)`,
  and after the merge `dependencies done (0001); repos api`

### Requirement: One agent per repo in the queue
`next` and `after_close` SHALL keep out of `parallel` every ready task that touches a repo of an `in_progress`
work task (planning containers and parents with work children do not hold repos; tasks without repos are never
held this way), whatever `--parent` scope is asked. With the `team` key (ADR 0031), only `in_progress` work tasks
owned by the current developer or by nobody hold a repo, git root or part; another owner's task never holds
(requirement "other developers' work is shown, not held"). `parallel` is picked in `ready` order ("Ready tasks are ranked by
what they unblock"): a task joins when it shares
no repo with an earlier pick (tasks without repos share one coordinator slot). Monorepo parts of one git root
(ADR 0026) count as one repo: a task on another part of a busy or picked root is held, and the reason names the
root. A git root whose repos set `repos[].worktrees` is exempt from this rule and follows "Worktree roots run up to
N tasks" (ADR 0029 decision 6). `next` SHALL be the first task of `parallel` (null when it is empty), and `held` SHALL give `{id: reason}` for every other ready task. The session
status queue line SHALL count them (`, N held (reasons: /angon-next)`).
Refs: ADR 0013 · ADR 0026 · ADR 0029 · ADR 0031 · task #0083 · task #0086 · task #0169 · task #0209 · task #0235 ·
task #0264

#### Scenario: busy repo
- **GIVEN** task 0003 on api is `in_progress` and the ready tasks 0004 (api, web), 0005 (web), 0006 (web), 0007
  and 0008 (no repo)
- **WHEN** `tasks.py next` runs
- **THEN** `next` is 0005, `parallel` is `["0005", "0007"]` and `held` is
  `{"0004": "repo api busy (0003 in progress)", "0006": "shares repo web with 0005",
  "0008": "coordinator slot taken by 0007"}`

#### Scenario: busy git root
- **GIVEN** repos `web` (`mono/web`) and `api` (`mono/api`) in the git repo `mono`, `solo` in its own, and the
  ready tasks 0001 (web), 0002 (api), 0003 (solo)
- **WHEN** `tasks.py next` runs
- **THEN** `parallel` is `["0001", "0003"]` and `held` is `{"0002": "shares git root mono with 0001"}`; with 0001
  `in_progress`, `held` is `{"0002": "git root mono busy (0001 in progress)"}`

#### Scenario: another owner's task does not hold
- **GIVEN** a team project, task 0001 on api `in_progress` owned by `a@x`, and 0002 ready on api, on B's machine
- **WHEN** B runs `tasks.py next`
- **THEN** `next` is 0002 and `held` is `{}`; on A's machine 0002 is held `repo api busy (0001 in progress)`

### Requirement: Worktree roots run up to N tasks
For a git root with `repos[].worktrees: N`, `next` and `after_close` SHALL hold a ready task on that root only when
N tasks (`in_progress` work tasks plus tasks already picked for `parallel`) touch that root, counting as well every
other task of any status (blocked, done, abandoned) whose task.json still records a `worktree` slot on that root (the
slot is taken until `tasks.py worktree remove`; a done or abandoned task's slot only while its dir exists, the rule
of `tasks.py worktree add`); a task on several parts of the root, or a picked task that records a slot, counts once. The reason SHALL be
`git root <root> full (N worktrees: <id> in progress|picked|<status> (holds <slot>), ...)`.
A shared repo of a plain worktree root (one repo on the root) does not hold a task. On a root with several parts
(a monorepo), checked after the cap, a task SHALL be held while a task `in_progress`, picked, or `blocked` with a
`worktree` slot on that root lists one of its parts: `part <alias> busy (<id> in progress|blocked)` or
`shares part <alias> with <id>` (a done or abandoned task with a slot counts against the cap only). Contract
conflicts (ADR 0013) and the coordinator slot still hold; roots without the key keep the busy rule.
With the `team` key (ADR 0031), only tasks owned by the current developer or by nobody count against the cap or hold
a part: another owner's `worktree` record is never read (its slot lives on another machine).
Refs: ADR 0029 · ADR 0031 · task #0209 · task #0237 · task #0246 · task #0264 · task #0251

#### Scenario: two tasks on one repo
- **GIVEN** repo api with `worktrees: 2` and the ready tasks 0001, 0002, 0003 on api
- **WHEN** `tasks.py next` runs
- **THEN** `parallel` is `["0001", "0002"]` and `held` is `{"0003": "git root api full (2 worktrees: 0001 picked,
  0002 picked)"}`; with 0001 `in_progress` the reason reads `0001 in progress, 0002 picked`

#### Scenario: parts share the cap
- **GIVEN** parts web and api of git root `mono`, both `worktrees: 2`, and the ready tasks 0001 (web), 0002 (api),
  0003 (web)
- **WHEN** `tasks.py next` runs
- **THEN** `parallel` is `["0001", "0002"]` and 0003 is held `git root mono full (2 worktrees: 0001 picked, 0002
  picked)`

#### Scenario: one task per part
- **GIVEN** parts web and api of git root `mono`, both `worktrees: 3`, and the ready tasks 0001 (web), 0002 (api),
  0003 (web)
- **WHEN** `tasks.py next` runs
- **THEN** `parallel` is `["0001", "0002"]` and `held` is `{"0003": "shares part web with 0001"}`; with 0001
  `in_progress`, `parallel` is `["0002"]` and 0003 is held `part web busy (0001 in progress)`

#### Scenario: a blocked task holds its part
- **GIVEN** the same parts, 0001 `blocked` on web recording `worktree: {"mono": "worktrees/mono-1"}` and 0002 ready
  on web
- **WHEN** `tasks.py next` runs
- **THEN** 0002 is held `part web busy (0001 blocked)`; without the record, or with 0001 `done`, 0002 is in `parallel`

#### Scenario: a blocked task holds its slot
- **GIVEN** repo api with `worktrees: 2`, 0001 `blocked` recording `worktree: {"api": "worktrees/api-1"}`, 0002
  `in_progress` on api and 0003 ready on api
- **WHEN** `tasks.py next` runs
- **THEN** 0003 is held `git root api full (2 worktrees: 0002 in progress, 0001 blocked (holds worktrees/api-1))`; the
  same for a done or abandoned 0001 that still records the slot while its dir exists, and without the record (or a
  done or abandoned 0001 whose slot dir was deleted) 0003 is in `parallel`

#### Scenario: a picked task with a slot counts once
- **GIVEN** repo api with `worktrees: 2`, 0001 `planned` (back from `in_progress`) recording
  `worktree: {"api": "worktrees/api-1"}`, and 0002, 0003 ready on api
- **WHEN** `tasks.py next` runs
- **THEN** `parallel` is `["0001", "0002"]` and 0003 is held `git root api full (2 worktrees: 0001 picked, 0002
  picked)`

#### Scenario: another owner's slots never count
- **GIVEN** a team project, repo web with `worktrees: 2`, A's 0001 `in_progress` recording
  `worktree: {"svc-web": "worktrees/svc-web-1"}` and A's 0002 `blocked` recording `worktrees/svc-web-2`, both owned by
  `a@x`, and 0003 ready on web
- **WHEN** B runs `tasks.py next`
- **THEN** 0003 is next; on A's machine it is held `git root svc-web full (2 worktrees: 0001 in progress, 0002
  blocked (holds worktrees/svc-web-2))`

#### Scenario: a repo without the key
- **GIVEN** the same three tasks on a repo api without `worktrees`
- **WHEN** `tasks.py next` runs
- **THEN** `parallel` is `["0001"]` and the others are held `shares repo api with 0001`

### Requirement: A task on a worktree root gets its own slot
`tasks.py worktree add <id>` SHALL give each git root of the task with `repos[].worktrees: N` the lowest slot
`worktrees/<root dir name>-<k>` (k <= N) that no unfinished task records and no dir occupies (after `git worktree
prune`), create the task branch there with `--no-track` from its start point (the recorded `start_point`, else
the base; or check out the existing branch) and record
`worktree: {<root>: <slot>}` in task.json; a root already recorded with its slot dir present is kept. It SHALL refuse
a task not in progress, a task with no such root, a full root (naming each slot's holder: a task; a done or
abandoned task that still records it, `task <id> (<status>) still records it (tasks.py worktree remove <id>)`; or a dir
no task records) and a branch checked out in another checkout, writing nothing for that root. `tasks.py worktree remove
<id>` SHALL run `git worktree remove` without force for each recorded slot, refuse a dirty slot (modified or
untracked files; its record stays), prune a slot dir deleted by hand, keep the branch and drop `worktree` when no
slot is left. It SHALL never remove a slot whose dir is not checked out on the task's own branch (a slot deleted by
hand and handed to another task): it lists it under `skipped` with the reason and drops the stale record (close: the
same, as `worktree_skipped`). `gate.work_path` SHALL resolve a repo to its slot plus its part prefix, else to the repo path. `new`
and `show` SHALL print `worktree_dirs` (the `branch_dirs` on such roots) when the task has any; the new-task skill
calls `worktree add` for them and `git checkout -b` for the other `branch_dirs`, and a parallel set may share a
repo when `next` lists it under `parallel`. `tasks.py update` SHALL refuse a `--repos` or `--branch` change that would
leave a recorded slot behind (its root no longer a worktree dir of the task, or another branch), naming
`tasks.py worktree remove <id>`, and write nothing. With the `team` key (ADR 0031) slot choice SHALL read only the
records of tasks owned by the current developer or by nobody: another owner's slot is a dir on their machine.
Refs: ADR 0029 · task #0210 · task #0213 · task #0237 · task #0271 · task #0292

#### Scenario: first slot
- **GIVEN** repo `web` with `worktrees: 2` and task 0001 on web `in_progress`
- **WHEN** `tasks.py worktree add 1` runs
- **THEN** `worktrees/web-1` is on `feature/0001-t` at main's commit, the main checkout stays on main, and task.json
  records `worktree: {"web": "worktrees/web-1"}`

#### Scenario: stale dir skipped
- **GIVEN** `worktrees/web-1` exists and no task records it
- **WHEN** a task runs `worktree add`
- **THEN** it gets `worktrees/web-2`; with web-2 held by task 0001, a second task fails naming `worktrees/web-1: dir
  exists, no task records it` and `worktrees/web-2: task 0001`

#### Scenario: a finished task still holds its slot
- **GIVEN** `worktrees/web-1` recorded by task 0001, now `abandoned`, and `worktrees/web-2` held by task 0002
- **WHEN** task 0003 runs `worktree add`
- **THEN** it exits 1 naming `worktrees/web-1: task 0001 (abandoned) still records it (tasks.py worktree remove 0001)`

#### Scenario: other owners' slots never count at add
- **GIVEN** a team project, repo web with `worktrees: 2`, and A's tasks recording `worktrees/web-1` and
  `worktrees/web-2`
- **WHEN** B runs `worktree add` for its own in-progress task on web
- **THEN** B gets `worktrees/web-1`

#### Scenario: dirty remove refused
- **GIVEN** an untracked file `x` in the task's slot
- **WHEN** `tasks.py worktree remove 1` runs
- **THEN** it exits 1 and the slot, the record and the branch stay; after deleting `x` the slot is gone, the branch
  stays and task.json has no `worktree`

#### Scenario: a reused slot is not removed
- **GIVEN** abandoned task 0001 still recording `worktrees/web-1`, whose dir was deleted by hand, and task 0002 given
  `worktrees/web-1` by `worktree add`
- **WHEN** `tasks.py worktree remove 1` runs
- **THEN** it exits 0 with `removed: []` and `skipped: [{"root": "web", "slot": "worktrees/web-1", "reason":
  "checked out on feature/0002-beta, not this task's branch"}]`, 0001 has no `worktree`, and 0002's slot and record stay

#### Scenario: part prefix
- **GIVEN** parts `mono/web` and `mono/api` with `worktrees: 2` and a task whose slot is `worktrees/mono-1`
- **THEN** `work_path(..., "web")` is `worktrees/mono-1/web`; a repo without the key gives its repo path

#### Scenario: update would orphan the slot
- **GIVEN** task 0001 on web (`worktrees: 2`, slot `worktrees/web-1`) and api
- **WHEN** `tasks.py update 1 --repos api` or `--branch feature/other` runs
- **THEN** it exits 1 naming `tasks.py worktree remove 0001`, and task.json is unchanged

#### Scenario: stale metadata pruned by fresh-main
- **GIVEN** slot `worktrees/web-2` deleted by hand and a dirty `worktrees/web-1`
- **WHEN** `angon-get-fresh-main.sh` runs
- **THEN** `git worktree list` no longer shows web-2, web-1 and its change stay, and the main checkout is updated

### Requirement: A task stacks on an unmerged dependency
Stacking is opt-in (task #0287). `tasks.py update <id> --status in_progress` and `tasks.py new` (status in_progress)
SHALL find, for each branch root of the task, a `done` dependency on the same root whose branch is not merged: not
an ancestor (`git merge-base --is-ancestor`) of the local base nor of `origin/<base>`. They SHALL record it in
task.json as `start_point: {<git root>: <ref>}` only when `conventions.stacked_tasks` is true, when `--stack` is
given (stack this task once), or when the task branch already exists on that root (a resumed task keeps its start
point). Otherwise nothing is recorded, the task starts from the base, and the output SHALL carry
`unmerged_dependency: {<git root>: {"task": <dependency id>, "ref": <ref>}}`; the new-task skill then tells the user
and asks, before creating any branch or slot: wait for the merge (the task goes back to planned), or stack it
(`tasks.py update <id> --status in_progress --stack`). `--stack` without `--status in_progress` SHALL exit 1
(`--stack needs --status in_progress`); with `conventions.stacked_tasks` true it changes nothing. A
`conventions.stacked_tasks` that is not a bool SHALL exit 1 with the message render gives for it (task #0298). The
ref is the local branch, else `origin/<branch>` (no fetch); a branch on neither counts as merged. Unfinished and
abandoned dependencies and dependencies on other roots are ignored. Of several unmerged dependencies the one that
contains the others wins; diverging ones are refused (exit 1, naming each, "one parent only"), and nothing is written.
A root where the task branch already exists keeps its recorded start point. Without a stacked root there is no
`start_point` (the base). Diverging dependencies are refused in both modes. `tasks.py worktree add` creates the branch from it with `--no-track`; the new-task skill
runs `git checkout --no-track -b <branch> <start>` (`branch_dirs`) for the other roots (so a branch started from
`origin/<parent>` never gets the parent as its upstream) and, after telling the user, opens the child's PR against it (the
start point, not the base; once the parent is merged the child's PR is retargeted to the base by hand). Limits: a
dependency squash-merged into the base is not an ancestor, so it counts as unmerged while its branch exists; a merge
done only on the remote counts after the next fetch (`angon-get-fresh-main.sh`), so fresh-main runs before a dependent
task starts.
Refs: ADR 0029 decision 11 · task #0200, task #0214, task #0237, task #0287, task #0298

#### Scenario: done but unmerged dependency
- **GIVEN** `conventions.stacked_tasks: true`, task 0001 on api `done` with `feature/0001-a` one commit ahead of
  main, and task 0002 depending on it
- **WHEN** `tasks.py update 2 --status in_progress` runs
- **THEN** task.json of 0002 has `start_point: {"api": "feature/0001-a"}`; after merging 0001 into main (or into
  `origin/main`) it has none

#### Scenario: diverging dependencies refused
- **GIVEN** 0001 and 0002 `done`, both unmerged, neither containing the other, and 0003 depending on both
- **WHEN** 0003 is started
- **THEN** it exits 1 naming both branches and "one parent only", and 0003 stays planned; when 0002 was built on
  0001 instead, 0003 records `feature/0002-b`

#### Scenario: by default the unmerged dependency is reported, not recorded
- **GIVEN** no `conventions.stacked_tasks`, task 0001 on api `done` with `feature/0001-a` unmerged, 0002 depending on it
- **WHEN** `tasks.py update 2 --status in_progress` runs
- **THEN** the output has `unmerged_dependency: {"api": {"task": "0001", "ref": "feature/0001-a"}}` and
  `branch_dirs: {"api": "main"}`, and task.json of 0002 has no `start_point`

#### Scenario: stack once
- **GIVEN** the same, after the user chose to stack
- **WHEN** `tasks.py update 2 --status in_progress --stack` runs (or `tasks.py new ... --depends-on 1 --stack`)
- **THEN** task.json has `start_point: {"api": "feature/0001-a"}`, `branch_dirs` gives that branch, and the output
  has no `unmerged_dependency`

#### Scenario: a resumed stacked task keeps its start point
- **GIVEN** 0002 stacked with `--stack`, its branch created, then set to blocked
- **WHEN** `tasks.py update 2 --status in_progress` runs without `--stack`
- **THEN** `start_point` stays `{"api": "feature/0001-a"}`

#### Scenario: a non-bool stacked_tasks is refused
- **GIVEN** the installed config has `conventions.stacked_tasks: "yes"` (edited by hand)
- **WHEN** `tasks.py update 2 --status in_progress` runs
- **THEN** it exits 1 with `conventions.stacked_tasks must be true or false ...` and 0002 stays planned

#### Scenario: worktree slot from the start point
- **GIVEN** repo `web` with `worktrees: 2`, 0001 on web done and unmerged, 0002 depending on it and in progress
- **WHEN** `tasks.py worktree add 2` runs
- **THEN** the slot's HEAD is the commit of `feature/0001-a` and the output's `start` is that branch

#### Scenario: start from origin has no upstream
- **GIVEN** the dependency's branch only as `origin/feature/0001-a` (remote `origin`), and the child in progress on web
- **WHEN** `tasks.py worktree add 2` runs
- **THEN** the slot starts from `origin/feature/0001-a` and `branch.<child branch>.merge` is not set

### Requirement: Provider and consumer tasks pair only on a frozen contract
With a `contracts` registry, two tasks (ready or `in_progress`) conflict on a contract when one
touches its provider repo and the other a consumer repo. They SHALL run together only when both hold the same
`contract_ref.<id>` and it is `"base"` or a `done` task whose `contract.<id>` holds a hash; a missing ref counts
as `"base"`, except for a task that holds `contract.<id>` (it changes the contract and never pairs on base). Two
consumers never conflict, and one task spanning provider and consumer is one lane. A held task's
reason is `contract <id>[, <id>] with <task> (no shared frozen ref)`. Without the `contracts` key nothing is
checked. An invalid registry makes `next` fail with `contracts: the registry is invalid`.
Refs: ADR 0013 · ADR 0016 · task #0083 · task #0103

#### Scenario: no done contract task
- **GIVEN** the shop registry (`items`: api provides, web consumes), contract task 0010 on api `in_progress`
  with `contract.items` unset, and ready tasks 0001 (worker), 0003 (api) and 0004 (web)
- **WHEN** `tasks.py next` runs
- **THEN** `parallel` is `["0001"]` and `held` is `{"0003": "repo api busy (0010 in progress)",
  "0004": "contract items with 0010 (no shared frozen ref)"}`

#### Scenario: both tasks on the frozen copy
- **GIVEN** 0010 is `done` with a hash in `contract.items`, and ready tasks 0001 (api) and 0002 (web) both have
  `contract_ref.items` = `"0010"` (or both `"base"`)
- **WHEN** `tasks.py next` runs
- **THEN** `parallel` is `["0001", "0002"]`; with refs `"0010"` and `"base"`, or `"0010"` and a missing ref, 0002 is
  held

#### Scenario: ordinary api and web tasks pair
- **GIVEN** the shop registry and ready tasks 0001 (api) and 0002 (web), neither with `contract_ref` nor `contract`
- **WHEN** `tasks.py next` runs
- **THEN** `parallel` is `["0001", "0002"]` and `held` is empty

#### Scenario: no shared contract
- **GIVEN** the shop registry and ready tasks on api and on worker
- **WHEN** `tasks.py next` runs
- **THEN** both are in `parallel`

### Requirement: PR state from a command
`tasks.py pr-state <id>` SHALL print, as plain text with a dated header, for each task repo (monorepo parts of one git
root once, labeled `<root> (<parts>)`, ADR 0026) its current branch, read in the task's worktree slot when it has one
(ADR 0029), against the task branch, clean or the number of uncommitted changes, ahead/behind its upstream (local refs, no fetch), and the
task branch's pull request from `gh pr view` (number, state OPEN/MERGED/CLOSED, base, URL, CI `pass`/`fail`/`pending`
with counts or `none`), plus `retarget to <base>: gh pr edit <n> --base <base>` for an open PR whose base is neither
the base branch nor an open PR's head. For a stacked root (`start_point`, `origin/` dropped) with no PR yet, it SHALL ask
`gh pr view <parent>` once and, when the parent's PR is MERGED, add `; parent <parent> (PR #<m>) is merged: open the PR
with --base <base>` to the PR line. It
SHALL exit 0 when `gh` is missing, offline or finds no PR, saying so in the PR line. The handoff pastes this output
instead of recalling PR, CI or branch state.
Refs: task #0108 · task #0170 · task #0213 · task #0237

#### Scenario: open PR with green CI
- **GIVEN** task 0001 on repo `r1`, branch `feature/0001-x` checked out, clean, one commit ahead of its upstream `main`,
  and an open PR #83 on `main` with two passed checks
- **WHEN** `tasks.py pr-state 1` runs
- **THEN** it prints `r1: feature/0001-x (task branch), clean, upstream main ahead 1 behind 0` and
  `  PR #83 OPEN base main https://… — CI pass 2/2`

#### Scenario: task in a worktree slot
- **GIVEN** task 0001 on repo web in slot `worktrees/web-1`, the main checkout on `main`
- **WHEN** `tasks.py pr-state 1` runs
- **THEN** the branch line reads `web: feature/0001-t (task branch), clean, ...` and `gh pr view` runs in the slot

#### Scenario: no gh
- **GIVEN** `gh` is not installed
- **WHEN** `tasks.py pr-state 1` runs
- **THEN** the PR line is `  PR: gh not available` and the exit code is 0

#### Scenario: parent of a stacked PR merged
- **GIVEN** the task's open PR has base `feature/0099-y` and no open PR has that head
- **WHEN** `tasks.py pr-state 1` runs
- **THEN** the PR line ends with `— retarget to main: gh pr edit 83 --base main`

#### Scenario: stacked child without a PR, parent merged
- **GIVEN** task 0001 with `start_point: {"r1": "origin/feature/0099-y"}`, no PR for its branch, and PR #99 of
  `feature/0099-y` MERGED
- **WHEN** `tasks.py pr-state 1` runs
- **THEN** the PR line is `  PR: none for feature/0001-x; parent feature/0099-y (PR #99) is merged: open the PR with
  --base main`; with the parent's PR still OPEN it is `  PR: none for feature/0001-x`

### Requirement: Model per task
A task MAY carry a `model` in `task.json`: one of the Agent tool's model aliases `sonnet`, `opus`, `haiku`, set with
`tasks.py new --model`, the `new-batch` task key `model` or `tasks.py update --model` (`--model ""` removes it), absent
unless set and shown by `tasks.py show`. Any other value SHALL be refused before anything is written. The
`angon-new-task` skill SHALL pass it as the Agent tool's `model` parameter when it briefs the task's specialist;
`angon-plan-tasks` may set it per task.
Refs: task #0109 (review Y13)

#### Scenario: set, shown, removed
- **GIVEN** a task created with `tasks.py new --slug hard --model opus`
- **WHEN** `tasks.py show` runs, then `tasks.py update <id> --model ""`
- **THEN** `show` prints `"model": "opus"` and after the update `task.json` has no `model`

#### Scenario: unknown model
- **GIVEN** a batch plan whose second task has `"model": "fable"`
- **WHEN** `tasks.py new-batch` runs
- **THEN** it exits 1 with `tasks[1]: model must be one of ('sonnet', 'opus', 'haiku')` and creates no task

### Requirement: PR and CI state in skills come from pr-state
`angon-next` (in-progress tasks with a branch) and the final report of `angon-new-task` SHALL take branch, PR and CI
state from the output of `tasks.py pr-state <id>`, never from memory.
Refs: task #0109

#### Scenario: resume
- **GIVEN** an in-progress task with a branch and an open PR
- **WHEN** the user asks "where are we?"
- **THEN** `angon-next` runs `tasks.py pr-state <id>` and shows its output

### Requirement: Ticket ids: external prefix, child suffix
A task created with `tasks.py new --ticket <number>` SHALL take the ticket number as its id (dir `<id>_slug`,
`external_ref` = the number, source `tracker`); the ticket SHALL be digits only (no project key). A task created
under a ticket task or one of its descendants (`--parent`, or `new-batch` `parent_id`) SHALL get `<ticket>-N`, N one
above the highest child id of that ticket, and the ticket as `external_ref`; its branch derives as
`{type}/<ticket>-N-slug`. Tasks under local tasks SHALL keep local numbers, and local numbering SHALL ignore ticket
ids and skip an id a ticket already holds. Ids have one canonical form (root zero-padded to 4 digits: ticket 42 is
`0042`); a ticket whose id is already a task id or a local reservation SHALL be refused before anything is written.
Ids SHALL sort numerically per part in the map, the status page, `next`, the roadmap and the HUD. A local task whose numeric `external_ref` equals its own id SHALL count as a ticket
task; children of a local task that is given a ticket later SHALL keep local numbers and no `external_ref`. A
`new-batch` child under a ticket task with another `external_ref` SHALL fail validation before anything is created.
With the `team` key (ADR 0031) these ids SHALL be allocated inside the create transaction (requirement "ids are unique
across machines").
Refs: ADR 0024, ADR 0031, tasks #0156, #0162, #0261

#### Scenario: ticket task
- **GIVEN** an empty `tasks/`
- **WHEN** `tasks.py new --ticket 3241 --slug x --type feature --repos api` runs
- **THEN** `tasks/3241_x` exists with id `3241`, `external_ref` `"3241"` and branch `feature/3241-x`

#### Scenario: children of a ticket task
- **GIVEN** ticket task `3241`
- **WHEN** two tasks are created with `--parent 3241`, then one with `--parent 3241-1`
- **THEN** their ids are `3241-1`, `3241-2`, `3241-3`, the first branch is `feature/3241-1-<slug>` and all carry
  `external_ref` `"3241"`

#### Scenario: ticket ids do not move local numbering
- **GIVEN** local task `0001`, ticket task `3241` and its child `3241-1`
- **WHEN** a task is created without `--ticket`
- **THEN** its id is `0002`

#### Scenario: duplicate or malformed ticket
- **GIVEN** local task `0042`
- **WHEN** `tasks.py new --ticket 42` or `tasks.py new --ticket JB-42` runs
- **THEN** it exits 1 with a `tasks: error:` line and no task dir is created

#### Scenario: ids in a team project
- **GIVEN** machines A and B joined to one team remote, both at task 0001
- **WHEN** A and B each run `tasks.py new` from that state and A publishes first
- **THEN** the remote has A's task as 0002 and B's as 0003; B keeps no dir or `tasks/.ids` reservation of its own 0002,
  and no id is changed after it is published

#### Scenario: past 9999
- **GIVEN** local task `9999`
- **WHEN** a local task is created
- **THEN** its id is `10000`, and `next`, the roadmap and `tasks_map.json` list `9999` before `10000`

#### Scenario: existing tasks unchanged
- **GIVEN** a copy of `tests/golden/tasks_project`
- **WHEN** a ticket task and its child are added and `build-map` runs
- **THEN** the map entries and status page lines of the existing tasks are unchanged, and the behavior golden
  `tests/golden/tasks_cli.json` passes without being re-recorded

### Requirement: Task intake from a description, a ticket number or a folder
`angon-new-task` SHALL take an ad-hoc task from pasted text, a ticket number or a folder the user filled by hand. A
ticket number SHALL become `tasks.py new --ticket <number>`; its content SHALL be fetched only through the user's own
integration in the session (e.g. a tracker MCP tool), otherwise the skill SHALL ask the user to paste the description
and never invent it. `tasks.py new --materials <folder>` SHALL move the folder into `tasks/<id>/materials/`, add
`- materials/ (moved from <absolute path>)` to the memo's Context and default the source to `materials`. A folder that
does not exist, lies inside a configured repo or `tasks/`, holds the project_dir or is a direct child of it (`.claude`, `notes`, a repo dir) SHALL be refused (exit 1) before
anything is written.
Refs: task #0158

#### Scenario: hand-filled folder
- **GIVEN** a folder `inbox/bug-report` with `description.md` and `shots/a.png`
- **WHEN** `tasks.py new --slug x --materials inbox/bug-report` runs
- **THEN** `inbox/bug-report` is gone, `tasks/0001_x/materials/` holds both files and the memo's Context names the
  original path

#### Scenario: folder inside a repo
- **GIVEN** a configured repo `svc-api` with a folder `svc-api/notes`
- **WHEN** `tasks.py new --slug x --materials svc-api/notes` runs
- **THEN** it exits 1 with a `--materials` error, no task dir is created and `svc-api/notes` stays

#### Scenario: ticket number without an integration
- **GIVEN** no tracker integration in the session
- **WHEN** the user starts a task from ticket 3241
- **THEN** the skill asks the user to paste the description and creates the task with `--ticket 3241`

### Requirement: An empty queue says the backlog is done
`tasks.py next` SHALL add `"message": "backlog done, waiting for new tasks"` when nothing is ready, waiting, to plan
(`needs_planning`) or to replan and no work task is `in_progress` or `blocked`; ideas do not count. With no task at
all it SHALL say instead `no tasks yet: plan the project with /angon-plan-tasks --roadmap <description>, or start one
piece of work with /angon-new-task`. `angon-next` and `angon-new-task next` SHALL relay it in one line.
Refs: task #0158 · task #0187

#### Scenario: only ideas left
- **GIVEN** a project whose only open task is an `idea`
- **WHEN** `tasks.py next` runs
- **THEN** its output has `message` "backlog done, waiting for new tasks"; after a `planned` task is added it has none

#### Scenario: no tasks yet
- **GIVEN** a project with no task
- **WHEN** `tasks.py next` runs
- **THEN** its `message` starts with "no tasks yet" and names `/angon-plan-tasks --roadmap`

### Requirement: sync runs through one adapter
Every sync of the team repo (ADR 0031) SHALL go through the backend interface (`pull`, `publish` as compare-and-swap,
`claim`), run under `task_lock`, and make one commit per publish named `sync: <owner>@<host> <what>`. A transaction
SHALL pull, run its operation on the fresh state and publish; a rejected publish (a non-fast-forward push, or a remote
that lost the ref lock to a concurrent push: `cannot lock ref`) SHALL pull and re-run the operation, at most 3 rounds,
then fail with exit 1 and leave the operation unapplied; any other refusal of the remote SHALL fail loudly. A conflict
with the remote SHALL be resolved by the rules of "sync loses no data" and listed under `conflicts` in the sync output. Without the `team` key
`tasks.py sync` SHALL exit 1.
Refs: ADR 0031 · tasks #0259, #0263, #0283

#### Scenario: publish
- **GIVEN** machines A and B joined to one team remote
- **WHEN** A writes `notes/a.md` and runs `tasks.py sync`
- **THEN** the remote has one commit `sync: a@<host> sync` with the file and no machine-local file, and B has the file
  after its `tasks.py sync`

#### Scenario: rejected publish re-runs the operation
- **GIVEN** B publishes while A's transaction runs
- **WHEN** A's push is rejected (non-fast-forward or `cannot lock ref`; any other remote refusal fails loudly)
- **THEN** A pulls, re-runs the operation once more and publishes both changes; when the remote moves 3 times, A fails
  loudly and its operation is not applied

#### Scenario: offline sync is reported
- **GIVEN** an unreachable team remote and a local change on A
- **WHEN** A runs `tasks.py sync`
- **THEN** it exits 3 with `offline: true` and the number of unpublished commits, the change stays committed locally,
  and the next sync with the remote reachable publishes it

### Requirement: sync points
With the `team` key, every pull SHALL rebuild the derived files (`tasks_map.json`, the status page, `ROADMAP.html`),
which never reach the remote. `close` SHALL publish after the local close; offline the close stands and its output
has `published: false` and the number of unpublished commits, which the next sync publishes. `next` SHALL pull first;
a failed pull is not fatal and adds `stale_since` (the last successful sync) and `sync_error`. Session start pulls and
publishes (session-status.md, "Team lines"); the handoff skill runs `tasks.py sync`. Without `team`, close and next
are unchanged.
Refs: ADR 0031 · task #0265 · `tests/test_team_sync_points.py`

#### Scenario: derived files rebuilt, never published (T14)
- **GIVEN** A created task 0001 and synced
- **WHEN** a session starts on B
- **THEN** B's `tasks/tasks_map.json` and status page list 0001, and the remote holds neither file nor `ROADMAP.html`

#### Scenario: close offline (T16)
- **GIVEN** A's task 0001 in progress and an unreachable remote
- **WHEN** A runs `tasks.py close 0001`
- **THEN** it exits 0, 0001 is done locally, the output has `published: false`, the session status shows it
  unpublished, and the next sync with the remote reachable publishes `status: done`

#### Scenario: next offline
- **GIVEN** an unreachable remote
- **WHEN** `tasks.py next` runs
- **THEN** it exits 0 with the queue, `stale_since` and `sync_error`

### Requirement: a claim forces a sync
With the `team` key (ADR 0031), starting a task (`tasks.py update <id> --status in_progress`, `tasks.py claim <id>`)
SHALL be a transaction: pull, check that the task has no owner or is owned by the current developer, set `owner`,
the status and the planned ancestors, publish; the task is resolved after the pull, so a task created on another
machine and not pulled yet can be claimed. A claim that loses a race or finds another owner SHALL exit 1 with
`claimed by <owner>`, keep the developer's local changes to that task dir under `<task dir>/.conflicts/<UTC>-<host>/`
and restore the dir to the remote's version. A claim with an unreachable remote SHALL exit 1 and change nothing.
Refs: ADR 0031 · task #0260 · task #0271

#### Scenario: claim race
- **GIVEN** machines A and B joined to one team remote, planned task 0001 on both, and a local memo edit of 0001 on B
- **WHEN** A and B start 0001 at the same time and A publishes first
- **THEN** the remote has one claim, owner `a@x`; B exits 1 with `claimed by a`, its memo edit is under
  `tasks/0001_x/.conflicts/`, and its task dir equals the remote's

#### Scenario: claim offline
- **GIVEN** an unreachable team remote
- **WHEN** B runs `tasks.py update 0001 --status in_progress`
- **THEN** it exits 1 and task 0001 and the remote are unchanged

#### Scenario: claim of a task not pulled yet
- **GIVEN** task 0001 created and claimed on A, not yet pulled on B
- **WHEN** B runs `tasks.py claim 0001 --take-over --reason "a is away"`
- **THEN** the claim pulls 0001 and the remote's owner is `b@x`

### Requirement: drive backend claim is best effort
With `team.backend` `drive` (ADR 0031, task #0267) the team path SHALL be a link to a folder kept in sync by a
sync client (OneDrive, Google Drive, Dropbox); `tasks.py` never syncs it, so pull and publish do nothing and the claim
is not atomic across machines. A claim SHALL create `<task dir>/claim.lock` exclusively (owner, host, UTC time), wait
a settle window, re-read it with the client's conflict copies (`claim*.lock`) and hold for the earliest lock: another
owner's lock found before or after the window exits 1 with `claimed by <owner>` and removes the claimant's own lock; a
claim whose operation fails removes its lock. The owner's own lock is reused without waiting; `release` removes the
lock; `--take-over` replaces it. Claims that the client does not bring together within the window both succeed;
the conflict copies they leave are resolved by the next sync point (task #0268). The owner id is the global `git config user.email`.
`tasks.py team init` and `team join` exit 1 for a drive. The session status line names the drive folder.
Refs: ADR 0031 · task #0267 · `tests/test_team_drive.py`

#### Scenario: lost claim inside the settle window
- **GIVEN** machines A and B on one drive folder, planned task 0001, and B's claim lock not yet synced
- **WHEN** A claims 0001 and the client syncs during A's settle window
- **THEN** A exits 1 with `claimed by b`, A's lock is removed, and 0001 is owned by `b@x`

#### Scenario: synced lock refuses at once
- **GIVEN** A's claim of 0001 synced to B
- **WHEN** B claims 0001
- **THEN** it exits 1 with `claimed by a` without waiting

#### Scenario: release frees the lock
- **GIVEN** 0001 claimed by A
- **WHEN** A runs `tasks.py release 0001` and the client syncs
- **THEN** B's claim of 0001 succeeds


### Requirement: drive conflict copies are resolved by the sync rules
With `team.backend` `drive` (ADR 0031, task #0268) every sync point and `tasks.py sync --repair` SHALL scan the task
dirs and `notes/` for the sync client's conflict copies (`x (1).ext`, `x (… conflicted copy …).ext`) of a file that
exists next to them (so a user's own `x (1).ext` next to `x.ext` is treated as a copy too; OneDrive's
`x-<HOST>.ext` is not matched, so `report-2.md` next to `report.md` is not a copy), skipping the machine-local paths, and treat each copy as the other side of a
conflict: a `task.json` copy is merged into `task.json` by the field rules (C3); a copy of any other file is moved to
`<dir>/.conflicts/<UTC>-<host>/` under the original name (C4); of several claim locks (`claim*.lock`) the earliest
is kept as `claim.lock`, the others are moved to `.conflicts/` and the task's `owner` becomes the earliest lock's (C1).
Each case SHALL set `conflict: true` on its task (for `notes/` the flag is `notes/.conflicts/`), add a line to
`tasks/conflicts.log` and be listed in the sync's `conflicts`. Two task dirs with one local id SHALL keep the one
created first (then by dir name) and renumber the other to the next free local id, flagged and logged; references
to that id keep meaning the kept task, so every task whose `parent` or `depends_on` names it SHALL be flagged (not
rewritten) and listed in the log line. A ticket-scheme duplicate and an `in_progress` or `blocked` duplicate are
flagged, not renumbered. A second scan changes nothing.
Refs: ADR 0031 · tasks #0268, #0275 · `tests/test_team_drive_scan.py`

#### Scenario: a task.json copy is merged (C3)
- **GIVEN** task 0001 changed on A and on B before the client synced, leaving a copy of its task.json
- **WHEN** A syncs
- **THEN** task.json holds both `touched` paths, one title, `conflict: true`, the other title is in
  `tasks/conflicts.log` and the copy is under `tasks/0001_x/.conflicts/`

#### Scenario: a memo copy is set aside (C4)
- **GIVEN** a copy of `tasks/0001_x/memo.md` left by the client
- **WHEN** A syncs
- **THEN** the memo is unchanged, the copy is `tasks/0001_x/.conflicts/<UTC>-<host>/memo.md`, task 0001 has
  `conflict: true`, and `tasks.py sync --resolve 0001` clears it

#### Scenario: two claim locks after a missed settle window (C1)
- **GIVEN** B and A both claimed 0001 inside their settle windows and the client then synced both locks
- **WHEN** A syncs
- **THEN** one `claim.lock` of `b@x` remains, A's lock is under `.conflicts/`, 0001 is owned by `b@x` and flagged

#### Scenario: duplicate id
- **GIVEN** A and B each created task 0001 (different slugs) before the client synced
- **WHEN** A syncs
- **THEN** the task created first keeps 0001, the other is renumbered to the next free id with `conflict: true`,
  and `tasks/conflicts.log` names both

#### Scenario: the referrers of a renumbered id are flagged
- **GIVEN** B's 0001 (created later than A's) is a milestone with child 0002 (`parent: 0001`) and 0003
  (`depends_on: [0001]`)
- **WHEN** A syncs
- **THEN** B's 0001 is renumbered, 0002 and 0003 keep their references and get `conflict: true`, and the
  `tasks/conflicts.log` line names 0002 and 0003

#### Scenario: an in-progress duplicate is not renumbered
- **GIVEN** B's 0001 (created later than A's) is `in_progress` or `blocked`
- **WHEN** A syncs
- **THEN** both dirs keep id 0001, B's gets `conflict: true` and a `tasks/conflicts.log` line

#### Scenario: ordinary names are not copies
- **GIVEN** `report-2.md`, `design-V2.md` and `plan-FINAL.md` next to `report.md`, `design.md` and `plan.md`
- **WHEN** A syncs
- **THEN** none of them is moved; `x (1).md` next to `x.md` is set aside

#### Scenario: machine-local copies are ignored
- **GIVEN** copies of `tasks/tasks_map.json`, of a file under a task's `tmp/` and under `notes/scratch/`
- **WHEN** A syncs
- **THEN** they are untouched and no task is flagged

### Requirement: owner
With the `team` key, task.json `owner` SHALL be the `git config user.email` of the developer's team clone, shown by its
local part; it SHALL be set only by a claim (or `tasks.py new` in progress), removed by `tasks.py release <id>` (its owner only; an in-progress task
returns to planned; refused for a finished task and while a worktree slot is recorded) and moved by
`tasks.py claim <id> --take-over --reason "..."`, which logs the reason in the task's memo and drops the previous
owner's `worktree`. Without the `team` key no `owner` is written and `claim` and `release` exit 1.
Refs: ADR 0031 · tasks #0260, #0261

#### Scenario: set by the claim
- **GIVEN** a team project and planned task 0001 under a planned milestone
- **WHEN** A runs `tasks.py update 0001 --status in_progress`
- **THEN** the remote's task 0001 has `owner` `a@x` and status in_progress, and the milestone is in_progress with no owner

#### Scenario: release
- **GIVEN** task 0001 owned by A
- **WHEN** B runs `tasks.py release 0001`, then A runs it
- **THEN** B's release exits 1 naming owner `a` and changes nothing; A's removes the owner and sets the task planned
  on the remote, and B can then claim it

#### Scenario: take-over
- **GIVEN** task 0001 owned by A
- **WHEN** B runs `tasks.py claim 0001 --take-over --reason "a is away"`
- **THEN** the owner is `b@x` on the remote and the memo's Progress log names A, B and the reason; without `--reason`
  it exits 1

### Requirement: only the owner writes a task dir
With the `team` key (ADR 0031), a task with an `owner` SHALL be written only by that owner: `tasks.py update`, `test`,
`close`, `worktree add|remove` and `new --insert-before` on another owner's task SHALL exit 1 naming the owner and
`tasks.py claim <id> --take-over`, and change nothing. A claim (also `--take-over` and its memo line), `release` and
`sync --resolve` keep their own checks. File tools, and Bash commands that name the dir with a write marker, are
blocked by `owner_guard.py` (guards.md); a write that bypasses both is kept out of the remote by publish (requirement "sync loses no data"); with `team.backend` `drive` nothing
publishes, so such a write syncs to every machine (a documented limit). Unowned tasks (planned work, ideas,
roadmap, milestone and backlog containers) are written by anyone.
Refs: ADR 0031 · tasks #0262, #0284

#### Scenario: B writes A's task by the library
- **GIVEN** task 0001 owned by `a@x`, synced to B
- **WHEN** B runs `tasks.py update 0001 --title t`, `tasks.py close 0001` or `tasks.py new --slug y --insert-before 0001`
- **THEN** each exits 1 with `owned by a`, and B's team clone and the remote are unchanged

#### Scenario: after a take-over the old owner is refused
- **GIVEN** task 0001 taken over by B
- **WHEN** A runs `tasks.py update 0001 --title t`
- **THEN** it exits 1 with `owned by b`

### Requirement: other developers' work is shown, not held
With the `team` key (ADR 0031), `tasks.py next` SHALL add `also_in_progress`: `[{id, title, owner, repos, touched}]`
(owner: the local part of the e-mail) for every `in_progress` work task owned by another developer, and `overlaps`,
warnings that never hold: `<id> shares repo|part <alias> with <id> (<owner>, in progress)` for a task in `parallel`
on a repo of such a task, and `<mine> and <theirs> (<owner>) both touch <path>` for my `in_progress` task whose
`touched` paths equal or contain (as a directory) one of theirs. Contract conflicts (ADR 0013) still hold against every
owner. A ready task flagged `conflict` SHALL be held `conflict (tasks.py sync --resolve)`. Without the `team` key
neither key is present.
Refs: ADR 0031 · task #0264

#### Scenario: B works on the same repo as A's task
- **GIVEN** task 0001 on api `in_progress` owned by `a@x`, and 0002 ready on api, synced to B
- **WHEN** B runs `tasks.py next`
- **THEN** 0002 is next, `also_in_progress` lists 0001 with owner `a`, and `overlaps` is
  `["0002 shares repo api with 0001 (a, in progress)"]`

#### Scenario: the same touched path
- **GIVEN** 0001 owned by `a@x` and 0002 owned by `b@x`, both `in_progress` and touching `api/src/x.py`, synced
- **WHEN** A and B run `tasks.py next`
- **THEN** A's `overlaps` has `0001 and 0002 (b) both touch api/src/x.py` and B's has
  `0002 and 0001 (a) both touch api/src/x.py`

#### Scenario: a conflict holds the task
- **GIVEN** ready task 0001 with `conflict: true`
- **WHEN** `tasks.py next` runs
- **THEN** `held` is `{"0001": "conflict (tasks.py sync --resolve)"}` until `tasks.py sync --resolve 0001`

### Requirement: ids are unique across machines
With the `team` key (ADR 0031), `tasks.py new` and `tasks.py new-batch` SHALL be a transaction: pull, validate and
allocate ids on the pulled state, create, publish. A publish that loses a race SHALL undo the create, including the
task dirs and `tasks/.ids` reservations it made, and re-run it from the same inputs on the newly pulled state, at most
3 rounds; a published id SHALL never be renumbered. A ticket id another machine published first SHALL be refused as a
duplicate. A `new-batch` SHALL resolve its refs (depends_on, contract_ref, `#N` in its texts) to the ids of its own
published round. `new` with status in_progress SHALL set `owner` to the current developer. A `--materials` folder SHALL
be copied in and removed only once the task is published. A create with an unreachable remote SHALL exit 1 and create
nothing. Task dirs that arrive with a pull SHALL get `scripts/`, `logs/` and `tmp/`.
Refs: ADR 0031 · task #0261

#### Scenario: two creates race
- **GIVEN** machines A and B joined to one team remote, both at task 0001
- **WHEN** A and B run `tasks.py new` at the same time and A publishes first
- **THEN** both tasks are on the remote with distinct ids (0002 for A, 0003 for B) and B has no leftover of its first round

#### Scenario: two batches race
- **GIVEN** machines A and B joined to one team remote
- **WHEN** each runs `tasks.py new-batch` with 5 tasks chained by refs at the same time
- **THEN** the remote has 10 tasks with distinct ids, and every depends_on and `#N` points at a task of its own batch

#### Scenario: create offline
- **GIVEN** an unreachable team remote
- **WHEN** B runs `tasks.py new --slug y`
- **THEN** it exits 1, and no task dir, reservation or commit is created

#### Scenario: a new task in progress is owned
- **GIVEN** a team project
- **WHEN** A runs `tasks.py new --slug y --type feature`
- **THEN** the remote's task has `owner` `a@x`; with `--status planned` it has no owner

### Requirement: sync loses no data
With the `team` key (ADR 0031), a pull SHALL resolve every conflict with the remote without losing a version: task.json
through the `angon-task` merge driver (a field changed on one side takes that side; changed on both: lists are the
union, status the furthest in the lifecycle, `updated` the later, `owner` and any other field the remote's, also for
the owner's own task); any other file changed on both sides, binary files included, keeps the remote's version and
copies the local one byte for byte to `<dir>/.conflicts/<UTC>-<host>/`; a file deleted on one side and changed on the
other keeps the changed one. A failure while resolving SHALL abort the rebase (local commits kept) and fail loudly;
a stopped rebase left by a killed sync SHALL be aborted by the next pull or `sync --repair` only after the
working-tree files changed since are copied to `<dir>/.conflicts/<UTC>-<host>/` and logged; a rebase that does not
run (a write into the clone during the fetch) SHALL fail with `the rebase did not run`, never report a pull. `done` against `abandoned`, a text conflict and a deletion conflict SHALL set
`conflict: true` in the task's task.json (synced); for `notes/` the flag is the presence of `notes/.conflicts/`.
Every decision that drops a value SHALL add a line to `tasks/conflicts.log` (machine-local). `tasks.py sync --resolve
<id|notes>` SHALL clear the flag and remove that `.conflicts/`; `tasks.py sync --repair` SHALL restore the local
state (a stopped rebase, the merge driver registration, task subdirs, conflict markers flagged) and change nothing
when run again. A local change to a task dir another developer owns (by its task.json in the working tree, else the
remote's), uncommitted or in a local commit the remote lacks, SHALL never be published: publish copies the dir's
changed files to `<dir>/.conflicts/<UTC>-<host>/`, restores the dir to the remote's version, lists it in the sync's
`conflicts` and adds a line to `tasks/conflicts.log`.
Refs: ADR 0031 · tasks #0263, #0262, #0274

#### Scenario: task.json changed on both sides (C3)
- **GIVEN** task 0001 owned by `a@x` on two machines of that owner
- **WHEN** both add a different `touched` path, change the title and the status, and sync one after the other
- **THEN** the remote has both paths, the furthest status, the title synced first, the other title in
  `tasks/conflicts.log`, and no `conflict` flag

#### Scenario: done against abandoned (C3)
- **GIVEN** task 0001 on machines A and B
- **WHEN** A closes it as done, B abandons it, and both sync
- **THEN** the remote keeps `done`, task 0001 has `conflict: true`, and the log names `abandoned`

#### Scenario: a text file changed on both sides (C4)
- **GIVEN** the same memo line of task 0001 changed on A and on B
- **WHEN** A syncs, then B syncs
- **THEN** B's sync exits 0, the remote memo is A's, B's memo is under `tasks/0001_x/.conflicts/<UTC>-<host>/`, task
  0001 has `conflict: true` on the remote, and `tasks.py sync --resolve 0001` clears it

#### Scenario: a notes file changed on both sides (C4)
- **GIVEN** the same line of `notes/x.md` changed on A and on B
- **WHEN** A syncs, then B syncs
- **THEN** the remote keeps A's version, B's is under `notes/.conflicts/`, B's session status has
  `Conflicts: notes — tasks.py sync --resolve <id|notes>`, and `tasks.py sync --resolve notes` removes it

#### Scenario: a write into another owner's dir (C5)
- **GIVEN** task 0001 owned by `a@x`, synced to B
- **WHEN** B appends a line to its memo and adds `extra.md` there by a shell command, changes its own task, and syncs
- **THEN** the remote has B's own change but neither the line nor `extra.md`; both are under
  `tasks/0001_x/.conflicts/<UTC>-<host>/` on B, B's task dir equals the remote's, and `tasks/conflicts.log` has a line
  `owned by a: not published`

#### Scenario: deleted on one side, changed on the other (C6)
- **GIVEN** `decisions.md` of task 0001 deleted on A and changed on B
- **WHEN** both sync
- **THEN** the remote has B's `decisions.md` and task 0001 has `conflict: true`

#### Scenario: a binary file changed on both sides
- **GIVEN** `notes/x.bin` (not UTF-8) changed on A and on B
- **WHEN** A syncs, then B syncs
- **THEN** B keeps A's bytes, B's bytes are under `notes/.conflicts/<UTC>-<host>/x.bin`, and no rebase is left
  stopped

#### Scenario: an edit after a killed sync
- **GIVEN** a sync on A killed in a stopped rebase, then a line appended to the memo of task 0001
- **WHEN** A syncs (or runs `tasks.py sync --repair`)
- **THEN** the memo with the line is under `tasks/0001_x/.conflicts/<UTC>-<host>/` and `tasks/conflicts.log` has
  `changed during a stopped rebase`

#### Scenario: a write during the fetch
- **GIVEN** B has a local commit and A has published a change
- **WHEN** a file of B's clone changes while B's pull fetches
- **THEN** the pull fails with `team: the rebase did not run: ...` and no rebase is left stopped

#### Scenario: repair twice
- **GIVEN** a team clone with a stopped rebase, no merge driver registration and a task without `logs/`
- **WHEN** `tasks.py sync --repair` runs twice
- **THEN** the first run fixes all three and lists them; the second lists nothing and makes no commit

### Requirement: team init and join
With the `team` key, `tasks.py team init [--email E]` SHALL move the existing local `tasks/` and `notes/` into the
team repo, link them, set `owner` on the developer's in_progress and blocked tasks and publish them in one commit;
it SHALL refuse, moving nothing, when the remote already holds task dirs or no `user.email` is known.
`tasks.py team join [--email E]` SHALL clone the team repo, link `tasks/` and `notes/` into it, give every task dir
its `scripts/`, `logs/`, `tmp/` and register the task.json merge driver; it SHALL refuse before cloning while the
local `tasks/` holds task dirs, and refuse any other local entry the team repo does not ignore. `--email` sets
`user.email` in the team clone. Offline, init keeps the move and its commit and exits 3; the next sync publishes it.
Without the `team` key both exit 1; a project already in team mode is refused.
Refs: ADR 0031 · task #0266

#### Scenario: init from an existing tasks dir
- **GIVEN** a solo project with task 0001 in progress, 0002 planned, 0003 blocked and `notes/a.md`, then the `team`
  key with an empty remote
- **WHEN** A runs `tasks.py team init --email a@x`
- **THEN** `tasks/` and `notes/` link into `team/`, the remote holds the tasks and `notes/a.md` in one commit
  `sync: a@<host> team init`, 0001 and 0003 have owner `a@x` and 0002 none

#### Scenario: init refused on a remote with tasks
- **GIVEN** a remote that already holds a task dir
- **WHEN** A runs `tasks.py team init`
- **THEN** it exits 1 naming `tasks.py team join`, and the local `tasks/` is unchanged

#### Scenario: init offline
- **GIVEN** a team clone in place and the remote unreachable
- **WHEN** A runs `tasks.py team init --email a@x`
- **THEN** it exits 3 with `unpublished: 1`, the tasks are in `team/`, and the next `tasks.py sync` publishes them

#### Scenario: join refused with local task dirs
- **GIVEN** a project whose local `tasks/` holds task dir 0001
- **WHEN** B runs `tasks.py team join`
- **THEN** it exits 1 naming the task dirs, and no team repo is cloned

#### Scenario: join refused for a private note
- **GIVEN** a project with `notes/private.md`
- **WHEN** B runs `tasks.py team join`
- **THEN** it exits 1 naming `notes/private.md`, which stays in the local `notes/`

#### Scenario: join
- **GIVEN** a team remote whose HEAD names `master` while the trunk is `main`, with task 0002, and a project whose
  `tasks/` holds only `tasks_map.json`
- **WHEN** B runs `tasks.py team join --email b@x`
- **THEN** `team/` is on `main`, `tasks/` links into `team/tasks`, task 0002 has `scripts/`, `logs/` and `tmp/`, the
  merge driver is set, `tasks_map.json` lists 0002, and B can claim 0002
