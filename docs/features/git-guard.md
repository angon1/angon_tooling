# git-guard

## Purpose
Two layers that keep the project's git rules (ADR 0001, narrowed by ADR 0003 and ADR 0004):
- **L1**: a PreToolUse hook on Bash that stops an agent from breaking the rules by accident. It is an accident
  guard, not a security boundary: it covers plausible mistakes, and what it cannot read passes (ADR 0004). The
  command variants it is tested against, and its documented limits, live in `tests/guard_variants.py`.
- **L2**: a git `pre-push` hook that render installs into `.git/hooks` of every repo with task branches. Git hands
  it the refs a push updates, so it rejects a `git push` to the base branch however the push was started.
- **commit-msg**: a git hook render installs next to pre-push. Git hands it the final commit message, so it checks
  the subject against `conventions.commit_format` however the message was written, on task branches only
  (ADR 0006, amended by task #0154).

## Requirements

### Requirement: Attribution check follows the config
The guard SHALL block a commit whose message carries a Claude/Anthropic `Co-Authored-By` trailer only while
`git_guard.hide_attribution` is true or unset.
Refs: task #0018

#### Scenario: attribution hidden (default)
- **GIVEN** a project whose config has no `git_guard.hide_attribution` key, or has it set to true
- **WHEN** the agent runs `git commit` with a Claude `Co-Authored-By` trailer in `-m` or in the `-F` file
- **THEN** the guard blocks the command and names the trailer as the reason

#### Scenario: attribution allowed
- **GIVEN** a project whose config sets `git_guard.hide_attribution` to false
- **WHEN** the agent runs `git commit` with a Claude `Co-Authored-By` trailer in `-m` or in the `-F` file
- **THEN** the guard lets the command through

### Requirement: Pushes never move the base branch
The guard SHALL block a `git push` in a repo that takes task branches when the push would update or delete the
base branch, judged from the refs the command names or implies; a push whose target or repo it cannot resolve is
left to L2. In a `workflow: trunk` repo it SHALL block only a force-push or a deletion of the base branch.
Refs: ADR 0001, ADR 0004, task #0014, task #0016, task #0045

#### Scenario: explicit target is the base
- **GIVEN** a repo that takes task branches
- **WHEN** the agent runs `git push origin feature:main` (or `HEAD:main`, `+x:main`, `x:refs/heads/main`, `main`)
- **THEN** the guard blocks the command and names the base branch

#### Scenario: implicit target is the base
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** the agent runs `git push`, `git push origin` or `git push origin HEAD`, with or without `-f`/`-u`
- **THEN** the guard blocks the command

#### Scenario: every branch at once
- **GIVEN** a repo that takes task branches
- **WHEN** the agent runs `git push --all`, `git push --mirror`, a matching push (`:`) or a glob refspec
- **THEN** the guard blocks the command

#### Scenario: deleting the base
- **GIVEN** any configured repo, trunk included
- **WHEN** the agent runs `git push origin --delete main` or `git push origin :main`
- **THEN** the guard blocks the command

#### Scenario: target L1 cannot resolve
- **GIVEN** a repo that takes task branches
- **WHEN** the push target or repo holds shell syntax (`git push origin "$B"`, `git -C "$R" push`,
  `HEAD:{main,x}`), or the subcommand or command word does (`git $(echo push) …`, `$SUDO git push …`)
- **THEN** L1 lets the command through and L2 rejects the push if it reaches the base

#### Scenario: switch earlier in the line
- **GIVEN** a repo that takes task branches, with a task branch checked out
- **WHEN** the agent runs `git switch main && git push`
- **THEN** the guard blocks the command

#### Scenario: task branch and tags
- **GIVEN** a repo that takes task branches, with a task branch checked out
- **WHEN** the agent pushes the task branch (`git push -u origin <branch>`, `git push origin HEAD`, `git push`),
  deletes another task branch, or pushes tags
- **THEN** the guard lets the command through

#### Scenario: trunk repo
- **GIVEN** a repo with `workflow: trunk`, on the base branch
- **WHEN** the agent runs `git push origin main`, `git push` or `git push --all origin`
- **THEN** the guard lets the command through; with `--force`, `+main`, `--mirror` or `--delete main` it blocks

### Requirement: The base branch is the repo's own
The guard and the pre-push hook SHALL guard each repo's own base branch (`repos[].base_branch`, else
`conventions.base_branch`, else `main`). The guard SHALL find it from the git repo the command runs in: a task
worktree counts as its main checkout (the parent of `git rev-parse --git-common-dir`), a monorepo part as its git
root, and a repo outside the config gets the project base. Trunk detection (`workflow: trunk`) SHALL use the same
lookup: a git root is trunk when every configured repo whose git root it is, is trunk (a root with any task-branch
part stays guarded). A configured repo with its own git root nested inside another git repo does not make the outer
repo configured.
A `gh api` ref write names no local repo, so every configured base counts there. Render SHALL write each git root's
base into its pre-push hook.
Refs: task #0040, task #0236, task #0253

