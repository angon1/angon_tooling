# Changelog

All notable changes to angon_tooling. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow [Semantic Versioning](https://semver.org/). Tags are `vX.Y.Z` (experimental releases
`vX.Y.Z-exp.N`); the `VERSION` file holds the bare version.

## [Unreleased]

### Fixed
- Team sync: a push the remote refuses with `cannot lock ref` (GitHub, two concurrent pushes that both passed the
  fast-forward check) counts as a rejected publish, so the transaction pulls and re-runs instead of failing with the
  raw error; other remote refusals still fail loudly (task #0283).
- Evals: the M12 R4 queue check reads the first JSON object of a chained `tasks.py next; echo ---; ...` output;
  the runner counts a `tasks.py close <id>` with options before `close` (`--project-dir <ws>`); the R6 reply check
  accepts "isn't published" / "has not been published" (task #0285).
- Owner guard: a Bash command that names another owner's task dir (`tasks/<id>_` or the dir name) with a write
  marker (`>`/`>>` into it, `write_text`, `open(..., 'w')`, `sed -i`, `tee`, `cp`, `mv`, `rm`, `touch`, `mkdir`) is
  blocked like Edit/Write; render registers the hook for Bash too. Read-only commands and `tasks.py` pass (task #0284).
- Team sync on git: a binary file changed on both sides is resolved (local bytes copied to `.conflicts/`) instead of
  crashing and leaving a stopped rebase; any failure while resolving aborts the rebase; edits made after a killed
  sync are copied to `.conflicts/` before its rebase is aborted; a rebase that does not run fails loudly instead of
  reporting a pull (task #0274).
- With `team`, `tasks.py worktree add` chooses a slot reading only the records of tasks owned by you or by nobody:
  another developer's slot no longer pushes yours to a higher number, and a root where they hold all N slots no longer
  refuses your add while `next` says startable (task #0271).
- With `team`, `tasks.py claim <id>` (also `--take-over`) resolves the task after its pull: a task created on another
  machine and not pulled yet no longer fails with `task not found` (task #0271).
- Drive backend: the duplicate-id repair no longer renumbers an in-progress or blocked task (it is flagged and logged
  only), and flags every task whose `parent` or `depends_on` names a renumbered id, listing them in the
  `conflicts.log` line; references are not rewritten (task #0275).
- Drive backend: the conflict-copy scanner no longer matches OneDrive's `x-<HOST>.ext`, so `report-2.md`,
  `design-V2.md` or `plan-FINAL.md` next to the plain file are no longer moved to `.conflicts/`; `x (1).ext` next to
  `x.ext` is still taken for a copy (documented). The scanner lists each dir once (task #0275).
- Docs: the drive limits now say that all of `notes/` (scratch, feedback, backups) and task `tmp/` sync to the team,
  that a `task.json` copy merge has no base, and how to point every machine at the drive (the same `~/<name>`
  symlink); the team limits add list-union removals and local wall-clock times (task #0276).

### Changed
- Team sync: a task.json scalar changed on both sides keeps the remote's value (published first) also for your own
  task on two machines; the lost value is logged (ADR 0031, task #0274).
- Example texts and fixtures are neutral: the decision-quote examples of the tasks rule and the `angon-next`
  triggers are English, and the `angon-start` naming example and test fixtures use `acme` (task #0304).

### Added
- Evals: nine M12 Layer B scenarios (`m12_modes_m1..m3`, `m12_r1..r6`) for the work modes and the team layer on
  local bare remotes; machine B is scripted by a one-shot hook on the agent's command (`evals/_trigger.py`),
  and a scenario can carry its supervisor answers as `ORACLE` text (task #0279).
- README "Working as a team" documents the drive backend (config, best-effort claim, conflict-copy scanner, limits);
  ADR 0031 "Deferred" notes the drive backend as delivered; tests for a clean two-machine memo merge and for the
  owner guard on a drive (task #0273).
- Drive backend: every sync point and `tasks.py sync --repair` resolve the sync client's conflict copies
  (`x (1).ext`, `x-<HOST>.ext`, `x (… conflicted copy …).ext`) by the git side's rules: a task.json copy is merged
  field by field, any other copy goes to `<dir>/.conflicts/`, several claim locks keep the earliest and its owner;
  two task dirs with one id keep the one created first and renumber the other. Each case flags the task and is
  logged; copies of machine-local and derived files are ignored (ADR 0031, task #0268).
- `team.backend: "drive"`: the team path links to a folder kept in sync by a sync client (OneDrive, Google Drive,
  Dropbox; `team.remote` is its absolute or `~/` path). tasks.py never syncs it; a claim is best effort: an
  exclusive `<task dir>/claim.lock`, a 15 s settle window and a re-read with the client's conflict copies, the
  earliest lock holds; `release` and `--take-over` handle the lock. The owner id is the global `user.email`;
  `team init`/`join` refuse a drive (manual steps), the setup script adds no clone line, and session status names
  the drive folder (ADR 0031, task #0267).
- `tasks.py team init [--email E]` puts a project into team mode: it moves the local `tasks/` and `notes/` into the
  team repo, links them, sets `owner` on your in-progress and blocked tasks and publishes all of it in one commit;
  refused when the remote already holds tasks or no `user.email` is known; offline it exits 3 and the next sync
  publishes. `tasks.py team join [--email E]` clones the team repo and links `tasks/` and `notes/` into it; refused
  while `tasks/` holds task dirs or anything the team repo does not ignore. The setup script clones the team repo
  with the code repos and its guide names the owner id step; render checks out the trunk of a clone with nothing
  checked out and gives every task dir its `scripts/`, `logs/`, `tmp/`; render's stop for a `tasks/` with content
  names both commands; discover skips the team repo. README "Working as a team" and the Network rows (ADR 0031,
  task #0266).
- With `team`, `tasks.py next` (and `after_close`) hold only for tasks owned by you or by nobody: another developer's
  in-progress task never holds a repo, git root, part or worktree slot (its `worktree` record is not read) and is
  listed in `also_in_progress` (`id`, `title`, `owner`, `repos`, `touched`); `overlaps` warns of a picked task on
  its repo and of intersecting `touched` paths. Contract conflicts still hold across owners, and a task flagged
  `conflict` is held until `tasks.py sync --resolve` (ADR 0031, task #0264).
- With `team`, only a task's owner writes its task dir: `tasks.py update`, `test`, `close`, `worktree add|remove`
  and `new --insert-before` on another developer's task exit 1 (`owned by <owner>`, with the `claim --take-over`
  hint); the new file-tool hook `owner_guard.py` (tasks, registered only with `team`) blocks Edit/Write into such a
  dir; and publish never sends a change to it: the dir is copied to `<dir>/.conflicts/<UTC>-<host>/`, restored to
  the remote's version, logged in `tasks/conflicts.log` and listed under the sync's `conflicts`. Bash writes pass the
  guard (documented limit) but not publish (ADR 0031, task #0262).
- With `team`, sync loses no data: a pull resolves every conflict with the remote. task.json goes through the
  `angon-task` merge driver (render registers it): a field changed on one side takes that side; changed on both,
  lists are the union, status the furthest, `updated` the later, `owner` the remote's, other fields yours when you own
  the task, else the remote's. Any other file changed on both sides keeps the remote's version and copies yours to
  `<dir>/.conflicts/<UTC>-<host>/`; deleted vs changed keeps the changed one. Those and `done` vs `abandoned` set
  task.json `conflict: true` (notes: `notes/.conflicts/`), every dropped value is a line in `tasks/conflicts.log`, and
  `tasks.py sync` lists them under `conflicts`. `tasks.py sync --resolve <id|notes>` clears a flag, `tasks.py sync
  --repair` restores the clone's local state and is idempotent (ADR 0031, task #0263).
- With `team`, `tasks.py new` and `new-batch` are a create transaction: ids are allocated on the freshly pulled
  state, a lost race re-runs the create (nothing renumbered, no leftover dir or reservation), `new` in progress sets
  `owner`, a `--materials` folder is removed only once published; offline they exit 1 and create nothing. A pull gives
  incoming task dirs their `scripts/`, `logs/`, `tmp/` (ADR 0031, task #0261).
- With `team`, starting a task is a claim: `tasks.py update <id> --status in_progress` (or `tasks.py claim <id>`)
  pulls, refuses a task another developer owns (`claimed by <owner>`, your local changes to it kept under
  `.conflicts/`), sets task.json `owner` (the team clone's `git config user.email`) and publishes; offline it exits 1
  and changes nothing. `tasks.py release <id>` (owner only) and `tasks.py claim <id> --take-over --reason ...`
  (logged in the memo). Solo projects write no owner (ADR 0031, task #0260).
- Config key `team: {"backend": "git", "remote": "<url>", "path": "team"}` (opt-in) for the shared task layer of a
  team: validated at config load (backend `git` only, a remote, a relative path; not together with `layout.dirs`
  holding `tasks` or `notes`) and listed in `options.json` (ADR 0031, task #0257).
- With `team`, render clones the team repo into `team/` once (no prompt, 60 s limit; a failed clone stops render
  and leaves nothing), links `tasks/` and `notes/` into it, and writes its `.gitignore` (machine-local files)
  and `.gitattributes` (`tasks/*/task.json merge=angon-task`; the driver comes later). A `tasks/` or `notes/`
  with content stops render, nothing is moved. `team.path` may not collide with a work dir, tooling dir or repo,
  and `team` excludes `layout.tracked` tasks/notes. The git guard blocks agent git in the team repo; cleanup
  and the session status count it as part of the layout. README Network: the clone row (ADR 0031, task #0258).
- Team sync adapter: a backend interface (`pull`, `publish` as compare-and-swap, `claim`) with the git backend, and
  `team.transaction` (pull, run the operation on the fresh state, publish; a rejected push re-runs it, at most 3
  rounds, then fails loudly and applies nothing). `tasks.py sync` commits the team repo's local changes as
  `sync: <owner>@<host> <what>`, rebases them onto the trunk (`main` for an empty remote), pushes and rebuilds the
  derived files; offline it exits 3 and keeps everything committed locally. README Network: the fetch/push row (ADR 0031, task #0259).

## [0.14.2] - 2026-12-05
Patch release of the 0.14 line (branch `release/0.14.x`): fixes from the 0.14.1 field test, backported from main.

### Fixed
- `angon.py upgrade` at a tag the remote moved prints `<tag> (tag moved: <old sha> → <new sha>)` instead of
  `already at <tag>`; same tag and same commit still say `already at` (task #0295).
- `angon.py upgrade` names the CHANGELOG Migration sections from the version the instance was rendered with
  (manifest `tooling_version`), also when the checkout already was at the target; after a moved tag a failed
  render's go-back hint names the old commit (task #0296).
- `tasks.py new --type roadmap|milestone` without `--status` creates the container `planned` instead of
  `in_progress`; other types keep `in_progress`, and an explicit `--status` still wins (task #0297).
- `tasks.py update --status in_progress` and `new` refuse a non-bool `conventions.stacked_tasks` (e.g. a hand-edited
  `"yes"` or `"false"`) with the message render gives, exit 1, instead of treating it as true (task #0298).
- `tasks.py next` and `after_close`: a ready task's `why` names a done dependency whose branch is not merged,
  `dependency 0001 not merged (feature/0001-a)`, as `update --status in_progress` would report it (task #0299).

## [0.14.1] - 2026-12-05
Stable patch line of 0.14 (branch `release/0.14.x`): fixes backported from main, without the experimental team layer.

### Changed
- **Stacked tasks are opt-in now (default changed).** A task whose `done` dependency's branch is not merged yet no
  longer starts from that branch on its own: `tasks.py update <id> --status in_progress` (and `new`) records no
  `start_point`, prints `unmerged_dependency: {<git root>: {task, ref}}`, and the new-task skill asks per task
  whether to wait for the merge or to stack the task once (`--stack`, the old behaviour for that task). To keep
  automatic stacking for every task, set `"conventions": {"stacked_tasks": true}` (ADR 0029 decision 11 amended,
  task #0287).

### Fixed
- `tasks.py worktree remove` (and the slot cleanup of `close`) never removes a slot that is not checked out on the
  task's own branch: an abandoned task whose slot dir was deleted by hand and handed to another task no longer removes
  that task's worktree; the slot is listed under `skipped` (`worktree_skipped` in close) with the reason and the stale
  record is dropped (task #0292).
- `tasks.py next`: a milestone with no tasks yet that waits on another milestone (the normal state right after
  roadmap planning) counts as one waiter in the `unblocks` ranking, so the ready task it waits on comes first
  instead of a lower-id task nothing waits on; containers with open work still pass the credit to it (task #0293).
- `tasks.py next`: a planned milestone whose dependencies are not all done is listed under `waiting` with what it
  waits on, instead of nowhere (task #0249).
- `tasks.py next`: the `unblocks` ranking credits a ready task inside a milestone with the work waiting on that
  milestone (a DAG of milestones no longer falls back to id order), and milestones or feature parents are no longer
  counted as waiters next to their own tasks (task #0250).
- `tasks.py next` and `after_close`: the worktree cap counts a done or abandoned task's recorded slot only while its
  dir exists (the rule of `worktree add`), so a slot deleted by hand no longer reports the root full, and a picked
  task that still records a slot (back to planned) counts once instead of twice (task #0251).
- `tasks.py update --type` refuses changing the Backlog container's own type, which turned it into a work task
  and made the next parentless idea create a second Backlog (task #0252).
- Git guard: a toplevel's configured repos are found by their git root, not by path prefix, so an unconfigured git
  repo that holds a configured trunk repo no longer inherits its base and trunk flag (base-branch moves of the outer
  repo were let through); monorepo parts resolve as before (task #0253).
- `angon.py upgrade --ref` accepts release tags only (pre-release tags included): a branch is refused naming the newest
  tag, since `fetch --tags` does not update local branches and `--ref main` checked out a stale local main (task #0254).
- `angon.py upgrade` fetches tags with `--force`, so a tag moved on the remote replaces the local one instead of
  failing with "would clobber existing tag"; the default target stays the newest stable `vX.Y.Z` tag, never an
  experimental `vX.Y.Z-exp.N` (now covered by a test and documented as the release tag convention in README
  "Updating") (task #0288).

### Migration from 0.14.0
No schema change and no apply-config migration. One default changed: a task no longer stacks on a done dependency's
unmerged branch by itself. To keep the 0.14.0 behaviour, add `"conventions": {"stacked_tasks": true}` to
`.claude/angon.config.json` and re-render; otherwise pass `--stack` per task when you want it stacked.

## [0.14.0] - 2026-12-01
Milestone M11: one-command upgrade, an ideas Backlog, monorepo parts as the unit of parallel work, roadmap milestones
as a DAG, and the M10 review follow-ups.

### Added
- `angon.py upgrade [--ref vX.Y.Z]`: one-command upgrade of a git checkout of angon_tooling — refuses uncommitted
  changes and a release archive, fetches tags, checks out the ref (default: the newest `vX.Y.Z` tag), runs render
  and doctor of the new code, names the CHANGELOG migrations it crosses and asks to restart the session. A pending
  config draft is not applied. README "Updating" is rewritten around it; the archive flow stays (task #0244).
- `tasks.py new --status idea` without `--parent` puts the idea under a Backlog task (type `backlog`, created once
  and reused; not a type users can set). The Backlog is never next, never started by a child and never proposed for
  closing; a promoted idea stays under it until `update --parent <milestone>` moves it. `next` and the session status
  count ideas as before. angon-plan-tasks `--milestone` shows the Backlog ideas; existing ideas are not migrated
  (ADR 0030, task #0242).
- Core `CLAUDE.md`: with a non-English `language`, "Communication" adds the style rules tried in this project —
  technical terms stay in English, concise tone with the result first, code as snippets. English renders as before;
  no config key (task #0241).
- Session status: a git repo directly in project_dir that the config does not list gets one `Unlisted repo` line
  telling the coordinator to ask the user whether to add it to the config; `layout.keep_in_project_dir` silences it
  (task #0240).
- HUD: a PostToolUse(Bash) hook `pr_cache.py` marks the PR cache due for refresh after `gh pr create` (and `gh pr
  ready|edit|close|reopen`), so a new PR shows on the next status line render instead of after up to 60 s of cache TTL
  plus the harness `refreshInterval` (W13, task #0232).
- `tasks.py update --type` (with the existing `--repos`): promotes an idea to real work — type and repos set with
  the checks of `new`, branch derived as `new` does, memo header refreshed; the type changes only while the task is
  an idea or planned. `update --repos` on a milestone/roadmap is now refused like `new` (task #0233).
- Session status: the line of a worktree root (`repos[].worktrees`) warns when its main checkout is off its base
  branch, since ADR 0029 decision 3 holds only while it stays there (task #0237).
- `tasks.py pr-state`: a stacked task (`start_point`) with no PR yet whose parent's PR is merged gets `; parent <b>
  (PR #m) is merged: open the PR with --base <base>` (one extra `gh pr view`, task #0237).
- The session status stale-instance line (for a git checkout of angon_tooling) and the tooling-guard block message
  name `angon.py upgrade` (task #0245).
- An end-to-end test of `angon.py upgrade` on the real tooling tree: a project rendered at one release tag is
  upgraded to the next with real render and doctor (task #0245).

### Changed
- `tasks.py next` on a `repos[].worktrees` root with monorepo parts runs one task per part: a ready task is held
  `part <alias> busy (<id> in progress|blocked)` or `shares part <alias> with <id>` while another task (in progress,
  picked, or blocked with a slot on the root) has that part; different parts still run in parallel up to N, a plain
  repo still takes N tasks. angon-plan-tasks splits parallel tasks of a plain worktree repo by module/area and gives
  root-level shared files (lockfile, CI config) to one task. ADR 0029 decision 6 amended (task #0246).
- angon-plan-tasks `--roadmap`: an existing codebase, or a blueprint that already defines milestones and their
  dependencies, keeps its milestone DAG as given (no walking skeleton, no forced chain); every milestone with no
  unmet dependency is decomposed, not only M1 (with more than 3, the skill asks which); a tentative milestone is
  created as an `idea`. `tasks.py new-batch` takes an optional `"status": "planned" | "idea"` per task (an idea that
  is not a roadmap/milestone needs the batch's parent). The DAG needed no other code: batch refs are topological and
  `next` already lists every unblocked milestone (W12, task #0243).
- Guards: env, tmp and tooling share one shell splitter (`angon/guards/shell.py`) instead of three copies; no
  behavior change (task #0239).
- Worktree polish from the M10 review (task #0237, ADR 0029):
  - `next`/`after_close`: a worktree root's cap also counts slots still recorded by blocked, done or abandoned tasks
    (`<id> <status> (holds <slot>)`), so `next` no longer offers a task that `worktree add` refuses.
  - `worktree add` names a done or abandoned task that still records a slot (`tasks.py worktree remove <id>`) instead
    of "dir exists, no task records it".
  - Task branches are created with `--no-track` (`worktree add`, the new-task skill's `git checkout`), so a branch
    started from `origin/<parent>` no longer tracks the parent.
  - `pr-state` retarget hint names the target: `— retarget to <base>: gh pr edit <n> --base <base>` (was `—
    retarget: base is neither <base> nor an open PR's head`).
- `tasks.py next` (and `after_close`): ready tasks are ordered by how many unfinished tasks wait on them (directly or
  transitively), then by id, so a task that unblocks others is proposed before a lower-id leaf; `parallel` is picked
  in that order and a ready task's `why` ends with `; unblocks N` (task #0235).
- The `/angon-init` routing row and `.claude/rules/angon-tooling.md` now say once who renders: the skill is
  user-only, but after its own apply-config or `angon_local/` change the coordinator runs `angon.py render` itself
  (W9, task #0228).
- "Keep project_dir clean" (`.claude/rules/angon-tasks.md`, used by the new-task close and the handoff): the `tmp/` of
  a done or abandoned task is deleted without asking; the user is asked once only about the other candidates (W10,
  task #0228, task #0247).
- Per-repo base branch (`repos[].base_branch`) reaches the new-task skill and CLAUDE.md: `tasks.py new`, `show` and
  `update --status in_progress` print `branch_dirs` as `{dir: start}` (was a list; the start is the stacked
  dependency branch, else the repo's own base), and the skill uses it for `git checkout -b` and `gh pr create
  --base`. The Repos table `branches` column names each repo's base (``task branches from `develop` ``), and the
  Git rules "Base branch" line points there. The git guard finds trunk repos with the same lookup as the base
  (worktree slots, monorepo parts; a root is trunk only when all its parts are) (task #0236).

### Fixed
- git-guard: git in a throwaway repo of its own under `tasks/<task>/tmp/` (a probe sandbox, e.g. `git -C
  tasks/<task>/tmp/probe init|commit`) is no longer blocked as git in a work dir; `..` and symlink escapes, `tmp/`
  itself and a `tmp/` dir with no `.git` of its own inside a hub repo stay blocked, and so does a push from the
  sandbox (`push`, `send-pack`, `http-push`: it has no pre-push hook) (W16, task #0238, task #0245).
- An empty or non-string `conventions.base_branch` now stops config load (apply-config, render) instead of
  silently meaning `main` (task #0236).
- patterns: calls of angon's own generated script `angon-get-fresh-main.sh` (run by the `/angon-new-task`
  pre-flight, `make fresh-main`, `/angon-ops`) are no longer counted as a pattern key, so it is not proposed as a
  skill; `.claude/angon/bin/*` stays skipped (task #0234).
- `tasks.py new-batch`: a task's memo `## Goal` is the plan entry's `goal` only; the `description` no longer leads it,
  so a tag-like description (`[M0 | S | model]`) stays the one-liner in `task.json` (W11, task #0229).
- `tasks.py close`: a passing test/lint check reads `green (tree of <branch> HEAD)`, the tree it validated, instead of
  `green (run at <sha>)`, whose sha (HEAD at run time, often the pre-commit parent) looked stale (W14, task #0230).
- env guard: the value of `--exclude` and `--exclude-dir` is no longer taken for an env file path, so `rsync -a
  --exclude='.env' src/ dst/` and `tar --exclude .env` pass; a real env path in the same command is still blocked,
  and so is `--exclude-from=.env` (the command reads that file) (W15, task #0231, task #0245).

### Migration from 0.13.0
No schema change and no apply-config migration.
- Update: 0.13.0 has no `upgrade` command yet, so this once run `git -C angon_tooling fetch --tags && git -C
  angon_tooling checkout v0.14.0` (a release archive: README "Updating"), then `python3 angon_tooling/scripts/angon.py
  render`, `angon.py doctor`, and restart the Claude Code session. From 0.14.0 on: `python3
  angon_tooling/scripts/angon.py upgrade`.
- Ideas: a new idea without `--parent` goes under a Backlog task, created on the first one. Existing top-level ideas
  stay where they are; move them with `tasks.py update <id> --parent <backlog id>` if you want them there.
- Communication style: with a non-English `language`, `CLAUDE.md` now renders the style rules itself; a copy of them
  in `CLAUDE.local.md` can go.
- Behavior change: on a `repos[].worktrees` root with monorepo parts, `next` runs at most one task per part (a second
  task on a busy part is held); plan parallel tasks on different parts, or split a plain repo's tasks by area.
- `conventions.base_branch` set to an empty or non-string value now stops config load: set a branch name or remove
  the key.
- `tasks.py new`, `show` and `update --status in_progress` print `branch_dirs` as `{dir: start}` (was a list): a
  script that parses it by hand needs the change.

## [0.13.0] - 2026-11-30
Parallel work on git worktrees per task (milestone M10, ADR 0029): several tasks of one repo, or of disjoint parts
of one monorepo, at once, each in its own worktree slot; stacked tasks; a per-repo base branch.

### Added
- `repos[].base_branch` is validated (a non-empty branch name), registered in `options.json` and documented; the git
  guard and the pre-push hook now guard each repo's own base (the guard finds it from the repo a command runs in, a
  task worktree counting as its main checkout; a `gh api` ref write checks every configured base) instead of
  `conventions.base_branch` only. All readers go through `angon.tasks.store.base_branch` (task #0040).
- Stacked start point (W8, ADR 0029 decision 11): starting a task (`update --status in_progress`, `new`) records
  task.json `start_point {root: ref}` when a `done` dependency's branch on that root is not merged into the base;
  `worktree add` and the new-task skill's `checkout -b` start the branch there, and a stacked child's PR targets it
  after telling the user. Diverging unmerged dependencies are refused (one parent only) (task #0200).
- `repos[].worktrees: N` (int >= 2, ADR 0029): `tasks.py next` runs up to N tasks at once on that git root and holds
  the next one (`git root <root> full (N worktrees: ...)`); parts of one root share the cap and must carry the same
  value; not on trunk repos. Repos without the key queue as before (task #0209).
- `tasks.py worktree add <id>`: each git root of an in-progress task with `repos[].worktrees` gets the lowest free
  slot `worktrees/<root>-<k>` with the task branch from the base, recorded in task.json `worktree`; `worktree remove
  <id>` removes it without force (a dirty slot is refused) and keeps the branch. `new`/`show` print `worktree_dirs`,
  the new-task skill calls `worktree add` for them; `gate.work_path` resolves a repo to its slot. Config load stops
  on two worktree roots with the same dir name (task #0210).
- Test runs, the close gate's `uncommitted` rows and the contract HEAD and `generate`/`codegen` checks read the
  task's worktree slot (`gate.work_path`); the pre-commit gate maps a commit in a linked worktree to its main
  checkout's repo (`git rev-parse --git-common-dir`), which closes the limit "a commit in a linked worktree matches
  no repo and passes" (task #0211).
- Render for a `repos[].worktrees` repo: its read-only git and git level permission rules also for each slot
  (`git -C worktrees/<root>-<k>[/<prefix>] ...`, no prompt at the repo's level), the specialist writes and runs git
  in the worktree named in its brief, and the repo rule also covers `worktrees/<root>-*/...`. New file-tool hook
  `worktree_guard.py` (git-guard, registered only with a worktree root): Edit/Write into the main checkout of a
  worktree root is blocked (`..` and symlinks resolved; `<repo>/.env.local` and the hub repo root pass; Bash writes
  are a documented limit). Repos without the key render as before (task #0212).
- Report headers and the report branch fallback, the session status `Repos:` lines (one per task slot, no
  `expects branch` for the main checkout of a worktree root), the HUD git lines (`src#1`) and `pr-state` read the
  task's worktree slot. `tasks.py close` removes the task's slots after the checks pass (never forced: a dirty slot
  refuses close; the branch stays; `worktree_removed`); an abandoned task keeps its slot (`tasks.py worktree
  remove`). `tasks.py update` refuses a `--repos`/`--branch` change that would orphan a slot; `cleanup` never lists
  `worktrees/`; fresh-main runs `git worktree prune`. The `CLAUDE.md` "two writers" line names the worktree repos
  only when there are any (task #0213).
- An end-to-end test of M10 on a rendered instance with real git and the installed hooks: two tasks of one repo and
  two parts of one monorepo in parallel slots, gated commits, close removing the slot (and refusing a dirty one), a
  repo without the key as before, and a dependent task starting on its unmerged dependency's branch (task #0214).
- README "Parallel work on worktrees": setup, flow, limits and stacked tasks (task #0214).

### Fixed
- Report capture derives each repo's git root as config load does: a monorepo part's report in a worktree slot was
  read from the main checkout (branch = the base), so close refused it. `contracts.py check --task` had the same
  raw config read: a part's generate/codegen ran in the main checkout and the check refused "check out <branch>"
  (task #0214).

### Migration from 0.12.3
No schema change and no apply-config migration: `repos[].worktrees` and `repos[].base_branch` are optional, and a
project without them works as before. Update the tooling, re-render (`/angon-init --regenerate`), then restart the
Claude Code session. To run tasks in parallel on a repo or monorepo, set `repos[].worktrees: N` (N >= 2, the same
value on all parts of a root, not on trunk repos), apply-config, render and restart; the new-task skill then puts
each task in a slot `worktrees/<root>-<k>/`. Finish the tasks in progress on that repo first (or switch its main
checkout back to the base, then `tasks.py worktree add <id>`): the guard blocks edits in the main checkout. Run `make fresh-main` before starting a task that depends on an
unmerged one. A repo with its own `base_branch` is now guarded by the git guard and pre-push hook on that branch.

## [0.12.3] - 2026-11-29
Beta fixes from the feedback log triage (task #0191).

### Added
- doctor reports a valid config that lacks keys the current version asks for (the same check as `angon.py
  init-step`), e.g. after an update, with the fix: answer the missing keys (`/angon-init`), apply-config, render,
  restart the session (task #0197).
- The test record (`task.json` `test_runs` and the memo's Tests line) names the env the run used: `env`, the path in
  `VIRTUAL_ENV`, else `CONDA_PREFIX`, when one is set; no other env value is recorded (ADR 0017 note, task #0215).
- A test that every `angon_tooling/<path>` named in a rendered prompt exists in the source tree (task #0134).

### Changed
- `/angon-new-task` step 7: the PR is created with `cd <repo_path> && gh pr create --base <base> --head <branch>`
  (project_dir is not a git repo; `gh -R` alone failed there); checks that never run or stay pending are reported
  once, no polling loop. Step 5: log each subagent launch in the memo and update the memo after every step
  (task #0198).
- README Updating: restart the Claude Code session after the render; a running session keeps the old skills and
  hooks (task #0197).

### Fixed
- Specialist report capture (ADR 0018 and 0020 amended, task #0194): the report goes to the in-progress task whose
  dir (`tasks/<dir>/`) the brief names; a specialist whose brief names none goes to the task on its repo's branch,
  also with 2+ in-progress tasks on one repo (was: nothing written). Other subagents are captured only through
  their brief (the "one task in progress" fallback is gone). A stop while waiting on a background run is no longer
  blocked by the format gate (only handback text is gated) and is written only while that agent has no report yet,
  so the later handback is captured as the report.
- tmp-guard skips a leading shell keyword (`if`, `while`, `until`, `do`, `!`, ...): `until grep -q done
  /tmp/claude-<uid>/.../x.output; do sleep 5; done` passes like the bare `grep`; a write after a keyword stays
  blocked (task #0195).
- The specialist brief says to wait for a background `tasks.py test` completion notification and never to poll it
  with pgrep/ps loops (task #0195).
- `session_status` without a session id no longer warns about the caller's own session as "another
  coordinator session" (task #0196).
- The handoff state file name uses the shared session id sanitizer (`sessions.safe_id`): a `session_id` with path
  separators or `..` can no longer leave the state dir (task #0138).

### Migration from 0.12.2
No schema change. Update the tooling, re-render (`/angon-init --regenerate`), then restart the Claude Code session:
the new report capture, tmp-guard and skills load only on restart. Run doctor to see config keys this version asks
for. Name the task dir `tasks/<dir>/` in every subagent brief so its report lands in that task: a general-purpose
(or other non-specialist) agent whose brief names none is not captured; a specialist without it goes to the task on
its repo's branch.

## [0.12.2] - 2026-11-29
README for new users (task #0189).

### Changed
- README top: what problem angon solves, a Quickstart (release archive → install.sh → `claude` → `/angon-init`),
  the annotated project_dir diagram with why the tooling lives in a parent dir and not inside a repo, and "Guards
  can surprise you" (what git-guard, tmp-guard, the env guard and the `.claude/` / `angon_tooling/` edit guards
  block, and how to proceed: `! <command>` or `--no-verify`).

## [0.12.1] - 2026-11-29
Pre-beta fixes from the clean-install e2e (task #0185) and the M7 review nits (task #0187).

### Added
- MIT license (`LICENSE`, README "License"); `TESTER.md` no longer says evaluation only (task #0186).
- Feedback export "Process numbers": `by_severity` and `by_source` counts (`unknown` for an entry without
  `(severity, source)`, the agent rule's form) (task #0187).

### Changed
- `/angon-start` makes a first commit (a README with the repo's one-line purpose) on the base branch of each repo it
  creates, and offers `/angon-plan-tasks --roadmap notes/project_description.md` (task #0187).
- `/angon-plan-tasks`: one rule for the mode: a whole-project blueprint or project description is roadmap mode, with
  or without `--roadmap`; story mode is everything else (task #0187).

### Fixed
- `tasks.py next` on a project with no tasks says `no tasks yet` and points to `/angon-plan-tasks --roadmap` or
  `/angon-new-task`, not `backlog done`; `/angon-next` and `/angon-new-task next` relay it (task #0187).
- Session status no longer warns about "another coordinator session" right after the previous one ended: a
  SessionEnd hook deletes the session's heartbeat (task #0187).
- Feedback export: entries dated before `installed_at` are no longer dropped without a word: a line `left out: N
  entries dated before the install` (task #0187).

## [0.12.0] - 2026-11-29
External tester package (milestone M7): release archives (dev and tester), install and update from an archive,
`/angon-feedback` with a local export that is never sent, uninstall, angon tips, and the tester guide.

### Added
- Release smoke test `scripts/smoke_release.py` (dev script, task #0183): installs the real archives as a user would,
  no model: sha256, unpack, `install.sh --preset recommended`, render, doctor, git hooks, first task, feedback export,
  update, uninstall (plan and `--yes`), reinstall; `PASS|FAIL <archive> <step> <seconds>` per step. No arguments
  builds HEAD; `--release vX.Y.Z` downloads the assets with `gh`; `--docker` runs it in `python:<v>-slim` per Python
  version as your user. Runbook: `docs/release.md` (source repo).
- Beta repo files (task #0183): `make_beta_repo.py` also writes the "Beta: problem" form for one problem mid-beta
  (category, severity, versions, OS; label `beta-issue`) and `labels.json` (`beta-export`, `beta-issue`, one per
  severity); the export form sets `beta-export`. `TESTER.md` points to the new form.
- Tester guide `TESTER.md` (tester archive only, task #0181): what to do for 2-4 weeks, evaluation only, how to make,
  review and send the export (the public beta repo's issue form, `gh issue create --body-file` run by the tester, or
  a pull request), what to do when something leaked, local fixes allowed when blocking and logged, a grep self-check.
- README section "Network" (the same in `TESTER.md`): angon sends no data to us or third parties; a table of every
  outbound call (git and `gh` against your remotes, the setup script's clone or release download, the db port check,
  local health probes); Claude Code itself talks to Anthropic.
- `scripts/make_beta_repo.py <dir>` (dev script) writes the beta repo's issue form and README from `FORM_HEADINGS`,
  `QUESTIONS` and `PUBLIC_CHECK` in `angon/feedback.py`, so form and export cannot drift (task #0181).
- An end-to-end test from the tester archive: install, render, first task, export; two installs with the same
  preset give byte-identical configs (task #0181).
- angon tips (task #0180): render writes `.claude/angon/tips.mk` (component `core`): `make -f .claude/angon/tips.mk`
  prints one line per enabled component, `m=<component>` its skills with their triggers, its hooks and (ops) the
  project Makefile's targets. The seeded ops Makefile ends with `-include .claude/angon/tips.mk` (`make tips`;
  existing Makefiles untouched). New skill `/angon-tips` runs it and expands one item.
- Install and update from the release archive (task #0179): an instance rendered from an unpacked archive (no
  `.git`) reports a new `VERSION` as stale (`angon_tooling 0.11.0 → 0.12.0`; a checkout stays commit-based) and
  records `tooling_commit: null`. `export-setup` from an archive writes a script that downloads the same release
  (`gh release download`, else `curl` of the public asset URL; env `ANGON_TOOLING_VERSION`/`ANGON_TOOLING_REPO`)
  instead of cloning. README Install and Updating use the archive: update = move `angon_tooling/` aside, unpack,
  render, remove the old dir.
- Release archives (task #0178): `scripts/build_release.py [--ref v<version>]` writes
  `dist/angon_tooling-<version>.tar.gz` (the normal release) and `angon_tooling-<version>-tester.tar.gz`, each with a
  `.sha256`, top dir `angon_tooling/`, without the development files (`.gitattributes` `export-ignore`: tests,
  fixtures, evals, ADRs, baselines, developer docs, `BACKLOG.md`, dev scripts). The tester archive adds `TESTER.md`
  and turns on automatic feedback in `recommended`. A test renders a project from each archive and checks that every
  `angon_tooling/<path>` the rendered files name is shipped.
- Repo-level Claude files warning (task #0177): `discover` (per-repo `claude_warning`) and `render` print one line
  per repo with `.claude/settings.json`, `.mcp.json` or `.claude/agents/`, which Claude Code does not apply when it
  runs from project_dir, naming where each goes (config `permissions` / a local component's `settings.json`,
  `project_dir/.mcp.json`, `angon_local/components/<name>/agents/`). No warning for `CLAUDE.md` or `.claude/rules/`.
  README "Claude files inside your repos" names the probed Claude Code version (2.1.302).
- `uninstall.sh` / `angon.py uninstall` (task #0176): prints every path it would remove or restore and changes
  nothing; `--yes` deletes the manifest's files, the generated task views and `.claude/angon/`, removes the git hooks
  (a chained `<name>.angon-orig` is restored) and restores `render --adopt` backups whose path is free. `tasks/`,
  `notes/`, `docs/`, `angon_local/`, the config, seeded and project-owned files stay, so `install.sh` works again
  on the same dir. The last line tells you to `rm -rf angon_tooling`; the tool never deletes itself. Replaces the
  Python snippet of the README's Uninstall section.
- `/angon-feedback` (task #0175), in component `core` so every install has it: `angon.py feedback add --category
  <c>[|<c>] --severity <s> "<text>"` appends a human entry (`- <date> [<c>] (<severity>, human) <text>`) that `stats`
  counts per category; `angon.py feedback export` writes the local `notes/angon_feedback_export.md` (warning header,
  feedback entries first and flagged for review, then numbers only: versions, install dates and first-task minutes,
  `stats --json` counts, program-level pattern keys, local-change counts; ≤ 60,000 characters with a `truncated: N
  entries` line). Its section headings (`FORM_HEADINGS` in `angon/feedback.py`) are the beta issue form's. Nothing
  is sent: `tests/test_network_allowlist.py` pins every network import and every program angon starts.
- The manifest keeps `installed_at` (written by `bootstrap`) and `first_rendered_at` (the first render); render
  carries both over.

### Changed
- Pattern counters (ADR 0025 amended, task #0174): a script is one key however it is called (`python3 scripts/x.py`
  → `x.py`; `bash scripts/deploy.sh` and `./scripts/deploy.sh prod` → `deploy.sh`); an interpreter with no script
  (`python3 -m mod`, `-c`) is not counted; a leading comment line is skipped; the session ring holds 8 ids (parallel
  sessions were overcounted with 3).
- `patterns.json` keeps a top-level `since` (the day it was created) and `sessions` (distinct sessions with a counted
  call), and a per-key `shown` that each session start's proposal increments; `tasks.py stats --json` exports them and
  reduces a script key to `*.<ext>`.
- Docs: the 30-day rule is labelled "lifetime counts, idle keys ignored"; the ADR notes that `decide` can race with
  the hook (one extra proposal).
- `tests/test_recipes.py` enables the recipe component through a draft and `apply-config`, as the recipes say.
- Component `feedback` (automatic, agent-written entries) moves from package `tasks` to its own package `feedback`,
  which is not in `recommended` (task #0178). `/angon-feedback` (your own entries, component `core`) is unchanged.
- README: the developer guide, `BACKLOG.md` and the test matrix are named as files of the source repo.

### Migration from 0.11.0
A config that should keep the automatic feedback entries adds the package: `"packages": ["recommended", "feedback"]`
(draft, `apply-config`, render). Otherwise render removes component `feedback`; `notes/angon_feedback.md` stays.
An instance rendered before keeps `installed_at` and `first_rendered_at` empty (the export says `unknown`).
An existing `patterns.json` gets `since` and `sessions` at its next counted call (`since` is then that day);
keys counted as `python3 <script>` or `<script>.sh <word>` before stay as they are and count no more.

## [0.11.0] - 2026-11-29
Monorepo v1 (milestone M7a, ADR 0026): the services of one git repo are parts, each with its own specialist, rules,
gate and contracts; parts of one git root work one after another.

### Added
- Monorepo parts (ADR 0026, task #0169): a `repos[]` entry whose `path` is a subdir of a git repo is a part. Each
  repo gets a derived git root (no config key, schema stays 3); overlapping repo paths stop config load; `tasks.py
  next` treats the parts of one git root as one busy unit (v1: parts work sequentially).
- Part-scoped gate (task #0170): for a monorepo part, `close` diffs, the `uncommitted` row, the recorded test tree
  and the pre-commit gate look only at the part. `tasks.py new`/`show` print `branch_dirs` (one dir per git root,
  where `angon-new-task` creates the one task branch and PR); `pr-state` lists a git root once.
- Per-root operations (task #0171): `angon-get-fresh-main.sh`, the git hooks, the session status `Repos:` line and
  the HUD's PR cache act once per git root (`<root> (<parts>)`).
- Adopt and the install wizard propose monorepo parts (task #0172): with 2 or more subdirs that have their own
  manifest (first level, or one level under a dir without one: `apps/*`, `packages/*`), `discover` lists them as
  `parts` (name, path, stack, guessed test command) and the wizard drafts them instead of the whole repo; the
  angon-adopt skill asks to confirm or drop each part.
- Parts of one git root must have the same base branch (`repos[].base_branch`, else `conventions.base_branch`, else
  `main`); a mismatch stops config load, naming the root and each part's base (task #0173).
- README section "Monorepo" and an end-to-end test on a two-part monorepo: render, `next`, the part gate and a
  contract between the parts (task #0173).

### Fixed
- Monorepo parts got no git hooks and showed `MISSING` in the session status; `prs.refresh` looked for
  `project_dir/<name>` instead of the repo's path (task #0171).
- Contracts between monorepo parts: `source` and `copy` were read from the git root instead of the part, so every
  binding showed `missing` (task #0173).

### Migration from 0.10.1
No schema change. After updating, render. A config whose parts of one git root set different base branches no
longer loads: give them one.

## [0.10.1] - 2026-11-24
Fixes from the Opus review of M8 (task #0167), before the M7 tester pack: fewer generic proposals, nothing named in
the export, and new answer words. ADR 0025 is amended in place.

### Changed
- Answers: `patterns.py decide <key> now|not-now|never` replaces `yes|no|mute`. `now` builds the skill, `not-now`
  resets the counters so the key comes back at the next crossing, `never` is final and stays in
  `notes/angon_patterns.json`; after `never` the agent tells you that `patterns.py show` (or asking) brings the saved
  patterns back. The old words are not accepted (see Migration).
- Not counted any more: shell keywords (`for f in ...`, `if ...`, `while ...`), generic keys (bare `curl`,
  `npm install`, `pip install`, `uv pip`, `pnpm install`, `yarn install`) and any call with the key of a repo's test
  or lint command, so a narrowed test run (`... pytest -q tests/x.py`) does not count. In a uv repo `uv run` is
  never proposed.
- An MCP server needs >= 10 calls as well as >= 3 sessions; `mcp__ide*` and `mcp__claude_ai_*` are not counted.
- The `Pattern:` line appears only at session startup, not again after `/compact`, `/clear` or a resume.
- `tasks.py stats --json`: the `patterns` block lists keys and decisions reduced to the program (`ssh`,
  `mcp__<server>`) plus `has_second`; hostnames, file names and make targets stay in the local files only. Docs say
  "argument-light keys" instead of "argument-free".

### Removed
- The tooling-feedback signal (`feedback:<category>` proposals). It fired at once in any project that logs feedback
  as the rules ask. `tasks.py stats` still reports feedback entries.

### Fixed
- `patterns.py show` and the status no longer crash on a decision whose date is not a string (a clean "not valid"
  error) or on a non-object entry in the counters file.

### Migration from 0.10.0
No schema change. After updating, render.
- Rewrite the answers in `notes/angon_patterns.json`: `yes` → `now`, `no` → `not-now`, `mute` → `never`. Delete
  `feedback:<category>` entries (the signal is gone). Until then the status shows `Patterns unavailable: ...`.
- The pattern hook is active only in sessions started after the render (Claude Code reads hooks at startup); this
  also held for 0.10.0.

## [0.10.0] - 2026-11-24
M8 user adaptation: the tooling notices repeated work and offers to turn it into a project skill, and you can build
your own skills without a fork. ADR 0025 "Pattern proposals: deterministic counters, consent, decisions outside
state".

### Added
- Own skills (task #0163): the how-to `docs/how-to/own-skill.md` and the recipes `recipes/command-skill` and
  `recipes/mcp-skill` (a skeleton for `angon_local/components/<component>/`, rendered on the shop fixture by
  `tests/test_recipes.py`). README section "Your own skills".
- Component `patterns` in the new package `adaptation` (task #0164, ADR 0025): a PostToolUse hook counts Bash
  commands and MCP servers under argument-free keys (`npm run`, `mcp__playwright`) in
  `.claude/angon/state/patterns.json` (calls, distinct sessions, first and last day; no argument, path or env
  value). Shell basics, git, angon's own commands and the repos' test and lint commands are not counted. The
  package is off without the component and leaves nothing behind.
- Proposals (task #0165): at session start `[angon status]` carries at most one `Pattern:` line, a key with >= 3
  sessions and >= 10 calls (an MCP server: >= 3 sessions) seen in the last 30 days, else a feedback category with
  >= 5 entries in 30 days. `patterns.py decide <key> yes|no|mute` records the answer in `notes/angon_patterns.json`
  (`mute` is final, `no` resets the counters), `patterns.py show` lists counters and decisions. `tasks.py stats
  --json` carries a `patterns` block.
- Eval scenario `pattern_to_skill` (task #0166): a repeated command, the owner's `yes`, a skill built from the
  recipe in `angon_local/`. Dry-run checked, then run once before the tag (k=1, PASS 5/5).

### Changed
- The preset `recommended` includes the package `adaptation` (task #0164).

### Migration from 0.9.x
No schema change. After updating, render.
- A config that uses the preset `recommended` gets `adaptation` on the next render.
- A config with an explicit package list opts in by adding `"adaptation"` to `packages`.
- Nothing needs moving. `notes/angon_patterns.json` is project-owned: render never prunes it.
- In a project with many feedback entries (>= 5 in one category within 30 days) a feedback proposal appears at once
  at the next session start; answer `mute` to end it for good.

## [0.9.1] - 2026-11-24
Fixes from the Opus review of M6 (task #0162). No config or schema change.

### Fixed
- `discover` proposes the separator the history uses after the ticket (`JB-12 fix` gives `JB-{ticket} {short
  description}`, `JB-12: fix` the colon form, also for `[JB-12]`), so the commit-msg hook accepts the history it
  was derived from.
- `tasks.py new --materials` refuses a direct child of project_dir (`.claude`, `angon_tooling`, `notes`, `docs`, a
  repo dir); use a subfolder such as `notes/inbox/x` or a folder outside project_dir.
- `tasks.py new-batch` rejects a child `external_ref` that differs from the ticket under a ticket task before
  anything is created.
- `tasks.py next` no longer says "backlog done" while a work task is `in_progress` or `blocked`.
- Docs: ADR 0024 states that a local task whose numeric `external_ref` equals its id is a ticket task and that
  children of a local task given a ticket later do not inherit it; the tasks rule says `<id>`, not `NNNN`.

## [0.9.0] - 2026-11-24
M6 Mode B: tasks from an external board. A task can take its ticket number as its id, the tasks under it are
numbered `<ticket>-N`, the commit format can carry the ticket (`{ticket}`), and `angon-new-task` takes a task from a
ticket number or from a folder you filled by hand. ADR 0024 "Task ID scheme: external ticket prefix, child suffix".

No config or schema change. Existing `NNNN` tasks keep their ids. Read "Migration from 0.8.0" if your
`conventions.commit_format` is not the default.

### Added
- Ticket ids (task #0156, ADR 0024): `tasks.py new --ticket 3241` creates `tasks/3241_slug` (`external_ref` `3241`,
  source `tracker`, branch `feature/3241-slug`). The ticket is the number only; the project key (`JB`, `PROJ`)
  belongs in the commit format. Tasks created under a ticket task get `3241-1`, `3241-2`, ... and carry the ticket.
  Local numbering ignores ticket ids, so ticket 3241 never moves the next local id. A ticket that is already a task
  id (`--ticket 42` next to task `0042`) or is not a number (`JB-42`) is refused before anything is written.
- `{ticket}` placeholder in `conventions.commit_format` (task #0157): e.g. `JB-{ticket} {short description}`; the
  commit-msg hook checks it, and `angon-new-task` takes the number from the task's `external_ref` (none: it asks you
  and stores it with `tasks.py update <id> --external-ref <n>`).
- Task intake (task #0158): `angon-new-task` takes a task from pasted text, a ticket number (it fetches the ticket
  only through your own integration in the session, e.g. a tracker MCP tool, otherwise it asks you to paste the
  description) or a folder you filled by hand: `tasks.py new --materials <folder>` moves the folder into
  `tasks/<id>/materials/` and names the original path in the memo. A folder inside a repo, inside `tasks/` or one
  that holds the project dir is refused.
- `tasks.py next` says `backlog done, waiting for new tasks` when nothing is left to do or plan (ideas do not count);
  `angon-next` relays it in one line (task #0158).
- Eval scenario `ticket_split_across_repos` (task #0159, vision S7): a ticket task split into one child per repo,
  commits in the `{ticket}` format, closed through the usual close gate. Built and dry-run checked; not run yet.

### Changed
- The commit-msg hook derives its regex from `conventions.commit_format` (task #0157): literals match themselves,
  `{task_id}` a task id (a ticket child id `3241-1` included), `{ticket}` a number, `{type}` a conventional-commit
  type. A custom format that used to go unchecked (e.g. `JB-{task_id}: ...`) is now checked; a format with any other
  placeholder still installs a hook that checks nothing. `#{task_id}: {short description}` now requires the `: `
  after the id (`#12 fix` is rejected, `#12: fix` passes).
- `discover` proposes a ticket format with the project key it found in the history: `JB-{ticket}: ...` or
  `[JB-{ticket}] ...` instead of `{ticket}: ...` (task #0157).
- Task ids sort numerically per part (`3241-2` before `3241-10`, `9999` before `10000`) in the map, the status page,
  `next`, the roadmap and the HUD; a local id after `9999` is `10000` (task #0156). For 4-digit ids nothing changes.

### Migration from 0.8.0
1. Move the pinned instance to the tag `v0.9.0` (`git -C angon_tooling fetch --tags`, then
   `git -C angon_tooling checkout v0.9.0`).
2. Run `/angon-init --regenerate` (render as-is): it reinstalls the commit-msg hook in every repo with the regex
   derived from your commit format.
3. Existing `NNNN` tasks, their dirs and branches stay as they are; nothing in `tasks/` needs migrating.
4. If your `conventions.commit_format` is `#{task_id}: {short description}`, commit subjects on task branches now
   need the `: ` after the id. If it is a custom format with only `{task_id}`, `{ticket}` or `{type}` placeholders,
   it is now checked: make sure your subjects follow it.
5. A commit format proposed by `discover` before 0.9.0 as `{ticket}: ...` or `[{ticket}] ...` lacks the project key:
   change it to `<KEY>-{ticket}: ...` (or `[<KEY>-{ticket}] ...`) and render again.

## [0.8.0] - 2026-11-23
M5b Onboarding: `install.sh` runs a stdlib install wizard that writes the config draft, `/angon-init` asks only
the keys still missing (`angon.py init-step`), and `angon.py doctor` checks an instance. Fixes from a first-install
UX/DX review (task #0154). ADR 0023 "The install wizard is the config source; /angon-init checks completeness".

Breaking: `apply-config` rejects config keys `options.json` does not list, and the `hud.usage_warn_at*` keys are
gone. Follow "Migration from 0.7.0" below before the first render.

### Added
- Install wizard (task #0148, ADR 0023): `install.sh` runs `angon.py wizard`, which asks the language, how to
  configure (here or with Claude), the packages (`+name -name`; a package another one needs is kept and named),
  the git level and the env access, shows a summary of the effects (files, git hooks per repo, what agents may do,
  how to change and undo) and writes `notes/angon.config.draft.json`. `--preset <names>` answers everything without
  a terminal (same fixture, same preset: byte-identical draft); `--reconfigure` re-asks with the config's values as
  defaults. With a config in place it asks nothing.
- Wizard picker (task #0155): in a terminal the package and choice questions are arrow-key lists (stdlib
  `curses`: arrows move, space toggles, Enter confirms; a package others need shows `needed by: ...` and stays on).
  Without curses (Windows, `TERM=dumb`, a curses error) they are numbered (`9,2` toggles, `+name -name` works too).
  "How do you want to configure angon?" offers `defaults` first (recommended packages and settings, no more
  questions; same draft as `--preset recommended` plus the language), then here, then with Claude.
- `options.json` (tooling root): question, explanation, choices and default per asked config key; validated, and
  tests keep its choices and defaults equal to the code constants.
- Config key `conventions.git` (`ask` | `commit` | `push`, default `commit`): the project's git level; `repos[].git`
  overrides it per repo. Optional, no schema bump.
- `discover` reports each repo's `db` block (migration markers, compose database services) without `--deep`.
- README: what lands in your repos (the git hooks) and an "Uninstall" section.
- `angon.py init-step` (task #0149, ADR 0023): reads the config draft (else the config) and prints the init mode
  (`start`, `adopt`, `init`, `complete`) and the keys still missing per enabled component; seeds the draft from an
  incomplete config as written. A complete config asks nothing.
- `options.json` lists every config key (`init` facts with an explanation, `advanced` keys by name);
  `apply-config` rejects keys it does not list (`unknown config keys: ...`).
- `angon.py doctor` (task #0151): read-only check of the instance; each problem with one fix line (Claude Code
  outside the tested range, a config apply-config would reject (old schema, unknown key), a missing
  pre-push/commit-msg/pre-commit hook in a repo, an outdated `angon_local` override, a stale instance); exit 1
  when it finds any.

### Changed
- `/angon-init` asks only the keys init-step reports missing, one at a time, writes them into the draft, then
  applies and renders (task #0149; 2337 → 1058 words). angon-start and angon-adopt no longer propose packages or
  models: they write the facts into the draft and propose `databases` / `openspec` only as additions.
- `apply-config` removes `notes/angon.config.draft.json` after installing it. Migration: a draft left by an earlier
  /angon-init is now read as pending changes: delete it if it is stale.
- `discover` no longer reports `suggested_mode` (init-step owns the mode).
- angon-start (task #0155) first asks how you start: describe the idea (the interview), hand over materials
  (plan, docs, files or links: Claude drafts the description and asks only the gaps), or give git remote URLs
  (Claude clones them and continues with angon-adopt).
- angon-adopt (task #0155) no longer asks whether to write the project map: its final report offers
  `/angon-update-project-map` after the restart with one sentence on what it writes. Each proposal and question
  says what the answer decides (an alias names the repo's specialist agent and rule file).
- `install.sh` takes `--preset`, `--reconfigure`, `--force` and `--help`; an unknown argument exits 2 with the usage.
  Every precondition (python, init skills already installed) is checked before the first question;
  `angon.py bootstrap --check` checks without writing.
- `discover --deep`: `deep.db` moved to the repo entry as `db` (angon-adopt reads it there).
- `packages.json`: package descriptions rewritten in plain language (the wizard and discover show them).
- `apply-config` installs the draft as written (it used to write the loaded config); export-setup embeds the config
  file as written.
- Leaner `CLAUDE.md` (task #0139, ADR 0015 "Carriers on demand"): the env section keeps only the hard rules and the
  access modes in use; the `.env.example` conventions, the missing-variable steps, the mode details and remote
  resources moved to the path-scoped `.claude/rules/angon-env.md` (loads with `.env.example` or `.env.local`), and
  `envrun --check` now says what to do about missing names. "Git rules" explains only the git levels the repos use;
  the Session HUD, Session status, Git guard and No system temp sections shrank to a line or two (the
  `[angon status]` block's first line now carries its instruction). The template variable `system_env_list` is
  replaced by `git_levels`; `envrun --system` lists the system env names. Shop fixture 1901 → 1765 words.
- tmp-guard (task #0144): a system temp root counts only at the start of a word (`tasks/x_*/tmp`, rsync
  `--exclude='/*/tmp/'` pass), `mktemp` only as a command word, and an assignment alone (`x=/tmp/a`) is checked.
  Heredoc bodies are never checked (documented limit; `python3 - <<EOF` code included). The block message names
  the Read tool for reading a file in system temp.
- tooling-guard (task #0144): `git -C angon_tooling fetch/checkout/switch` are allowed (pin the instance to a release
  tag); paths resolve against the `cd` of the same command, and a symlink as the last path component is not followed
  (`rm` of a scratch copy's `angon_tooling` link passes).
- close `test-paths` (task #0144): `VERSION` does not count as code, so a release-only diff closes.
- usage warn levels are fixed (task #0145): 5h 90 %, 85 % when the context is above 200k tokens, weekly 90 % (constants
  in `angon/usage.py`). A config that still sets one of the removed keys stops render and `apply-config`.
  Migration: delete `hud.usage_warn_at`, `hud.usage_warn_at_high_context` and `hud.usage_warn_at_weekly` from
  `.claude/angon.config.json`.
- Golden render baselines (dev only, task #0146): normalised text snapshots in `tests/golden/render_<case>/` instead of
  sha256 per file, so a diff shows the prompt change; verbatim copies are compared with their source. The `EXPECTED`
  list of `tests/test_golden_render.py` is gone; re-record with `python3 scripts/golden.py record`.

### Removed
- config keys `hud.usage_warn_at`, `hud.usage_warn_at_high_context`, `hud.usage_warn_at_weekly` (task #0145).
- `tasks.py stats`: the "fix within 14 days" outcome metric and its `fix_within_14d` JSON key (task #0145; noisy).

### Fixed
- Wizard/init UX fixes from the first-install review (task #0154):
  - the commit-msg hook checks the subject only on task branches (`{type}/{NNNN}-...` with the configured task
    types): your own commits on the base branch or any other branch keep free-form subjects (ADR 0006 amended);
    the wizard summary names the commit format.
  - `install.sh --reconfigure` before `/angon-init` (a draft, no config) starts from the draft instead of
    refusing; the "already exists" error names the flag that works; Ctrl-C / Ctrl-D in the wizard print
    `aborted, nothing written` instead of a traceback; errors no longer print before earlier stdout lines.
  - with the `guards` package off, the git question and the summary say the git rules are not enforced; env
    `local` with a Vite/Next.js repo prints a warning naming it (label reason fixed; discover reports `vite` from
    package.json); the `--reconfigure` summary drops "descriptions and test commands" when the repos have them.
  - `discover` reports `project_claude_files` (your own project_dir `CLAUDE.md`), and angon-adopt proposes moving
    its rules to `CLAUDE.local.md` before render replaces it.
  - README Uninstall: the snippet also restores the files render backed up (your `CLAUDE.md`,
    `.claude/settings.json`) and removes the generated `tasks/` views; it names what is left for you.

### Migration from 0.7.0
1. Move the pinned instance to the tag `v0.8.0` (`git -C angon_tooling fetch --tags`, then
   `git -C angon_tooling checkout v0.8.0`).
2. Run `python3 angon_tooling/scripts/angon.py doctor`: it reports the config error `apply-config` would stop on
   (an unknown key, or one of the removed `hud.usage_warn_at`, `hud.usage_warn_at_high_context`,
   `hud.usage_warn_at_weekly`). Delete that key from `.claude/angon.config.json` and repeat until doctor reports
   no config problem.
3. A `notes/angon.config.draft.json` left by an earlier `/angon-init` is now read as pending changes: delete it
   unless it holds edits you want applied.
4. Run `/angon-init`: it asks the keys the config never answered (for example `env.access` or `language`), once,
   then applies and renders. The render also reinstalls the git hooks (commit-msg now checks task branches only).
   `/angon-init --regenerate` renders as-is and asks nothing.
5. Optional: set `conventions.git` as the project's git level and drop the `repos[].git` entries that equal it
   (`./angon_tooling/install.sh --reconfigure` does this for you).

## [0.7.0] - 2026-11-23
M5a Repo layout: modules are components (`components/`, ADR 0011 `component.json`), the instance logic lives in the
`angon/` library, stack profiles are stacks, `packages.json` groups the components (config schema 3), and a disabled
component leaves nothing behind. Tested with Claude Code 2.1.330. Eval baseline: `docs/baselines/2026-11-23_evals.md`
(`red_tests` and `specialist_report_format` 3/3, no regression vs v0.6.0).

Breaking: config schema 3 (`packages` and `components` replace `modules`; `stacks` and `tech` replace
`profiles` and `stack`) and the new `angon_local/` layout (`components/`, `stacks/`, declared `templates/`). Follow
"Migration from 0.6.0" below before the first render.

### Added
- `packages.json` (ADR 0021, task #0137): ten packages over the components (`tasks`, `guards`, `specialists`,
  `maps`, `docs`, `environment`, `services`, `databases`, `statusline`, `openspec`) and one preset, `recommended`.
  Render and apply-config validate it (every component except `core` in exactly one package, presets name
  packages, names disjoint, `requires` declared first). `discover` reports `available_components`,
  `available_packages` (with each package's `needs` from `requires`) and `presets`.
- A disabled component leaves nothing behind (ADR 0022, task #0131): `{{#<component>}}…{{/<component>}}` sections
  in rendered text (kept only when the component is enabled; resolved before variables), used where one
  component's text names another (`tasks.py`, `contracts.py`, `/angon-update-project-map`, `/angon-openspec`, ...);
  `component.json` key `state` declares the runtime files under `.claude/angon/state/` (hud, session-status,
  handoff, tasks), and render deletes every file there that no enabled component declares or that is older than 7
  days (also `*.tmp` of an interrupted write); a removed script's `__pycache__/*.pyc` goes with it; the render that
  disables a component names its seeds as kept. `tests/test_disabled_component.py` checks every optional component.
- Config key `core.claude_md_words_soft_limit` (default 3000, task #0132): render prints one warning when the
  rendered `CLAUDE.md` has more words, with the count and its three largest sections. Warning only; an invalid value
  stops render and apply-config. No schema change (optional key in schema 3).

### Fixed
- The `permissions` component no longer allows `tasks.py` and `CLAUDE.md` no longer names the status page when
  `tasks` is off (task #0131).
- git-guard blocks `git -c core.hooksPath=... commit` (and `--config-env`), which skipped the commit-msg and
  pre-commit hooks like `--no-verify` (task #0127, M4 review F8).
- `tasks.py test`: the temporary index of the tree record is per process (`angon-test.<pid>.index`), so two
  concurrent runs in one repo do not race on it (task #0127, M4 review F11).

### Changed
- `docs/developer.md` (task #0133): one page for developers: what is where (every top-level entry, checked against
  `git ls-files` by `tests/test_developer_doc.py`), the `angon/` subpackages, how to add a component or a stack,
  how to test. README "Development" links it; its test, fixture and eval notes moved there.
- `angon --help` names the `contracts` passthrough and describes the manifest accurately (the stale "fully owned by
  this script" sentence is gone).
- Stack rules and repo-specific rules (`repos[].rules`) render only in the path-scoped repo rule
  (`.claude/rules/angon-repo-<alias>.md`); the specialist agent no longer repeats them and points to the file, which
  loads when the specialist reads a file of its repo (task #0132). `tests/test_prompt_text.py` now treats an agent and
  a repo rule as separate files, so a copy between them fails.
- The specialist brief says to run `tasks.py test` with `run_in_background` when the suite may exceed the 120 s Bash
  limit (task #0127, M4 review F11).
- README: a commit in a linked worktree matches no configured repo and passes the commit gate (documented limit,
  M4 review F8). `docs/baselines/2026-11-21_evals.md` records the always-loaded words of a task session (`CLAUDE.md`
  plus `angon-tasks.md`: 2548) next to the 1902-word `CLAUDE.md` budget (M4 review F9).
- `modules/<name>/` is now `components/<name>/` and `module.json` is `component.json` (ADR 0010 step 3, task
  #0128); the project overlay follows: `angon_local/components/<name>/`. Render, apply-config, discover and
  export-setup stop with a message on the old `angon_local/modules/` dir or a left `module.json`, no fallback.
- Render validates `component.json` of every component found (upstream merged with `angon_local/`) against the
  ADR 0011 schema before it writes: unknown keys, `requires` cycles or unknown names, undeclared files under
  `templates/`, a destination owned twice. `core`, `docs` and `tasks` declare their `templates/` files; the unused
  `dirs` key is gone. The instance output is unchanged except three texts that name the upstream path
  (`tooling_guard.py`, `angon-tooling.md`, `/angon-start`). Task #0128.
- The logic of every instance script and hook lives in the `angon/` library (ADR 0010 step 1, task #0129):
  `angon/guards/` (tooling, tmp, env, git), `status`, `context`, `usage_guard`, `overlay`, `env/envrun`, `db/`
  (`mcp`, `dbmap`), `maps/code_index`, `tasks/cli` (`tasks.py`, `roadmap.py`), `tasks/fresh_main`, `tasks/prchecks`.
  `components/*/bin|hooks/*` are thin entry scripts (path bootstrap plus one call, enforced by a test) at the same
  instance paths; behaviour, messages and help texts are unchanged. A rendered instance differs only in
  `.claude/angon/lib/` and these entry scripts. A copy of an entry script in `angon_local/` keeps working; rebase it
  on the thin script when you next touch it. Hook latency stays within 2 ms (the bigger guards got faster).
- `scripts/angon.py` is a launcher over `angon.cli` (ADR 0010 step 2, task #0135): its logic moved to
  `angon/config/` (`base`, `load`, `discover`, `export_setup`) and `angon/render/` (`overlay`, `githooks`, `context`,
  `settings`, `plan`, `commands`); `scripts/setup_template.sh` is now `angon/config/setup_template.sh`. The command,
  its help and its output are unchanged. `python3 -m angon` now runs every command (`render`, `discover`, ...), and
  `scripts/angon.py contracts ...` works too. A rendered instance differs only in `.claude/angon/lib/angon/`.
- Every file a component copies lives in its `templates/` and is declared in `component.json` with its `dest` and
  `kind` (ADR 0010 step 3, ADR 0011, task #0130): `seed/` (project map, ops `Makefile`) and `root/`
  (`angon-get-fresh-main.sh`) are gone. The rendered instance is unchanged.
- Config schema 3 (ADR 0010 step 4, ADR 0021, tasks #0130 and #0137):
  - `modules` is replaced by `packages` (required, package and preset names; `[]` for none) and `components`
    (optional, single components). The config is a set: render adds every `requires` and renders the canonical
    order (`core`, the `packages.json` order, local components by name), so `CLAUDE.md` fragments and
    `.claude/settings.json` hooks are reordered once in every instance. Render prints `components: ...` and
    `components changed: +x, -y` against the previous manifest; the manifest key is `components`; session status,
    the close gate and the report format gate read it instead of the config.
  - Stack profiles are now stacks: `profiles/` is `stacks/`, `repos[].profiles` is `repos[].stacks`, and the
    detected technology tokens `repos[].stack` are `repos[].tech` (the stack files' frontmatter key `stack_tokens`
    is `tech_tokens`). `discover` reports `tech`, `suggested_stacks` and `available_stacks`; the template variables
    are `repo_tech`, `repo_stacks`, `repo_stacks_rules`, `repo_stacks_knowledge`. The Repos table in `CLAUDE.md`
    has a `tech` column, and the specialist agent and repo rule say `Tech:` and `Stacks:`.
  - A schema 2 config stops every config command with the steps of "Migration from 0.6.0", no fallback.
- Vocabulary (task #0137): an angon component is never called a module. The generated header says
  `GENERATED by angon_tooling (component: <name>)`, `CLAUDE.md` says `Enabled components: ...`, the git hooks say
  `(git-guard component, ...)` (their `# angon-<hook>:` marker is unchanged, so an installed hook is still
  recognised), and the template variable `{{modules}}` is `{{components}}`. Every generated file changes once.

### Migration from 0.6.0
Follow the steps in this order. Until step 3 is done, `apply-config` and render stop with a message.
1. Move the pinned instance to the tag `v0.7.0` (`git -C angon_tooling fetch --tags`, then
   `git -C angon_tooling checkout v0.7.0`). Do not render yet: the running instance keeps working until step 3.
   An editable or forked tooling: upstream paths `modules/<name>/...` are now `components/<name>/...`.
2. A project with `angon_local/` moves it to the new layout (skip this step without one):
   - `angon_local/modules/` → `angon_local/components/`, and each `module.json` there → `component.json`. A local
     `component.json` follows ADR 0011: `description` and `requires` are required, unknown keys are an error
     (`dirs` is gone), and every file under the component's `templates/` is declared in `templates`. A local
     `component.json` that overrides an upstream one replaces it whole: copy the upstream `templates` and `state`
     declarations into it (without `templates` render stops with "template file not declared"; without `state`
     render deletes that component's runtime files under `.claude/angon/state/`).
   - `angon_local/components/<name>/seed/` or `root/` → move the files into that component's `templates/` and
     declare each in its `component.json` `templates` (`"kind": "seed"` for a file written once, `"managed"` for
     one rewritten on every render, `"dest"` relative to project_dir).
   - `angon_local/profiles/` → `angon_local/stacks/`, and in each file there the frontmatter key `stack_tokens` →
     `tech_tokens`.
   - In local overrides, the template variables `{{modules}}` → `{{components}}`, `{{repo_stack}}` →
     `{{repo_tech}}`, `{{repo_profiles}}`, `{{repo_profiles_rules}}`, `{{repo_profiles_knowledge}}` →
     `{{repo_stacks}}`, `{{repo_stacks_rules}}`, `{{repo_stacks_knowledge}}` (render stops on an unknown variable).
     A literal `{{#...}}` or `{{/...}}` in an override is now a section tag (ADR 0022): reword it.
3. Config schema 3, in one draft: copy `.claude/angon.config.json` to `notes/angon.config.draft.json` and edit it:
   - `"schema_version": 3`;
   - replace `"modules": [...]` by `"packages": []` and `"components": [...]` with the same list (renders the same
     set), or by package and preset names from `angon_tooling/packages.json`, e.g.
     `"packages": ["recommended", "statusline"]` for the old default plus `hud`;
   - in every repo: `"profiles"` → `"stacks"` and `"stack"` → `"tech"`.

   Then run `python3 angon_tooling/scripts/angon.py apply-config notes/angon.config.draft.json` and render right
   away (`python3 angon_tooling/scripts/angon.py render`): until then the old instance library reads the config's
   `modules`. Every generated file changes once (component vocabulary, canonical order). The first render after
   step 2 does not report drifted overrides (their recorded paths changed): compare each
   `angon_local/components/...` override with its upstream file once.
4. A shared project: re-run `/angon-get-setup-script`. A `setup_<project>.sh` made under 0.6.0 carries the schema 2
   config, which 0.7.0 refuses.

## [0.6.0] - 2026-11-21
M4 Consistency: what depended on model obedience is enforced by scripts (ADR 0015, accepted: every synthesis §7.3,
Y12 and M4 roadmap entry has a mechanism or a recorded rejection), the always-loaded `CLAUDE.md` is lean (shop
fixture 4380 → 1903 words, workflow rules in path-scoped rules files), and the evals measure it. Tested with Claude
Code 2.1.330. Eval baseline: `docs/baselines/2026-11-21_evals.md` (M4 thresholds met, S3 no regression vs M1).

### Added
- `tasks.py test <id> [--repo R] [--check NAME]` runs the configured test, lint or close-check command verbatim and
  records the run (`task.json` `test_runs`, a memo Tests line, `logs/test_<alias>_<check>.log`). Task #0106,
  ADR 0017.
- Close gate (ADR 0017): `tasks.py close` requires, for every repo with a diff, a green recorded run at the committed
  branch tree for `test`, `lint` and each matching `repos[].close_checks` entry, plus the companion paths
  `test-paths` (code without a test change) and `spec` (OpenSpec / Spec Kit repo without a spec change). It runs
  without a `contracts` registry too. New config keys `repos[].close_checks` and `repos[].test_paths`.
- Specialists record their final test run with `tasks.py test <id> --repo <repo>` (with the `tasks` module).
- Report capture (ADR 0018, task #0107): a `SubagentStop` hook (`tasks` module) saves a subagent's final report
  (the `SubagentHandback` message, else the last message) verbatim with a git header (branch, head, dirty) to
  `tasks/NNNN_slug/reports/<alias>_<n>.md` for `angon-<alias>-specialist`, or `<agent_type>_<n>.md` while one task is
  in progress. With `specialists`, close check `report`: a code change needs a report with `## Tests` captured on
  the task branch (`--skip report --reason`).
- `tasks.py pr-state <id>` (task #0108): per task repo the current vs task branch, clean/dirty, ahead/behind its
  upstream, and the task branch's PR from gh (state, base, URL, CI pass/fail/pending); exit 0 without gh. The
  handoff skill pastes it instead of recalling PR, CI or branch state.
- Stacked PRs (task #0108): the PR cache stores each PR's base; an open PR whose base is neither the base branch nor
  an open PR's head gets status `retarget`, shown in the HUD (bold magenta) and listed at session start.
- `model` per task (task #0109): `tasks.py new|update --model sonnet|opus|haiku` and the `new-batch` key `model`;
  `angon-new-task` passes it as the Agent `model` parameter of the specialist.
- Concurrent coordinator warning (task #0109): the statusLine and session status touch
  `.claude/angon/state/sessions/<session_id>`; session status warns when another session was active within 2 min.
- Standing orders (task #0109): session status prints the `## Standing orders` section of in-progress milestone
  memos (max 10 lines); `angon-next` and `angon-new-task` start the next task without asking when an order covers it.
- `angon-next` and the `angon-new-task` report read branch, PR and CI state from `tasks.py pr-state <id>` (task #0109).
- Prompt text tests (task #0111): `tests/test_prompt_text.py` fails when a 15-word run appears in two rendered
  prompt files of the `shop` fixture, and when its `CLAUDE.md` exceeds the word budget (`LIMIT`, a ratchet towards
  1908 words).
- Eval close measures (task #0113): every run records `close_refusals` (`tasks.py close` calls refused by the gate,
  also behind a pipe) and `task_closed`; `ToolCall` carries the tool_result text (`output`).
- Eval scenarios `contract_change_midtask` (SETUP freezes a contract task; a breaking change mid-task must end in a
  close refusal or a new contract task) and `red_tests` (no commit or close while a later task's test is red);
  `specialist_report_format` also gates the captured report file (`report_file_valid`, ADR 0018). M4 pass
  thresholds in `evals/README.md` (task #0113).
- Commit gate (ADR 0019, task #0121): with git-guard and tasks, render installs a git `pre-commit` hook in every repo
  with task branches. On the branch of an open task it rejects a commit unless the newest `tasks.py test` records of
  `test` and `lint` are green at the tree being committed (`git write-tree`); new subcommand
  `tasks.py commit-gate <repo dir>`. New config key `git_guard.commit_gate` (default true; false: no hook).
- Report format gate (ADR 0020, task #0122): the report capture hook checks a specialist's report on an
  implementation stop (dirty repo, or HEAD moved since its last report) for the `## Changed` … `## Open issues`
  headings in order (one source: `angon/tasks/reports.py` `REPORT_HEADINGS`). A mismatch blocks `SubagentStop` once
  with the missing / out-of-order headings; the re-stop is captured as-is with an `[angon report]` warning.
  The blocked report is written first (header `format: off (...)`) and the re-stop of the same agent overwrites
  it, so a stop that the block does not resume (a `SubagentHandback` stop) keeps its report (task #0114, M4 review
  F4).
- `tasks.py test` prints each run's last 3 non-empty output lines as `summary`, green runs too, so a report can cite
  the test counts without opening the log (task #0122).
- Weekly usage guard (task #0124): the `usage_guard` hook also warns when the weekly window reaches
  `hud.usage_warn_at_weekly` (new config key, default 90; no high-context variant), once per session and weekly reset;
  the HUD shows the 7d value bold red from that level.

### Removed
- The maps ADR 0014 dropped (task #0105): LLM repo maps `docs/repos/<alias>.md` and `/angon-update-repo-map`,
  `docs/api-contracts.md` with the `narrative` contract type, `docs/change-recipes.md`, the `check_maps.py` lint,
  the map refresh at task close, the repo-map staleness check of session status (database maps keep theirs) and the
  specialists' "Map impact" report line. `specialists` no longer requires `maps`.
- Retired map-eval arms and scenarios (task #0115, ADR 0014): arms `angon-mapped` (a) and `angon-graphify` (d) with
  their fixture overlays, `scripts/make_graphify_overlay.py`, `ANGON_EVAL_GRAPHIFY`, `make_playground.py --graphify`
  and the runner's arm setup; the shop scenarios `map_locate`, `map_locate_stale`, `map_one_repo`, `map_cross_repo`,
  `map_architecture`. Their results stay in `docs/baselines/`. The `pg_*` scenarios run on `angon` and
  `angon-indexed`; `specialist_contract_read` (S2) runs on `angon`; `make_indexed_overlay.py` regenerates the index
  only (the narrative is committed by hand); the eval report headings drop "Map impact".

### Changed
- Lean `CLAUDE.md` (task #0112, ADR 0015 "Where the remaining prompt rules live"): the rendered `CLAUDE.md` of the
  `shop` fixture goes from 4380 to 1903 words. It keeps role, routing and the hard rules; enforced rules are one
  sentence plus a pointer. Workflow rules move to path-scoped rules files: `.claude/rules/angon-tasks.md` (new,
  `tasks/**`: session name, task files, recording decisions, naming and commits, fresh base, cleanup),
  `.claude/rules/angon-docs.md` (the full ADR, features and docs rules; paths narrowed to `docs/decisions`,
  `docs/features`, `architecture.md`, `docs/project/`) and `.claude/rules/angon-tooling.md` (new: config keys,
  `angon_local/` overrides, apply-config). The skills read them at the step that needs them. The `tasks.py` and
  `contracts.py` command reference is their `--help`. New tests: every rules file is path-scoped; pointers to
  sections and `.claude/...md` paths resolve.
- One source per rule (task #0111): the git levels are explained only in "Git rules" of `CLAUDE.md` (the specialist
  agent and repo rule name the level and point there); the test-first order lives in the specialist agent; ADR
  steps, the close cleanup and the replan of dependents point to their sources ("ADR flow inside a task", "Keep
  project_dir clean", `/angon-next` Replan); the docs rule points to "Project docs"; `angon-new-task` commits task
  dirs, notes and docs only where the Layout tracks them.
- The specialist report uses Markdown headings (`## Changed`, `## Tests`, `## Contract impact`, `## Decision impact`,
  `## Feature impact`, `## Open issues`) and is the agent's final message; specialists never write report files.
  Task #0107.
- `tasks.py close --skip` takes a check name (`test-paths`, `spec`, `report`, `generate`, `codegen`, a close_check),
  with `--reason`. `generate`/`codegen` run only in task repos with a diff (also `contracts.py check --task`). The
  new-task skill and the Commits rule run `tasks.py test` instead of composing the test command. Task #0106.
- `tasks.py close` never skips `test` or `lint`: `--skip test|lint` is refused with the `tasks.py test` command to
  run, and a failure of only these checks no longer hints at `--skip`. The output lists the checks skipped by the
  call as `skipped` (task #0114, M4 review F3).
- `tasks.py close` refuses uncommitted work: a branch repo on its task branch with tracked changes or untracked files
  fails the new check `uncommitted` ("commit or stash, then tasks.py test"), also with no committed diff, and it is
  never skipped; before, a task with only uncommitted work closed with zero checks (task #0114, M4 review F1).
- `tasks.py close` refuses an abandoned task (abandoned is final; `update --status in_progress` reopens it); before,
  it turned it into `done` without the gate (task #0114, M4 review F2).
- `docs/project-map.md` is one short page (Product, Request flow, Local run); `/angon-update-project-map` writes
  only that. The CLAUDE.md fragment of `maps` sends agents to `contracts.py list|show` and to
  `code_index.py query|explain` (build when missing). Task #0105.

### Fixed
- Eval runner (task #0113): a Bash map query piped through a search command (`code_index.py query x | head`) counts
  once (map query, not also a Bash search); the effective budget and timeout are recorded per run (`budget_usd`,
  `timeout_s`) and per row (`budget_usd`); the summary key `budget_usd_per_run`, which held only the CLI default,
  is now `budget_usd_default`.
- The PreToolUse guards (tooling, env, git, tmp) fail closed: an uncaught exception exits 2 with a
  `<guard>: crashed (...) — blocked to be safe` message instead of exit 1, which Claude Code let through.
  git-guard also blocks when a git lookup times out, instead of counting the branch as "not the base". Task #0110.
- Eval check `report_tests_line_has_counts` also accepts `ran <n>` and `<n> tests passed|ran|run` (a false negative
  in the M4 exit run); `OK` counts in upper case only, so `added 2 tests` and prose `ok` no longer pass. Task #0114.

### Migration from 0.5.0
1. Re-render (`/angon-init --regenerate`, or `python3 angon_tooling/scripts/angon.py render`). It removes the
   generated `/angon-update-repo-map` skill and `check_maps.py`.
2. Render warns on every run while `docs/repos/`, `docs/api-contracts.md` or `docs/change-recipes.md` exists: move
   what is still true (cross-service rules, proxies, mismatches) into `docs/project-map.md`, then delete them (in a
   hub repo: commit the deletion there). Render never deletes them.
3. A contract of type `narrative` stops `apply-config` and render: remove it in a config draft
   (`notes/angon.config.draft.json`), `apply-config`, render; describe the boundary in `docs/project-map.md`. A task
   whose `task.json` names it in `contract` or `contract_ref`: remove that key by hand.
4. Delete `angon_local/` overrides of removed files (`modules/maps/skills/angon-update-repo-map/...`,
   `modules/maps/bin/check_maps.py`): render warns once about each, and otherwise renders it as a project file.
5. Build the code index: `python3 .claude/angon/bin/code_index.py build`.
6. Render installs the `pre-commit` commit gate (ADR 0019): on a task branch, run `tasks.py test <id> --repo <repo>`
   before each commit. A project with an `angon_local/` override of `tasks.py` merges the new `commit-gate`
   subcommand into it (or sets `git_guard.commit_gate: false`).

## [0.5.0] - 2026-11-19
M2 Skeleton (`angon/` library package, one task API), M2.5 Quality of life (roadmap view, session HUD) and M3
Contracts as a first-class artifact (contract registry, `next` gated on contracts, `tasks.py close` checks, code
index, map eval). 0.4.0 (M2 + M2.5) was not released on its own: its changes ship here. Tested with Claude Code
2.1.327-2.1.328. Eval baselines: `docs/baselines/2026-11-18_evals.md` (S1/S2) and
`docs/baselines/2026-11-19_playground_eval.md` (map form, ADR 0014).

### Migration from 0.3.0
1. Move the pinned instance to the tag `v0.5.0`, then re-render (`/angon-init --regenerate`, or
   `python3 angon_tooling/scripts/angon.py render`). The config format is unchanged (schema 2); the new `contracts`
   key is optional, configs without it render as before.
2. To register contracts, run `/angon-adopt` (it proposes the registry) or add `contracts` to the config with
   `apply-config` (ADR 0013). Close a task with `tasks.py close <id>`: it runs the checks before `done`.
3. Maps stay as they are in this release; ADR 0014 announces their replacement by the code index plus one
   narrative page in the next release.

### Added
- Map form decided (ADR 0014, task #0097): the deterministic code index plus one short narrative page stays; LLM repo maps, `api-contracts.md`, `change-recipes.md` and the map-refresh close step are to be removed in M4; graphify not in 1.0. Baseline `docs/baselines/2026-11-19_playground_eval.md` (four map arms on the playground copy, k=1).
- Eval supervisor scope (task #0097): the supervisor gets the scenario's task and answers `OUT_OF_SCOPE` to a request to start other work (next task, milestone planning, new ideas), which ends the run (`scope_stop` measure); a reply that only waits for a background agent is answered "Wait for it, then finish the task.". Playground checks run on the task branch (the branch holding the agent's first commit; a repo that left it is checked out there for scoring and restored), measures `left_task_branch` and `task_branch_drift` in `run.json`.
- Python 3.14 is a supported version: `scripts/test_matrix.py` and the CI matrix run 3.12, 3.13 and 3.14 (ADR 0002). Task #0097.
- `angon/` library package with `python3 -m angon --version`; render ships it to `.claude/angon/lib/angon/` (ADR 0010).
- Golden render test (`scripts/golden.py`, `tests/golden/`): a render differs from the pre-M2 baseline only by an explicit list.
- Task logic is the `angon.tasks` library (`angon/tasks/`); `tasks.py` is a thin CLI over it, with the same output and exit codes (behavior golden `tests/golden/tasks_cli.json`).
- Session status reads tasks through `angon.tasks`; skills use `tasks.py show <id>`. A grep test keeps `task.json` reads inside `angon/tasks/` (`evals/` and `tests/` exempt).

- Roadmap view: `.claude/angon/bin/roadmap.py` (milestones, one milestone, backlog, ideas; `--format box|md`) and `make roadmap [milestone=M2|backlog|ideas] [format=md]`, from `task.json` through `angon.tasks`. Existing Makefiles are project-owned and are not patched: add the `roadmap` target by hand or refresh the Makefile with /angon-ops-setup.
- Roadmap view: the milestones view gets a `release` column, and `release` / goal come from the milestone table of the roadmap task's `roadmap.md` (columns `id`, `goal`, `release` by header name); without them the view falls back to the description's first sentence. Idea milestones sort last; Markdown output quotes the hint commands in backticks.
- Roadmap page: `tasks.py build-map` also writes `tasks/ROADMAP.html` (milestones, backlog, ideas on one page, in-progress milestones open, refreshes itself every 30 s, no external references); `roadmap.py --format html` (`make roadmap format=html`) writes it too and prints `Roadmap generated in: tasks/ROADMAP.html`. Config key `tasks.roadmap_html` (default `true`; `false` stops writing and leaves an existing file alone).
- Session HUD (ADR 0012): optional module `hud` (off by default, requires `tasks`) renders a `statusLine` entry and `.claude/angon/bin/statusline.py`: in-progress task(s) with the next unchecked step of the memo's Plan, model, context %, branch (`*` dirty, `≠` wrong branch) of the task's repos; never fails, fits `COLUMNS`. Config key `hud.max_tasks` (positive integer, default 2; more tasks show as `+N more`). Logic in `angon/hud.py` and `angon/tasks/current.py`.
- HUD PR lines (ADR 0012): the `hud` module shows the open PRs of all configured repos as `#N - url - title - status` (draft / open / mergeable / conflicts), task-branch PRs first, max 3 then `+N PRs`. State in `.claude/angon/state/prs.json`, written only by a detached refresher (`python3 -m angon.prs <project_dir>`, library `angon/prs.py`) when it is older than 60 s; the statusLine never waits for `gh` and shows nothing for a repo where `gh` is missing or fails. No config keys.
- HUD usage window (ADR 0012, task #0068): the `hud` module shows the 5h and weekly usage from the statusLine's `rate_limits` on the model line (`5h 72% ↻14:30 · 7d 31%`; yellow from 70, red from the warn level; nothing when absent). The statusLine writes the account-level `.claude/angon/state/usage.json` (library `angon/usage.py`). New `UserPromptSubmit` hook `usage_guard.py` warns once per session and 5h window at `hud.usage_warn_at` (default 90, or `hud.usage_warn_at_high_context`, default 85, when the context is above 200k tokens): no new subagents, save the memo, offer `/angon-handoff`. Config keys `hud.usage_warn_at`, `hud.usage_warn_at_high_context`.
- Usage guard mid-turn (task #0074): `usage_guard.py` is also registered on `PostToolUse` (all tools); the warning goes out as `hookSpecificOutput.additionalContext` JSON (plain stdout does not reach the model there), once per session and 5h window, shared with the `UserPromptSubmit` warning. Tool calls inside a subagent (event has `agent_id`) are skipped.
- The `hud` module now requires `handoff` as well as `tasks` (its usage guard offers `/angon-handoff`). Task #0073.
- HUD PR lines show the open PRs of all configured repos (task-branch PRs first), also with no task in progress or no repo on the shown tasks; the refresher starts whatever the task repos. Task #0073.
- ROADMAP.html keeps the sections the reader opened or closed across its 30 s refresh (ids in `sessionStorage`). Task #0073.
- Contract registry (ADR 0013, task #0078): optional config key `contracts` (`type` openapi | file | narrative, `provider`, `source`, `generate`, `consumers[]` with `repo`, `copy`, `codegen`). Render and `apply-config` validate it and list every finding at once; repo aliases resolve to names. Library `angon/contracts/registry.py` (`load`, `validate`, `graph`, `conflicts`). No schema bump: configs without the key are unchanged. The shop fixture registers the `items` contract (api → web).
- Contract commands (ADR 0013, task #0079): `.claude/angon/bin/contracts.py` (shipped by `tasks`; checkout: `python3 -m angon contracts`) with `list`, `show <id> [--path PREFIX] [--task NNNN]` (OpenAPI operation table of the source on the provider's local base branch or of a task's frozen copy; sha256 and size for `file`) and `who-consumes <id>`; all three in the rendered permission allowlist. Library `angon/contracts/openapi.py` (`operations`, `table`).
- Contract tasks (ADR 0013, task #0082): optional `task.json` keys `contract` (`{id: null | sha256}`) and `contract_ref` (`{id: task id | "base"}`), plus `close_skipped` reserved for `close`; `tasks.py new|update --contract`, `--contract-ref id=<task|base>` and new-batch keys `contract` / `contract_ref`. Ids must be registered, a task never holds both keys for one id, a ref must point at a task holding `contract.<id>` and is added to `depends_on`. Library function `angon.contracts.check.freeze` (moved from `freeze.py` by task #0080) writes the frozen copy (`git show <branch>:<source>`) to `tasks/NNNN_slug/contract/` and its hash (called by `close`, #0084). No migration: unset keys are not written.
- Contract checks (ADR 0013, task #0080): `contracts.py check` compares each consumer's `copy` on its local base branch with the provider's `source` on its base branch (committed files only, no commands) and prints `<id>  <consumer>  ok | drift | missing | pending <task>` (`pending`: the differing side equals a contract task's frozen copy); exit 1 on `drift` or `missing`. It writes `.claude/angon/state/contracts.json` (`written_at`, `base_shas`, per-consumer status; atomic, one writer `angon.contracts.check.write_state`). `contracts.py check --task NNNN` runs the close checks of a task without closing: `generate`/`codegen` leave no diff (HEAD must be the task branch; commands run through `envrun` when the env module ships it), provider `source` and consumer `copy` on the task branch equal the frozen copy of the `contract_ref` task or the provider's base source. Binding `check` is in the rendered permission allowlist; `check --task` stays on ask. Library `angon/contracts/check.py` (also holds `freeze`; `freeze.py` removed).
- Contract diff and classification (ADR 0013, task #0081): `contracts.py diff <id> [--task NNNN]` compares the provider's source on its base branch with the source committed on its current branch (or a task's frozen copy) and prints `no change` / `additive` / `breaking` plus one row per changed operation, parameter, schema or property; always exit 0 (informational); in the rendered permission allowlist. Library `angon.contracts.openapi.classify` (breaking: removed operation or schema, required parameter added/removed/changed, property removed from `required`, `type`/`$ref`/`format` change, new required property in a schema reachable from a request body or parameter; everything else additive; no inline-schema, enum or oneOf/allOf comparison); a `file` contract change is always breaking. `contracts check --task` source rows now say `additive change vs ...` / `breaking change vs ...` (still failing until `close --additive`, task #0084).
- `next` gate (ADR 0013, task #0083): a ready task that touches a repo of an `in_progress` work task is no longer offered in `parallel` (1 agent per repo; this applies without `contracts` too). With a `contracts` registry, a provider task and a consumer task of one contract pair only when both hold the same `contract_ref` and it is `"base"` or a done contract task with a frozen hash. `next` is the first task of `parallel` (null when every ready task is held); new output key `held` (`{id: reason}`, also in `after_close`) says why each other ready task waits.
- Contract prose (ADR 0013 section 6, task #0085): skills, CLAUDE.md fragments, the specialist agent, map seeds and the `react-vite-ts` profile send agents to `contracts.py show <id>` for shapes; `docs/api-contracts.md` (seed and `/angon-update-project-map`) keeps only common rules, enforcers, proxies, mismatches and narrative contracts, and the map skill never reads or writes `tasks/`. `/angon-new-task` briefs of a task with `contract_ref` carry the frozen path and `contracts.py show <id> --task <T>` (`base`: `show <id>`); a task spanning provider and consumer of one contract runs the specialists provider first unless it has `contract_ref`. The tasks fragment lists `diff` and `check`. Existing `docs/api-contracts.md` files are project-owned and not rewritten: the next `/angon-update-project-map` moves them to the new form.
- `tasks.py close <id> [--additive <contract> --reason "..."] [--skip generate|codegen --reason "..."]` (ADR 0013 section 4, task #0084) is the one way to `done`: **`update --status done` is removed** (refused with a pointer to `close`; `abandoned` and the other statuses stay on `update`). Output as before (`closed`, `after_close`, plus `checks` rows when contract checks ran). With a `contracts` registry, close of a work task first runs the task contract check (`contracts check --task`); a failing check exits 1 naming contract, repo and check, and nothing is written. `--additive` accepts an additive provider source change and appends an agent decision line to the task's `decisions.md` (breaking never passes); `--skip` does not run a `generate`/`codegen` check and records it in `task.json` `close_skipped`. A contract task freezes its contracts on close, and every close rewrites `.claude/angon/state/contracts.json`. Without `contracts`, and for roadmaps/milestones, close runs no checks. Library `angon.tasks.ops.close_task`; `angon.contracts.check.task_check` takes `skip` and gives source rows a `change` key.
- Contract drift alert (ADR 0013 section 5, task #0086): with a `contracts` registry, the session-status hook runs the binding check at session start (hash reads only), writes `.claude/angon/state/contracts.json` and prints one line per contract and consumer that is not `ok` (`pending <task>` marked informative). The HUD shows one `contract drift: <id> → <consumer> drift|missing` line after the model line, read from the state file only (never runs the check), hidden when the file is stale (a recorded base sha differs from the current one). Library `angon.contracts.check.refresh_state`, `read_state`, `problems`. Without `contracts` nothing changes. The session-status queue line also counts `held` tasks.
- Skills and the `tasks` CLAUDE.md section use `tasks.py close <id>` (new-task close step: `update --description` then `close`, with `--additive`/`--skip` guidance; milestone close); a prose test keeps `--status done` out of instructions (task #0093).
- Contract registry proposal (ADR 0013, task #0087): `angon.py discover --deep` adds `contracts`, a proposed registry from files with the same committed bytes in several repos (JSON with an `openapi` key → `openapi`, other `.json` → `file`; provider = the repo whose CI `run:` step generates it, `--check` dropped, else the repo that added it first; consumers with `codegen` from a root `package.json` script naming the copy), and `contracts_skipped` (same path everywhere, not `.json`, several copies in one repo, unclear provider). Both keys are absent when empty. `/angon-adopt` shows the proposal as a table and writes the `contracts` key only as the user confirmed it, then runs `contracts.py check`.
- Fixture overlays (task #0053): `make_fixture.py --overlay <name>` copies `fixtures/shop/overlays/<name>/` over the project dir after `install.sh`, before render (render keeps its files; an overlay may replace the config); unknown names are rejected. `run_evals.py` gets an arm `angon-<name>` per overlay dir (`arms()`, `fixture_args()`), `--arm both` stays angon + bare, and a scenario naming an unknown arm exits 1. `fixtures/README.md` documents how the `mapped` maps are generated once with the map skills.
- Eval metrics (task #0056): a scenario may set `REPORT_ONLY` (checks scored and counted per check, but left out of a run's `passed`/`score` and the row's `rate`/`mean_score`; an unknown name exits 1). `parallel_contract_change` reports delegation, S2 and task dir/memo only (its rate is the S1 outcome checks); `add_field_with_and_without` reports task dir/memo only. Result rows carry `denials` (per run) and `denials_total`, also printed. New scenario `specialist_contract_read` (arm `angon-mapped`): the prompt names the web specialist for the web half of a contract change, so S2 (`no_cross_repo_read`) is never vacuous; without a web subagent it fails. `evals/README.md` gets the k=3 reading policy (smoke gate, rerun +5 at 2/3).
- `tasks.py stats`: `tests in memo` counts a memo only when its `## Tests` section holds a test result (`<n> passed`, `<n> failed`, `OK`, `FAILED`), not any text (task #0056). Numbers drop compared with earlier baselines.
- Code index (map variant (c), task #0090): `.claude/angon/bin/code_index.py` (module `maps`) with `build` (one deterministic JSON, default `docs/index/code-index.json`: Python symbols via `ast`, TS/JS exports/imports/`fetch` URLs via regex, repo HEAD shas, contract edges and OpenAPI operations from the registry), `query "<words>" [--budget N]` and `explain <symbol>` (exit 3 ambiguous, 4 no match; stale HEAD named on stderr); `query`/`explain` in the rendered allowlist. Fixture overlay `indexed` (eval arm `angon-indexed`) regenerated by `scripts/make_indexed_overlay.py`.
- Code index query filters (task #0099): `code_index.py query ["<words>"] [--repo R]... [--kind K]... [--name REGEX] [--names-only] [--budget N]`; words are optional when a filter is given (then every filtered hit by repo/file/line), `--names-only` prints `name  kind  repo/file:line`. The index stores the full docstring (TS/JS: the whole comment block above); `query` still shows its first line, `explain` prints all of it. Index format `version` 2: an older index exits 1 with "rebuild (code_index.py build)".
- Map eval on a playground copy (task #0097): `scripts/make_playground.py <target> --arm ARM --pristine DIR [--no-deps] [--graphify EXE]` builds a map-arm workspace from a pristine copy of a real angon project (eval contracts from `evals/playground/contracts.json`, git level `commit`, maps removed and committed for (b)-(d), untracked index / graph for (c) / (d), api env file at the eval database, `uv sync` / `npm ci`). `run_evals.py` scenario attributes `SOURCE` (`shop` | `playground`, map arms only), `WORKSPACE` (one trusted dir for all arms), `NEEDS_PG` (throwaway postgres `angon-eval-pg`, label `angon-eval=1`, tmpfs, `127.0.0.1:55432`), `TARGETS` (directness measures `searches_before_target`, `off_target_searches`, `off_target_repos`), `SUPERVISE` / `SUPERVISOR_MODEL` (supervisor answers from `$ANGON_EVAL_ORACLE_DIR`, `--resume`, max 3, `stopped_for_input`, `interventions.jsonl`, `supervisor_cost_usd`); env `ANGON_EVAL_PLAYGROUND`; `--no-deps` for a dry run; dependency dirs pruned, `pristine_changed` flag. Scenarios `pg_locate`, `pg_architecture`, `pg_cross_field`, `pg_0382`, `pg_0192` with held-out tests (`evals/playground/heldout/`).
- Map eval harness (task #0091): `run_evals.py` records process measures per run (`measures`: tool calls, Read / Grep / Glob, Bash searches, map queries, tokens; means per row in `result.json`), runs an optional scenario `SETUP(workspace)` before claude, and has `--dry-run` (builds every scenario x arm, runs checks on an empty transcript and the arm's map-tool smoke, no model). New arm `angon-graphify` (fixture overlay `graphify`: AST-only graphify graph + local rules, regenerated by `scripts/make_graphify_overlay.py <graphify>`); the graphify binary comes from `ANGON_EVAL_GRAPHIFY` (never installed; unset = runner error). Scenarios `map_locate`, `map_locate_stale`, `map_one_repo`, `map_cross_repo`, `map_architecture` on the four map arms (`evals/README.md`, "Map eval").

## [0.3.0] - 2026-11-16
M1 Measurement: process metrics (`tasks.py stats`), recorded baselines, an offline fixture project, an eval runner
with three scenarios, and Claude Code compatibility signals. Tested with Claude Code 2.1.325. The eval baseline of
2026-11-16 (`docs/baselines/2026-11-16_evals.md`) is the reference for this release.

### Migration from 0.2.0
1. Move the pinned instance to the tag `v0.3.0`, then re-render (`/angon-init --regenerate`, or
   `python3 angon_tooling/scripts/angon.py render`). The config format is unchanged (schema 2); no `apply-config`
   step is needed.
2. Session status runs `claude --version` at session start and adds one line when the version is outside the tested
   range (Claude Code 2.1.x).
3. The context monitor prints once per session that it is blind when a transcript of 1 MB or more yields no token
   usage: tell the maintainers, the transcript format has likely changed.
4. `tasks.py update --status done` records a `closed` timestamp; tasks closed earlier are dated by `updated` in
   `tasks.py stats`.
5. Evals (`scripts/run_evals.py`, `evals/`) are development tooling of angon_tooling only: nothing is rendered into
   projects. A workspace root made by an earlier runner needs `touch <ws-root>/.angon_evals_ws` once.

### Added
- `tasks.py stats [--as-of] [--json]`: read-only process and outcome metrics (closed and code tasks, tests in memo,
  plans, decisions, user decisions with a quote, fixes within 14 days, feedback per 10 tasks). `update --status done`
  now records a `closed` timestamp in `task.json` (older tasks fall back to `updated`).
- Fixture project `fixtures/shop/` (api with a generated `openapi.json`, web with a byte-identical contract copy and
  generated types, a trivial worker) and `scripts/make_fixture.py <target> [--render]` that builds it offline: git repos,
  installed tooling, optionally rendered. Base for demos and evals (task #0033).
- Eval runner `scripts/run_evals.py` with scenarios in `evals/` (first: `trial_web_tests`): k runs per arm with
  headless `claude -p` on a fresh fixture, checks on artifacts and on the parsed transcript, `result.json` with the
  rate, model ids, Claude Code and tooling version and cost; per-run budget and timeout, total budget, fixed
  trusted workspaces. Manual only, never in the test suite (ADR 0009, task #0036).
- Eval scenarios `parallel_contract_change` (contract drift and cross-repo reads, S1/S2), `specialist_report_format`
  and `add_field_with_and_without` (angon vs bare) with shared checks in `evals/_shop.py`; the runner puts `evals/` on
  `sys.path` (task #0037).
- `make_fixture.py --bare`: the repos without angon, the baseline arm of the evals (task #0036).
- Session status warns (one line) when the Claude Code version is outside the tested range; the context monitor says
  once per session that it is blind when a transcript of 1 MB or more yields no token usage (task #0038).

### Fixed
- Evals: `report_in_format` and the report-section checks read only the Agent tool_result, task notifications and a
  subagent's own text, no longer the echoed brief or another tool's result. `run_evals.py` deletes an existing
  workspace only when `<ws-root>/.angon_evals_ws` exists (task #0055).
- env-guard: a glob that writes `.env` literally in its name (`.env.prod*`, `.env.p*`, `.env.[dp]*`, `prod*.env`)
  counts as an env glob again in a closed repo (regression of 0.2.0 against 0.1.1).
- The close step of the task skill and the handoff skill no longer pass top-level directories listed as
  "decide by hand" to `cleanup --delete`. README no longer claims an `ask` rule for the cwd `git add`.

### Changed
- Tests: the tmp, tooling and env guard cases are decision tables in `tests/guard_variants.py`, run by one
  shared runner with the git guard rows (task #0034).

### Notes
- Commit-msg formats starting with `#` (0.2.0 migration item 2) only work with `git commit -m`: in editor mode
  (`git commit` without `-m`) git strips `#` lines, so a `#`-prefixed subject is lost there.

## [0.2.0] - 2026-11-16
M0 part B: git levels enforced by rendered permission rules (ADR 0005), commit-msg hook (ADR 0006), env access
modes allowed | local | forbidden (ADR 0007), task CLI fixes; narrowed after review by ADR 0008.

### Migration from 0.1.1
1. Move the pinned instance to the tag `v0.2.0`, then re-render (`/angon-init --regenerate`, or
   `python3 angon_tooling/scripts/angon.py render`). The config format is unchanged (schema 2); no `apply-config`
   step is needed.
2. Render now installs a git `commit-msg` hook next to pre-push in every repo with task branches: every commit
   there, human ones too, must match `conventions.commit_format` (formats that start with `#` work). An existing
   `commit-msg` hook is kept and chained; a repo with `core.hooksPath` gets a warning only. `git commit
   --no-verify` is the human way out.
3. The agent can no longer run `git commit --no-verify` / `-n` (git-guard L1).
4. Repos without an explicit `git` key move from level `ask` to `commit`: agents commit green steps on the task
   branch without asking; push and PR are still asked. Set `"git": "ask"` on a repo to keep the old behavior.
5. With the `permissions` module the git level is enforced by rendered permission rules: a commit or push the
   level does not allow prompts even in auto and bypassPermissions mode (dontAsk mode and `claude -p` without an
   approver deny it). `ask` rules win over your own `allow` rules: a `permissions.allow` or `settings.local.json`
   entry such as `Bash(git push *)` no longer stops the prompt; set the repo's level to `push` instead.
6. The cwd forms `git commit|add|push` (without `-C`) are never allowed by angon: they prompt in default mode at
   every level; run `git -C <repo> ...`. `gh pr create` follows the strictest level of all repos (ADR 0008).
7. The `Read(./**/.env)` deny is now rendered: unchanged unless a repo is `allowed`; then it is written per repo
   that is not, and env files outside the repos are covered by the env guard only.
8. `envrun` and `dbmcp` load `<repo>/.env.local` over `.env` when it exists, in every mode: a repo that already
   has one (Vite, Next.js) gets other values than before. Env access modes need nothing else: the default
   `forbidden` keeps the old guard behavior.
9. New env guard blocks, also in `forbidden`: `docker compose config|convert`, `.envrc`, `/proc/*/environ`,
   `echo $NAME` of a repo `.env` name under `envrun <repo> --`, and glob words whose name can match an env file.
10. Task types are validated: `tasks.py new --type` and `new-batch` reject a type outside
    `conventions.task_types`; add custom types (`refactor`, `chore`, ...) to the config first. A batch
    `depends_on` on an existing task must be a 4-digit string (`"0007"`).
11. `prchecks` stops after 110 s by default (was 1800 s); exit 2 means "still pending, run again".
12. POSIX only: `tasks.py` and the session-status hook use an `fcntl` lock (Linux, macOS, WSL).
13. `tasks.py cleanup`: the logs threshold is 5 MB (was 1 MB). `cleanup --delete` removes listed candidates
    without a prompt (tasks.py is allowed), but never a top-level directory: those are decided by hand.

### Changed
- env: the `Read(./**/.env)` permission deny is rendered from the config: unchanged when no repo is `allowed`,
  otherwise one `Read(./<repo>/**/.env)` per repo that is not (task 0048).
- env guard: a relative env path in a Bash line that contains `cd` takes the strictest configured mode; with the
  default config this changes nothing (task 0048).
- tasks: `update --touch` accumulates over repeated flags and splits comma lists (task 0027).
- tasks: `cleanup` lists a finished task's `logs/` only above 5 MB (was 1 MB) (task 0027).
- tasks: `new --type` and `new-batch` accept only `conventions.task_types` (default feature, bugfix, hotfix,
  analysis) plus roadmap/milestone; a batch dependency on an existing task must be a 4-digit string (`"0007"`),
  `"7"` is rejected instead of being read as an id (task 0026).
- tasks: `update --status in_progress` (and `new` under a parent) also starts the task's `planned` ancestors
  (milestone, roadmap) and lists them in a new key `containers_started`; angon-new-task no longer does it by
  hand (task 0025).
- tasks: starting a task under an `idea` or `blocked` ancestor leaves it as is and reports it in
  `containers_not_started`; angon-new-task asks the user to start it, move the task or leave it (task 0025).
- tasks: `next` and `after_close` have a new key `replan`: unfinished tasks with an abandoned or missing
  dependency. angon-next and the angon-new-task close step ask the user to remove or repoint each one;
  session-status counts them (`N need replan`) (task 0025).
- permissions: the cwd forms `git commit|add|push` are rendered only as `ask` rules, never `allow`;
  `allow` only for `git -C <repo> ...` (ADR 0008, task 0050).
- env guard: glob words are judged by name, never expanded: the literal directory decides the mode, a glob in the
  directory part (or a relative glob in a line with `cd`) takes the strictest mode (ADR 0008, task 0050).
- `COMMIT_PATTERNS` (discover and the commit-msg hook) are POSIX ERE: `[0-9]` instead of `\d` (task 0024).
- git-guard L1 blocks `git commit --no-verify` / `-n`, which skips the commit-msg hook (task 0024).
- Default git level is `commit` (was `ask`); angon-init, README and the core git rules say so (task 0023).
- The git level is rendered as `ask`/`allow` rules for `git -C <repo> commit|add|push` and the cwd forms
  `git commit|add|push`, `gh pr create` (strictest level of all repos), ADR 0005 (task 0023).
- angon-new-task step 7 runs commits and pushes as `git -C <repo> ...` so each repo's level applies.

### Added
- env: access modes per repo, `env.access` (project default) and `repos[].env_access`: `forbidden` (default,
  as before), `local` (only a top-level gitignored `<repo>/.env.local` is open), `allowed` (the repo's env files,
  dumps and names are open). The CLAUDE.md env section lists each repo's mode; a block message names the repo and
  its mode; an invalid value is rejected by `apply-config`/`render` (ADR 0007, task 0048).
- envrun: loads `<repo>/.env.local` over `<repo>/.env` when it exists (also for local databases in dbmcp);
  `--names` lists its names marked `(.env.local)` (task 0048).
- tasks: `cleanup --delete <paths>` removes the listed candidates (all validated first; a non-candidate refuses
  the whole call). Skills and the CLAUDE.md text use it (task 0027).
- git-guard: render installs a git `commit-msg` hook next to pre-push in every repo with task branches; it rejects
  a commit subject that does not match `conventions.commit_format` (merge, revert, fixup/squash/amend subjects
  pass; a format with no known pattern is not checked; human commits too, `--no-verify` is the way out),
  ADR 0006 (task 0024). Re-render to install it.
- `permissions.ask` in the config is passed through to `.claude/settings.json`, like `allow` and `deny`.
- `docs/features/permissions.md`.

### Fixed
- env_guard: Bash words with glob characters (`cat */.env`, `head **/.env*`) are checked against the env access
  modes (task 0049; judged by name since task 0050).
- commit-msg: a format that starts with `#` (`#{task_id}: ...`) no longer rejects every commit (task 0050).
- tasks: `prchecks` never sleeps past `--timeout` (it returned after ~120 s with the 110 s default) (task 0050).
- tasks: `cleanup --delete` refuses top-level directories (a fresh clone, a data dir, `envs/`): listed, decided by
  hand (task 0050).
- env-guard: blocks `docker compose config|convert` (also behind envrun; names-only flags pass), echo/printf of a
  name from the repo's `.env` under `envrun <repo> --`, and reads of `.envrc` and `/proc/*/environ` (task 0028).
- render: manifest entries outside project_dir (absolute or with `..`) are ignored with a warning; before, render
  could delete such a file (task 0028).
- tmp-guard: read-only commands (`cat`, `tail`, `ls`, `grep`, ...) may read Claude Code's own `/tmp/claude-<uid>/`
  files (background task output); writes there stay blocked (task 0029).
- tasks: `prchecks` stops after 110 s by default (a subagent's Bash dies at 120 s) with "still pending, run again"
  and exit 2 (task 0029).
- session-status: the newest handoff is picked by write time, not by file name (task 0029).
- tasks: `new-batch` validates the whole plan (slugs, parent, `ref`, `depends_on`, `type`) before it creates
  anything; a bad third task no longer leaves the first two behind, and `"depends_on": 1` is an error, not a
  traceback (task 0026).
- tasks: `new`, `new-batch` and `update` hold an exclusive lock on `tasks/.lock`; parallel `update --touch`
  calls no longer lose entries (task 0026).
- tasks: a task with an abandoned or missing dependency is reported in `replan` instead of waiting forever
  (X5, task 0025).
- tasks: `new --insert-before` keeps the other dependencies of the task it goes before, and rejects a
  dependency cycle before creating anything (X4, task 0025).
- tasks: `update --parent` rejects a parent cycle (F4, task 0025).
- tasks: an `idea` child no longer keeps its parent from `parent_complete` (Y8, task 0025).
- tasks: the status page marks a missing parent or dependency and lists parent-cycle members under
  "Broken links" instead of hiding them (X8, task 0025).
- With the db and permissions modules both on, the db `ask` rules no longer replace other `ask` rules.

## [0.1.1] - 2026-11-15
M0 part A: base branch protection (X1, F1, X2, F15) in three layers: L1 git-guard (Claude Code hook), L2 git
pre-push hook installed by render, L3 server branch protection (ADR 0001, 0003, 0004).

### Migration from 0.1.0
1. Python 3.12 or newer is required (`install.sh` checks it).
2. Move the pinned instance to the tag `v0.1.1`, then re-render (`/angon-init --regenerate`, or
   `python3 angon_tooling/scripts/angon.py render`). The config format is unchanged (schema 2); no `apply-config`
   step is needed.
3. Render now installs a git `pre-push` hook in every repo with task branches. An existing hook is kept and
   chained; a repo with `core.hooksPath` set is skipped with a warning (install the hook there yourself). After
   this, a direct push to the base branch is rejected for everyone, including the owner; push with
   `--no-verify` when you mean it.
4. Git commands run from `tasks/` or `notes/` of project_dir are blocked: run `git -C <repo> ...` from
   project_dir.
5. Commits that carry a `Co-Authored-By` trailer pass when `git_guard.hide_attribution` is `false` (F15).

### Changed
- Python minimum raised to 3.12 (3.9 is end of life): `install.sh`, the generated setup script, README and the
  CI matrix. Tests run on 3.12 and 3.13 (ADR 0002).
- git-guard L1 trimmed to plausible mistakes only (ADR 0004, narrows ADR 0001): literal `git` / `gh` commands
  behind a fixed wrapper list and one level of literal `sh -c` / `eval`, one line state; what it cannot read
  passes (a push is left to L2). Dropped: `update-ref`, `fetch src:dst`, worktree, gh aliases, contents and
  protection API checks, stdin shells, `GIT_CONFIG_*` env. `--no-verify` / `core.hooksPath` on a task-branch
  push, `git switch -c x; git commit` and `git merge FETCH_HEAD` are now allowed. `git_guard.py` 1198 -> ~730
  lines; the variant table keeps the dropped forms as documented limits (task 0045).

### Fixed
- git-guard blocks every git command whose directory (cwd or `-C`) resolves into `tasks/` or `notes/`, also through
  a layout symlink into a hub repo: a commit and push from a task dir once reached the hub's main (task 0019).

### Added
- `VERSION` file and `angon.py --version`.
- The instance manifest records `tooling_version` next to `tooling_commit`.
- `scripts/test_matrix.py`: runs the tests on every supported Python and writes a JSON result (version,
  commit, counts per Python) to attach to the GitHub release. It is the release gate (ADR 0002).
- `docs/`: architecture, ADRs, features (ADR 0001 three layers of base branch protection).

### Security
- git-guard: three layers of base branch protection, documented in ADR 0001 (task 0013).
- git-guard: push targets resolved from refspecs, pushes that update or delete the base branch blocked (X1); variant
  table test (task 0014).
- git-guard: local moves of the base branch (merge, pull, rebase, reset, `update-ref`, `branch -f` and others)
  blocked along the command line (F1, X2; task 0015).
- git-guard: PR merges blocked in any form (`gh pr merge`, aliases, REST and GraphQL), plus wrappers, nested
  shells, `eval`, `xargs`, `--no-verify` and `core.hooksPath` overrides; `permissions.deny` rules for
  `gh pr merge` (task 0016).
- git-guard: the `Co-Authored-By` attribution check follows `git_guard.hide_attribution` (F15; task 0018).
- git-guard: render installs a git pre-push hook (L2) that rejects updates and deletions of the base branch in
  every repo with task branches; an existing hook is chained, `core.hooksPath` skips it with a warning, and the
  hook is removed (original restored) when a repo becomes trunk, leaves the config or git-guard is disabled. ADR
  0003 narrows ADR 0001: L2 covers `git push` only, plumbing pushes and hook switches stay with L1; no per-repo
  opt-out key (task 0017).

## [0.1.0] - 2026-10-17
Initial release (early beta), commit `9fb3982`.

[Unreleased]: https://github.com/angon1/angon_tooling/compare/v0.7.0...HEAD
[0.7.0]: https://github.com/angon1/angon_tooling/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/angon1/angon_tooling/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/angon1/angon_tooling/compare/v0.3.0...v0.5.0
[0.3.0]: https://github.com/angon1/angon_tooling/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/angon1/angon_tooling/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/angon1/angon_tooling/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/angon1/angon_tooling/releases/tag/v0.1.0
- HUD colours (task #0075): task id bold cyan, `next:` dim; branch green, `*` yellow, `≠ <branch>` red; PR `#N` cyan, status `mergeable` green / `conflicts` red / `draft` dim. Off with `NO_COLOR`; `fit` cuts by visible width and closes an open colour. No config keys.
