# tasks

## Purpose
Task bookkeeping in `tasks/` (`modules/tasks/bin/tasks.py`): the dependency and parent graph, the queue
(`next`), what closing a task unlocks (`after_close`) and the status page. This file covers the graph rules
fixed in task #0025; the rest of the capability is documented when a task changes it.

## Requirements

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

### Requirement: No parent cycle
`update --parent` SHALL fail when the task would become its own (indirect) parent.
Refs: task #0025

#### Scenario: grandchild as parent
- **GIVEN** 0003 is a child of 0002, which is a child of 0001
- **WHEN** `tasks.py update 0001 --parent 3` runs
- **THEN** it exits 1 with "parent cycle" and 0001 is unchanged

### Requirement: Ideas do not block a parent
`after_close.parent_complete` SHALL ignore children with status `idea`.
Refs: task #0025

#### Scenario: idea under a milestone
- **GIVEN** milestone 0001 has a planned task 0002 and an idea 0003
- **WHEN** 0002 is set `done`
- **THEN** `after_close.parent_complete` names 0001

### Requirement: Starting a task starts its containers
Setting a task `in_progress` (by `update`, or `new` under a parent) SHALL set its `planned` ancestors to
`in_progress` and list them, nearest first, in `containers_started`. Ancestors in any other status are left
as they are; `idea` and `blocked` ones are listed in `containers_not_started` so the user decides about them.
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
repos) before it creates the first task dir; a plan with any error SHALL create nothing. A dependency SHALL be
an int (an earlier ref) or a 4-digit string (an existing task id).
Refs: task #0026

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

### Requirement: Concurrent writers lose no updates
`tasks.py new`, `new-batch` and `update` SHALL hold an exclusive lock on `tasks/.lock` (POSIX `flock`, freed
when the process ends) while they read and write task files.
Refs: task #0026

#### Scenario: parallel touch
- **GIVEN** task 0001
- **WHEN** 20 processes run `tasks.py update 0001 --touch f<i>.py` at the same time
- **THEN** `touched` of 0001 holds all 20 paths

### Requirement: touch accumulates paths
`tasks.py update --touch` SHALL accept repeated flags and comma-separated values, and append each path to
`touched` once, in the order given.
Refs: task #0027

#### Scenario: repeats and commas
- **GIVEN** task 0001
- **WHEN** `tasks.py update 1 --touch a --touch b,c d` runs
- **THEN** `touched` of 0001 is `a, b, c, d`

### Requirement: cleanup deletes only listed candidates
`tasks.py cleanup --delete <path> ...` SHALL remove exactly the paths that the plain `cleanup` lists, after
validating all of them first; a path that is not a candidate SHALL make it exit 1 and delete nothing. A task's
`tmp/` or `logs/` is removed whole, a `notes/scratch/` file or a top-level stray file alone. `logs/` of a
finished task is a candidate above 5 MB unless it holds `logs/KEEP`. A top-level directory candidate (a repo
cloned but not configured, a data dir, the old `envs/`) is listed with "decide by hand" and SHALL NOT be deleted:
`--delete` naming one exits 1 and deletes nothing.
Decided by: project owner, 2026-11-16, task #0027, task #0050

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