#### Scenario: a repo on develop
- **GIVEN** repo `svc-dev` with `base_branch: develop` on `develop`, and the project base `main`
- **WHEN** the agent runs `git push origin develop`, `git push --force origin HEAD`, `git push origin --delete
  develop` or `git commit -m x` there
- **THEN** the guard blocks the command and names `develop`, and the pre-push hook rejects the pushes

#### Scenario: main is not that repo's base
- **GIVEN** the same repo
- **WHEN** the agent runs `git push origin main`, or `git switch main && git commit -m x`
- **THEN** the guard lets the command through; in another repo a push of `develop` passes too

#### Scenario: trunk monorepo parts
- **GIVEN** parts `mono/web` and `mono/api` of git root `mono`, both `workflow: trunk`, on `main`
- **WHEN** the agent runs `git commit -m x` in `mono/web`
- **THEN** the guard lets it through; `git push --force origin main` is blocked; with one part on task branches the
  commit is blocked

#### Scenario: an outer repo holding a trunk repo
- **GIVEN** an unconfigured git repo `outer` on `main` that holds the configured trunk repo `outer/svc` (its own git root)
- **WHEN** the agent runs `git commit -m x` or `git push --force origin main` in `outer`
- **THEN** the guard blocks both (`outer` gets the project base, not trunk); `git commit -m x` in `outer/svc` passes

#### Scenario: a task worktree
- **GIVEN** a worktree slot of `svc-dev` on a task branch
- **WHEN** the agent runs `git push origin HEAD:develop` there
- **THEN** the guard blocks it; `git push origin HEAD:main` passes

### Requirement: Render installs a pre-push hook that rejects base-branch updates
Render SHALL install a git pre-push hook in every configured repo that takes task branches, which rejects any
`git push` that updates or deletes the base branch, whatever started the push; an existing pre-push hook SHALL be
kept and run after the check; with `core.hooksPath` set render SHALL NOT install and SHALL warn; a trunk repo SHALL
get no hook, and a repo that becomes trunk, leaves the config or loses the git-guard component SHALL get its original
hook back.
Refs: ADR 0001, ADR 0003, task #0017

#### Scenario: pre-push-blocks-base-update
- **GIVEN** a rendered repo that takes task branches, with a remote whose base branch is behind the local one
- **WHEN** someone runs `git push origin <task>:main`, `git push origin --delete main`, `git push --mirror`, a
  plain `git push` on `main`, or the same through `bash -c`, a Python subprocess or a git alias
- **THEN** git rejects the push, the hook names the base ref, and the remote base is unchanged; a push of the task
  branch goes through

#### Scenario: existing hook chained
- **GIVEN** a repo with its own pre-push hook
- **WHEN** render runs and a task branch is pushed
- **THEN** the original hook is kept as `pre-push.angon-orig` and runs with the same arguments and input, and its
  failure fails the push; a base push is rejected before the original runs; a second render changes nothing

#### Scenario: core.hooksPath set
- **GIVEN** a repo with `core.hooksPath` set (husky and similar)
- **WHEN** render runs
- **THEN** no hook is written and render prints a warning naming the repo

#### Scenario: trunk repo and removal
- **GIVEN** a repo with `workflow: trunk`, or one that had the hook and became trunk, left the config or lost the
  git-guard component
- **WHEN** render runs
- **THEN** the repo has no angon hook, and a chained original is back in place; a hook without the angon marker is
  never touched

### Requirement: Local operations never move the base branch
In a repo that takes task branches, the guard SHALL block a command that moves the local base branch to new
content: on the checked-out base, merge, pull of another branch, rebase, cherry-pick, revert, am, commit and reset
to another commit; from any branch, `branch` (create, `-f`, `-m`, `-c`), `checkout -b/-B`, `switch -c/-C` and
`stash branch` onto the base. `cd`, `switch`, `checkout` and `-C` are tracked in order through the line, in one
state; a segment after `||` sees the state from before the command it follows, and `( … )` restores the state it
was opened in. Quoted text, `#` comments, `${…}` words and heredoc bodies are not commands. It SHALL allow a sync
of the base with its own upstream (`@{u}`, `<remote>/<base>`, `FETCH_HEAD`), including (re)creating the base at
its upstream. A branch or repo it cannot resolve is not the base. In a `workflow: trunk` repo it SHALL allow all
of these.
Refs: ADR 0001, ADR 0004, task #0015 (decided by: project owner, 2026-11-14, task #0015), task #0016, task #0045

#### Scenario: integration on the base
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** the agent runs `git merge x`, `git pull origin x`, `git rebase x`, `git cherry-pick <commit>`,
  `git revert <commit>` or `git am <patch>`
- **THEN** the guard blocks the command and names the base branch

#### Scenario: switch earlier in the line
- **GIVEN** a repo that takes task branches, with a task branch checked out
- **WHEN** the agent runs `git switch main && git merge x` (or `git checkout main; git merge x`,
  `git -C <repo> switch main && git -C <repo> merge x`)
- **THEN** the guard blocks the command; `git switch -c x; git commit -m z` on `main` is let through

#### Scenario: base named from any branch
- **GIVEN** a repo that takes task branches, on any branch
- **WHEN** the agent runs `git branch -f main x`, `git branch -M x main`, `git checkout -B main x` or
  `git switch -C main x`
- **THEN** the guard blocks the command

#### Scenario: re-creating the base elsewhere
- **GIVEN** a repo that takes task branches, where the local base was deleted or renamed away
- **WHEN** the agent runs `git branch main x`, `git switch -c main x`, `git checkout -b main x`,
  `git stash branch main`, or one of them without a start point (HEAD)
- **THEN** the guard blocks the command; at the base's upstream (`git checkout -B main origin/main`,
  `git switch -c main origin/main`) or in a repo with no commit yet it lets the command through;
  `git stash branch <task branch>` is let through and counts as a switch

#### Scenario: text the shell does not run
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** a `git switch x` appears only inside quotes, after a `#` comment, inside `${x:- … }` or in a heredoc
  body, followed by `git merge y` or `git commit`
- **THEN** the guard blocks the command; on a task branch, `git commit -m "fix; git switch main && git merge y"` is
  let through

#### Scenario: checkout of files only
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** the agent runs `git checkout -p x`, `git checkout --patch x` or `git checkout --pathspec-from-file=f x`,
  then `git commit`
- **THEN** the guard blocks the commit, because the checkout leaves `main` checked out

#### Scenario: alias
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** the agent runs `git -c alias.m=merge m x` or an alias for a blocked command from the git config
- **THEN** the guard blocks the command

#### Scenario: a cd in a subshell
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** the agent runs `(cd ../other-repo) && git merge x`
- **THEN** the guard blocks the command, because the `cd` ends with its subshell; from a task branch,
  `(cd ../<repo on main>) && git commit -m x` is let through

#### Scenario: commit on the base
- **GIVEN** a repo that takes task branches, with `main` checked out and at least one commit
- **WHEN** the agent runs `git commit` (also `--amend`)
- **THEN** the guard blocks the command and tells the agent to create the task branch first
  (`git switch -c <branch>`); the first commit of a new repo (unborn branch) is allowed

#### Scenario: reset of the base goes to the user
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** the agent runs `git reset` to a commit other than `HEAD` or the upstream (`git reset --soft HEAD~1`,
  `git reset --hard x`)
- **THEN** the guard blocks the command and tells the agent not to run it, but to show the user the options to
  run themselves: the command itself (`! git reset --soft HEAD~1`), `! git reset --hard origin/main` (drop the
  local commits) and `! git switch -c <branch>` (keep them on a task branch first)

#### Scenario: sync with the upstream
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** the agent runs `git pull`, `git pull --ff-only`, `git pull origin main`, `git merge --ff-only
  origin/main`, `git rebase origin/main`, `git reset --hard origin/main`, `git checkout -B main origin/main` or
  `git fetch origin main && git merge FETCH_HEAD`
- **THEN** the guard lets the command through

#### Scenario: task-branch work
- **GIVEN** a repo that takes task branches, with a task branch checked out
- **WHEN** the agent runs `git merge main`, `git rebase main`, `git reset --hard main`, `git merge --abort`,
  `git cherry-pick <commit>` or `git commit`, or deletes the local base (`git branch -D main`)
- **THEN** the guard lets the command through

#### Scenario: trunk repo
- **GIVEN** a repo with `workflow: trunk`, on the base branch
- **WHEN** the agent merges, resets, cherry-picks, rebases or commits
- **THEN** the guard lets the command through

### Requirement: PR merges are never run
The guard SHALL block a PR merge: `gh pr merge` (also after gh options such as `-R`, behind a wrapper or in one
level of literal `bash -c` / `eval`), `gh api` calls to a REST merge endpoint (`…/pulls/<n>/merge`, `…/merges`)
with a non-GET method, a non-GET write of the base branch ref (`…/git/refs/heads/<base>`), and `gh api graphql`
with a mutation that merges or writes a branch ref (`mergePullRequest`, `enablePullRequestAutoMerge`,
`mergeBranch`, `updateRef(s)`, `deleteRef`) in an argument; a GET stays allowed. Render SHALL add
`permissions.deny` rules for `gh pr merge` to `.claude/settings.json`, merged with the project's own
`permissions.deny`.
Refs: ADR 0001, ADR 0004, task #0016 (decided by: project owner, 2026-11-14, task #0016), task #0045

#### Scenario: gh pr merge spellings
- **GIVEN** any directory
- **WHEN** the agent runs `gh pr merge 12`, `GH_TOKEN=x gh pr merge 12`, `gh -R o/r pr merge 12`,
  `/usr/bin/gh pr merge 12`, `timeout 30 gh pr merge 12`, `echo 12 | xargs gh pr merge`, `bash -c "gh pr merge 12"`
  or `eval 'gh pr merge 12'`
- **THEN** the guard blocks the command and says merging PRs is a human action

#### Scenario: REST and GraphQL
- **GIVEN** any directory
- **WHEN** the agent runs `gh api -X PUT repos/o/r/pulls/12/merge`, the same with a field and no method (a POST),
  `gh api graphql` with `mergePullRequest` in `-f query=…`, `gh api repos/o/r/merges …` or
  `gh api -X PATCH repos/o/r/git/refs/heads/main …`, also with attached options (`-fmerge_method=squash`,
  `-fquery='mutation …'`, `-XPUT`) or a query string in the endpoint (`…/merge?x=1`)
- **THEN** the guard blocks the command

#### Scenario: reads stay allowed
- **GIVEN** any directory
- **WHEN** the agent runs `gh pr view 12 --json mergeable`, `gh api repos/o/r/pulls/12/merge` (GET), or a GraphQL
  query that reads `mergeable` / `merged`
- **THEN** the guard lets the command through

#### Scenario: deny rules rendered
- **GIVEN** a project with the git-guard component, with or without its own `permissions.deny`
- **WHEN** the tooling is rendered
- **THEN** `.claude/settings.json` denies `Bash(gh pr merge)` and `Bash(gh pr merge *)`, next to the project's own
  deny rules, each rule once

### Requirement: The pre-push hook is not switched off
The guard SHALL block a `git push` with `--no-verify` (or a prefix git accepts) or `core.hooksPath` set by `-c` or
`--config-env` (any case) when the push may touch the base (its target is the base, every branch, or one L1
cannot resolve); any `git config` write of `core.hooksPath` (set, `--unset`, `--unset-all`, `unset`) on every
branch; and `git send-pack` / `git http-push`, which push without the hook.
Refs: ADR 0001, ADR 0003, ADR 0004, task #0016 (decided by: project owner, 2026-11-14, task #0016), task #0045

#### Scenario: hook switch on a push that may reach the base
- **GIVEN** a repo that takes task branches
- **WHEN** the agent runs `git push --no-verify origin "$B"` or `git -c core.hooksPath=/dev/null push origin
  HEAD:main`
- **THEN** the guard blocks the command and names the pre-push hook

#### Scenario: task-branch push with a hook switch
- **GIVEN** a repo that takes task branches, with a task branch checked out
- **WHEN** the agent runs `git push --no-verify origin <task branch>` or `git -c core.hooksPath=/dev/null push
  origin <task branch>` (a project's own hook fails)
- **THEN** the guard lets the command through

#### Scenario: hooks moved or skipped another way
- **GIVEN** any configured repo
- **WHEN** the agent runs `git config core.hooksPath <dir>`, `git config --unset core.hooksPath`,
  `git send-pack …` or `git http-push …`
- **THEN** the guard blocks the command; `git send-pack` is pointed to `git push`; `git config --get core.hooksPath`
  is let through

### Requirement: Commit subject follows the project format
Render SHALL install a git commit-msg hook next to the pre-push hook (same repos, chaining, update, removal and
`core.hooksPath` rules) that rejects a commit on a task branch (`^(<task types>)/[0-9]+-`, the types of
`conventions.task_types` plus the planning types) whose subject does not match the regex of
`conventions.commit_format`; a commit on any other branch or a detached HEAD SHALL pass unchecked; subjects git writes itself (`Merge `, `Revert "`, `fixup! `, `squash! `, `amend! `)
SHALL pass. The regex SHALL be derived from the format's text before `{short description}`: literals match
themselves, `{task_id}` a task id (`[0-9]+(-[0-9]+)?`), `{ticket}` a ticket number (`[0-9]+`, the task's
`external_ref`; the project key is a literal of the format, ADR 0024), `{type}` a conventional-commit type with an
optional scope and `!`; a format with any other placeholder SHALL install a hook that checks nothing. The subject is the first line
that is neither empty nor a `#` comment; for a format whose pattern starts with `#` (`#{task_id}: ...`) it SHALL be
the first non-empty line. The `{task_id}` formats SHALL accept a ticket child id (`[3241-1] ...`, ADR 0024). The guard
SHALL block `git commit --no-verify` / `-n`, so only a human skips the check.
Refs: ADR 0006, ADR 0008, ADR 0024, task #0024, task #0050, task #0154, task #0156, task #0157

#### Scenario: matching subject
- **GIVEN** a rendered repo that takes task branches, with the default format `[{task_id}] {short description}`,
  on the task branch `feature/0024-hook`
- **WHEN** anyone commits with the subject `[0024] Add hook` (`-m`, `-F`, an editor or `--amend`)
- **THEN** the commit is made

#### Scenario: ticket child id
- **GIVEN** the same repo on the task branch `feature/3241-1-api-x` of a ticket child task
- **WHEN** anyone commits with the subject `[3241-1] Add endpoint`
- **THEN** the commit is made

#### Scenario: format that starts with #
- **GIVEN** a repo whose `conventions.commit_format` is `#{task_id}: {short description}`
- **WHEN** anyone runs `git commit -m "#12: fix login"`
- **THEN** the commit is made with that subject

#### Scenario: ticket format
- **GIVEN** a repo whose `conventions.commit_format` is `JB#{ticket} {short description}`, on the task branch
  `feature/3241-1-api-x` of the ticket child task 3241-1 (its `external_ref` is the parent's `3241`)
- **WHEN** anyone commits with the subject `JB#3241 Add endpoint`, then with `[3241-1] Add endpoint`
- **THEN** the first commit is made and the second is rejected

#### Scenario: ticket format, task without a ticket
- **GIVEN** a `{ticket}` format and a task with no `external_ref`
- **WHEN** the agent reaches the commit step of angon-new-task
- **THEN** it asks the user for the ticket number and stores it with `tasks.py update <id> --external-ref <n>`
  before it commits

#### Scenario: subject off the format
- **GIVEN** the same repo
- **WHEN** anyone commits with the subject `Add hook` (or amends to it)
- **THEN** git rejects the commit, the hook names the branch, the format and the regex and says that only the user
  may bypass it with `--no-verify`, and no commit is made

#### Scenario: not a task branch
- **GIVEN** the same repo on `main`, `wip`, `feature/x` or a detached HEAD
- **WHEN** anyone commits with the subject `fix typo`
- **THEN** the commit is made (the pre-commit gate passes too: no open task has that branch)

#### Scenario: custom task types
- **GIVEN** `conventions.task_types` is `["story", "chore"]`
- **WHEN** anyone commits `fix typo` on `feature/0001-x`, then on `chore/0002-y`
- **THEN** the first commit is made and the second is rejected

#### Scenario: subjects git writes
- **GIVEN** the same repo
- **WHEN** someone runs `git merge --no-ff --no-edit`, `git revert --no-edit` or `git commit --fixup|--squash`
- **THEN** the commit is made

#### Scenario: format without a pattern
- **GIVEN** a project whose `conventions.commit_format` has a placeholder other than `{task_id}`, `{ticket}`, `{type}`
- **WHEN** render runs and anyone commits
- **THEN** the hook is installed (and still chains a project hook) but checks no subject

#### Scenario: the agent skips the hook
- **GIVEN** a repo that takes task branches
- **WHEN** the agent runs `git commit --no-verify -m x`, `git commit -n -m x` or `git commit -qnm x`
- **THEN** the guard blocks the command; `git commit -m "-n"` is let through

#### Scenario: trunk repo (documented limit)
- **GIVEN** a repo with `workflow: trunk`
- **WHEN** anyone commits there
- **THEN** no subject is checked: trunk repos get no git hooks

### Requirement: A commit on a task branch needs a green test record of its tree
With the `tasks` component, render SHALL install a git pre-commit hook next to the pre-push hook (same repos, chaining,
update, removal and `core.hooksPath` rules) unless `git_guard.commit_gate` is false. On a branch that is the `branch`
of an open work task holding the repo, the hook SHALL reject the commit unless the newest `tasks.py test` record of
`test` and of `lint` (when configured) is green with a `tree` equal to `git write-tree` of the index being committed;
the message SHALL name the task, each failing check and `tasks.py test <id> --repo <alias>`. It SHALL pass on a branch
with no open task, on detached HEAD, during a merge, rebase, cherry-pick or revert, and in a repo with no test or lint
command. A commit in a linked worktree (a task's slot `worktrees/<root>-<k>`, ADR 0029) SHALL be checked as a commit
of its main checkout's repo (the parent of `git rev-parse --git-common-dir`); a linked worktree of a submodule
matches no repo and passes.
Refs: ADR 0019, ADR 0017, ADR 0029, task #0121, task #0211

#### Scenario: tested tree is committed
- **GIVEN** task 0001 on `feature/0001-x` in a repo with a test command, and `tasks.py test 1` green on the working tree
- **WHEN** anyone commits exactly that tree (also `--amend` or `-a`)
- **THEN** the commit is made

#### Scenario: no, red or stale record
- **GIVEN** the same task with no record, a red newest record, or a record of another tree (edits since the run,
  unstaged or untracked files)
- **WHEN** anyone commits on the task branch
- **THEN** git rejects the commit; the message says `no run`, `red at <sha7>` or `stale` and names
  `python3 .claude/angon/bin/tasks.py test 0001 --repo <alias>`; only the user may bypass it with `--no-verify`

#### Scenario: red commit in a worktree
- **GIVEN** repo `svc-api` with `worktrees: 2` and task 0001 in slot `worktrees/svc-api-1`
- **WHEN** anyone commits a change in the slot without a record, then after `tasks.py test 1 --repo api`
- **THEN** git first rejects the commit (`no run`), then makes it

#### Scenario: no task behind the branch
- **GIVEN** a repo on its base branch, on a branch no open task holds, or on detached HEAD
- **WHEN** anyone commits
- **THEN** the commit is made without a check

#### Scenario: opt-out and missing tasks component
- **GIVEN** `git_guard.commit_gate: false`, or a project without the `tasks` component
- **WHEN** render runs
- **THEN** no pre-commit hook is installed, and an installed one is removed (a chained original is restored)

#### Scenario: trunk repo (documented limit)
- **GIVEN** a repo with `workflow: trunk`
- **WHEN** anyone commits there
- **THEN** no record is checked: trunk repos get no git hooks, and close stays their gate

### Requirement: No git from the work dirs tasks/ and notes/
The guard SHALL block every git command whose directory (the cwd after the line's `cd`, or its `-C` path) resolves
with `realpath` inside `<project_dir>/tasks` or `<project_dir>/notes`, or inside their targets when they are
symlinks into a hub repo or the team repo, or inside the team repo itself (`team.path`, ADR 0031: only `tasks.py`
syncs it), whatever the subcommand; git on a repo runs from project_dir as `git -C <repo>`. A
directory L1 cannot resolve passes (ADR 0004). One exception: a directory that resolves below
`tasks/<task>/tmp/` (not `tmp/` itself) is a throwaway sandbox, and the guard lets every git command there through
when the sandbox is a repo of its own (`git rev-parse --show-toplevel` is below `tmp/` too, or there is no repo), and
always for `git init`. A sandbox dir with no `.git` of its own inside a hub repo stays blocked, except `git init`.
A push from a sandbox (`push`, `send-pack`, `http-push`, also through an alias) SHALL be blocked: the sandbox repo has
no pre-push hook, and its remote may be a real one.
Refs: ADR 0004, ADR 0031, task #0019, task #0238, task #0245 (Opus review R1), task #0258

#### Scenario: a throwaway repo under a task's tmp/
- **GIVEN** a project whose `tasks/` is a symlink into a hub repo, and `tasks/<task>/tmp/probe` a repo of its own
  on `main`
- **WHEN** the agent runs `git -C tasks/<task>/tmp/probe commit -m x`, `cd tasks/<task>/tmp/probe && git commit -m
  x`, or `git -C tasks/<task>/tmp/<dir> init` (also for a dir with no `.git` yet)
- **THEN** the guard lets the command through, with no base-branch check

#### Scenario: a push from a sandbox
- **GIVEN** the same project, `tasks/<task>/tmp/probe` a clone of a real remote
- **WHEN** the agent runs `git -C tasks/<task>/tmp/probe push origin HEAD:main`, `git push` with cwd in it, or `git
  send-pack` there
- **THEN** the guard blocks the command

#### Scenario: an escape from tmp/
- **GIVEN** the same project
- **WHEN** the agent runs `git -C tasks/<task>/tmp/probe/../.. status`, git through a symlink in `tmp/` that leads
  into the task dir, `git -C tasks/<task>/tmp init`, or `git commit` in a `tmp/` dir with no `.git` of its own
  (git would work on the hub repo)
- **THEN** the guard blocks the command

#### Scenario: git in a task dir
- **GIVEN** a project whose `tasks/` is a symlink into a hub repo
- **WHEN** the agent runs `git add -A`, `git commit` or `git push` with cwd in `tasks/<task>` (or in the hub's
  real `tasks/<task>`), or `git -C tasks/<task> status` from project_dir
- **THEN** the guard blocks the command and points to `git -C <repo>` from project_dir

#### Scenario: git in notes
- **GIVEN** a project with a plain `notes/` dir
- **WHEN** the agent runs `cd notes && git commit -m x`, or `git log` with cwd in `notes/`
- **THEN** the guard blocks the command

#### Scenario: git in the team repo
- **GIVEN** a project with `team` (path `team`), rendered: `tasks/` and `notes/` link into `team/`
- **WHEN** the agent runs `git -C team status`, `cd team && git log`, `git add -A` with cwd in `team/`, or
  `git -C team/tasks/<task> add -A`
- **THEN** the guard blocks the command and names the team repo; a sandbox repo under `tasks/<task>/tmp/` still
  passes, and a dir named `team` in a project without the `team` key is not guarded

#### Scenario: git on a repo
- **GIVEN** a project with a repo that has its own `tasks/` dir
- **WHEN** the agent runs `git -C <repo> commit` from project_dir, `git add -A` inside the repo, `git status` in
  `<repo>/tasks/` or in the hub repo outside its `tasks/`, or `gh` from a task dir
- **THEN** the guard lets the command through

### Requirement: Commands are found inside wrappers and nested shells
Every check above SHALL apply to a literal `git` / `gh` command behind shell keywords (`{`, `!`, `if`/`then`,
`do`), `VAR=` prefixes, the wrappers `command`, `env`, `exec`, `nice`, `nohup`, `sudo`, `time`, `timeout` and
`xargs`, and inside one level of literal `sh -c` / `bash -c` / `eval` text. Nested text runs once, from the state
of the outer line; its changes do not carry over. Text the guard cannot read (a variable or substitution in a
command word, in nested text, or in a subcommand) passes L1.
Refs: ADR 0001, ADR 0004, task #0016 (decided by: project owner, 2026-11-14, task #0016), task #0045

#### Scenario: wrappers and shell syntax
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** the agent runs `FOO=1 git merge x`, `{ git merge x; }`, `if true; then git merge x; fi`, `! git merge x`,
  `env git merge x`, `timeout 5 git merge x` or `for b in x; do git merge $b; done`
- **THEN** the guard blocks the command

#### Scenario: nested shells
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** the agent runs `bash -c "git merge x"` or `eval git merge x`
- **THEN** the guard blocks the command; `bash -c 'git merge main'` on a task branch is let through

#### Scenario: unreadable text passes
- **GIVEN** a repo that takes task branches
- **WHEN** the agent runs `bash -c "$CMD"`, `eval "$(pyenv init -)"` or `$E git merge x`
- **THEN** L1 lets the command through, on any branch

#### Scenario: normal work
- **GIVEN** a repo that takes task branches, on any branch
- **WHEN** the agent runs `bash -c 'pytest -q'`, `git ls-files | xargs grep foo`, `env FOO=1 make test`,
  `time pytest`, `command -v git`, `python3 -c '…'` or `$VENV/bin/python -m pytest`
- **THEN** the guard lets the command through

### Requirement: A git lookup that times out blocks
When a git lookup the guard runs to judge a command (current branch, repo top, alias, refs) does not answer within
5 seconds, the guard SHALL block the command instead of treating the unknown answer as "not the base branch". A
lookup that fails because git cannot run there (no repo, missing directory) still counts as empty: the checked
command cannot run there either.
Refs: task #0110

#### Scenario: branch lookup times out
- **GIVEN** a repo where `git branch --show-current` does not answer within 5 seconds
- **WHEN** the agent runs `git -C <repo> commit -m x`
- **THEN** the guard blocks the command, says git did not answer, and tells the agent to ask the user to run it
  themselves (`! <command>`)

### Requirement: The main checkout of a worktree root takes no file edits
With the `tasks` component and a git root with `repos[].worktrees`, render SHALL register the PreToolUse hook
`worktree_guard.py` (matcher `Edit|Write|MultiEdit|NotebookEdit`); without such a root it is not registered. The hook
SHALL block (exit 2) an edit whose path lies in the main checkout of a worktree root (the whole git root, also outside
its parts): the path resolves against the event cwd, `..` is normalised, symlinks are followed (the last component
too), and the root matches by its path and its real path. The message SHALL name the slot path to use instead
(`worktrees/<root>-<k>/<path inside the root>`). `<repo path>/.env.local` of a configured repo SHALL pass (envrun
reads it from there). Documented limits (ADR 0029 decision 7, ADR 0004): Bash writes, a write from one slot into
another task's slot, and the hub repo (`layout.home`): its root is skipped, since `tasks/`, `notes/` and `docs/`
link into it. Variant table: `WORKTREE_GUARD_ROWS` (WT01-WT25) in `tests/guard_variants.py`.
Refs: ADR 0029, task #0212

#### Scenario: edit in the main checkout
- **GIVEN** repo `svc-api` with `worktrees: 2`
- **WHEN** an agent edits `svc-api/app.py`, relative or absolute, or through `worktrees/svc-api-1/../../svc-api/`
  or a symlink in the slot that points into `svc-api/`
- **THEN** the edit is blocked and the message names `worktrees/svc-api-<k>/app.py`

#### Scenario: edit in the slot
- **GIVEN** the same repo with task 0001 in slot `worktrees/svc-api-1`
- **WHEN** the agent edits `worktrees/svc-api-1/app.py`
- **THEN** the edit passes

#### Scenario: env file and repos without the key
- **GIVEN** the same project, and repo `svc-web` without the key
- **WHEN** an agent writes `svc-api/.env.local` or edits `svc-web/a.js`
- **THEN** both pass; `svc-api/sub/.env.local` is blocked

#### Scenario: hub repo with worktrees
- **GIVEN** the hub repo (`layout.home`) with `worktrees: 2` and `tasks/` linked into it
- **WHEN** an agent writes `tasks/0001_x/memo.md`
- **THEN** it passes (the hub root is skipped, a documented limit)

## Known limits of L1
L1 covers plausible mistakes only (ADR 0004). What it does not see is blocked by L2 (a push) or L3 (a PR merge,
where available), or by no layer; each line names its rows in `tests/guard_variants.py`:
1. **Names it does not resolve**: a variable, substitution or brace list in a command word, subcommand, branch,
   repo or push target is not the base (B07, B08, B44-B46, B74-B78, B102-B104, B123-B125, M10, M11, M25); a push
   is left to L2 (P29, P36, P49-P52).
2. **Commands it does not run**: inside `$(…)`, backticks, `<(…)`, `>(…)`, `${…}` or a heredoc body (B73, B95,
   B97-B100); `$'…'` quoting is not parsed (B101); a shell reading its stdin from a pipe, heredoc or here-string
   (B117-B121, M22, M23); nesting deeper than one level (M08); nested text with a variable (B115); sourced text
   (B122).
3. **Runners outside the wrapper list**: `builtin`, `coproc`, `busybox`, `script`, `su`, `trap` (B126-B131),
   `find -exec` and `git rebase -x` (M07, M16), `env -C` (B110), `case` patterns (B112), GNU `parallel` (B132),
   interpreters, script files, make or npm scripts (N8).
4. **One state**: a `switch` or `cd` before `;` counts even if it failed (B61, B64, B66); `pushd` / `popd` are not
   tracked (B06, P45); a nested shell's switch does not carry over (B106).
5. **Other ways to write the base locally**: `update-ref` (N1, B15-B17, B54), `fetch <src>:<base>` (B18, B19,
   B53, B56), `symbolic-ref` (B04, B60), `worktree add` (B05, B52), `subtree` and `filter-branch` (B58, B59), a
   local branch named `origin/<base>` (B55), `FETCH_HEAD` fetched from another branch (B133), and upstream
   poisoning: `branch.<base>.merge` or `--set-upstream-to` pointing elsewhere, `remote set-url` / `remote rename`
   before a pull (B85-B90).
6. **Aliases**: a git alias defined earlier in the line (B41, B113, B114), a git shell alias `!…` (B40), gh
   aliases (M09, M30).
7. **Hook switches by environment or config file**: `GIT_CONFIG_PARAMETERS`, `GIT_CONFIG_KEY_<n>`,
   `GIT_CONFIG_GLOBAL` / `GIT_CONFIG_SYSTEM`, `-c include.path=…` (V17).
8. **Server-side writes other than merges and base-ref writes**: the contents API (M31, M32), the branch
   protection API (M33, M34), a GraphQL query from a file (M15, M28), HTTP clients (M19), unreadable command text
   (M20, M21, M24), `gh api` calls that look like reads but are not, git config values that run commands
   (`core.pager`, `sequence.editor`), gh extensions.

## Known limits of L2
ADR 0003 states what the pre-push hook does not see:
- `git push --no-verify` and a `core.hooksPath` override (`-c`, env, config write) skip the hook; L1 blocks the
  literal forms;
- plumbing pushes, `git send-pack` and `git http-push`, run no pre-push hook; L1 blocks them by name;
- a command that deletes or rewrites `.git/hooks/pre-push`;
- pushes from other clones of the remote;
- a repo that is not cloned at render time gets the hook on the next render.

The commit-msg hook (ADR 0006) does not see:
- `git commit --no-verify` (the human way out; L1 blocks the literal `--no-verify` / `-n` for the agent);
- commits made by the sequencer: `git cherry-pick` and `git revert` do not run commit-msg (observed with git 2.34),
  so a picked subject is not checked;
- trunk repos and repos with `core.hooksPath` set (no hooks installed).
- with a `#` format in editor mode: git runs the hook on the raw message, then strips `#` lines itself, so a
  `#12: x` subject typed in the editor is lost unless `core.commentChar` is changed (use `-m` or `-F`).
