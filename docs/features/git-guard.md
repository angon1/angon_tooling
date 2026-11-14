# git-guard

## Purpose
A PreToolUse hook on Bash that stops an agent from breaking the project's git rules by accident. It is an
accident guard, not a security boundary (layer L1 of ADR 0001). The command variants it is tested against
live in `tests/guard_variants.py`.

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
base branch, judged from the refs the command names or implies, and SHALL block a push whose target it cannot
resolve; in a `workflow: trunk` repo it SHALL block only a force-push or a deletion of the base branch.
Refs: ADR 0001, task #0014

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

#### Scenario: target cannot be resolved
- **GIVEN** a repo that takes task branches
- **WHEN** the push target holds shell syntax the guard does not interpret (a variable, a command substitution,
  brace expansion)
- **THEN** the guard blocks the command and asks for the branch name spelled out

#### Scenario: switch earlier in the line
- **GIVEN** a repo that takes task branches, with a task branch checked out
- **WHEN** the agent runs `git switch main && git push`, or `pushd <repo> && git push` from the project dir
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

### Requirement: Local operations never move the base branch
In a repo that takes task branches, the guard SHALL block a command that moves the local base branch to new
content. On the checked-out base, this covers merge, pull of another branch, rebase, cherry-pick, revert, am,
commit and reset to another commit; the base also counts as checked out after a `switch`, `checkout`,
`symbolic-ref`, `cd`, `pushd` or `-C` earlier in the same command line. The same applies to `subtree add/merge/pull` and `filter-branch`. From any branch, it covers commands that create,
force-create, rename or copy onto the base (`branch`, `checkout -b/-B`, `switch -c/-C`, `worktree add -b/-B`),
`update-ref`, `fetch <src>:<dst>` and `stash branch` whose destination is the base. A write to the base's remote-tracking ref, or a
local branch named like it (`origin/main`), counts as a write to the base, because the sync exemption trusts that
name. The guard SHALL block such a command when it cannot resolve the branch or the repo, and SHALL block a git command
whose subcommand it cannot resolve when it may run on the base. A `switch`, `checkout` or `cd` counts as certain
only for the commands joined to it by `&&`; after `;`, a newline, `|`, `&` or `||` the guard also counts the branch
and directory before it, as the command may have failed. Text the shell does not run as a command (quoted
strings including `$'…'`, `#` comments, `${…}` words, heredoc bodies) is not tracked; the commands of a `$(…)`,
backtick, `<(…)` or `>(…)` substitution are, also inside `${…}` and in a heredoc body whose delimiter is unquoted. It SHALL allow a sync of
the base with its own upstream (`@{u}`, `<remote>/<base>`), including (re)creating the base at its upstream. In a `workflow: trunk` repo it SHALL allow all of
these.
Refs: ADR 0001, task #0015 (decided by: project owner, 2026-11-14, task #0015)

#### Scenario: integration on the base
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** the agent runs `git merge x`, `git pull origin x`, `git rebase x`, `git cherry-pick <commit>`,
  `git revert <commit>` or `git am <patch>`
- **THEN** the guard blocks the command and names the base branch

#### Scenario: switch earlier in the line
- **GIVEN** a repo that takes task branches, with a task branch checked out
- **WHEN** the agent runs `git switch main && git merge x` (or `git checkout main; git merge x`,
  `pushd <repo> && git merge x`, `git -C <repo> switch main && git -C <repo> merge x`)
- **THEN** the guard blocks the command

#### Scenario: base named from any branch
- **GIVEN** a repo that takes task branches, on any branch
- **WHEN** the agent runs `git branch -f main x`, `git branch -M x main`, `git update-ref refs/heads/main x`,
  `git checkout -B main x`, `git switch -C main x`, `git fetch . x:main` or `git fetch <repo> 'refs/heads/*:refs/heads/*'`
- **THEN** the guard blocks the command

#### Scenario: re-creating the base elsewhere
- **GIVEN** a repo that takes task branches, where the local base was deleted or renamed away
- **WHEN** the agent runs `git branch main x`, `git switch -c main x`, `git checkout -b main x`,
  `git worktree add -b main <path> x`, or one of them without a start point (HEAD)
- **THEN** the guard blocks the command; at the base's upstream (`git checkout -B main origin/main`,
  `git switch -c main origin/main`) or in a repo with no commit yet it lets the command through

#### Scenario: poisoning the upstream name
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** the agent writes the remote-tracking ref (`git fetch . x:refs/remotes/origin/main`,
  `git update-ref refs/remotes/origin/main x`) or creates a local branch `origin/main`
- **THEN** the guard blocks the command, so a later "sync" with `origin/main` cannot carry other content

#### Scenario: a switch or cd that may have failed
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** the agent runs `git switch x; git merge y`, `git switch x || git merge y`, `cd <dir>; git merge y`, or
  `git switch -c x; git commit -m z`
- **THEN** the guard blocks the command; for a commit it tells the agent to join the commands with `&&`
  (`git switch -c x && git commit -m z` is let through)

#### Scenario: text the shell does not run
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** a `git switch x` appears only inside quotes, after a `#` comment or in a heredoc body, followed by
  `git merge y` or `git commit`
- **THEN** the guard blocks the command; the same holds for a `git switch x` inside `${x:- … }` or `$'…'`, and
  after a quoted heredoc delimiter with a space (`<<"E OF"`); and on a task branch,
  `git commit -m "fix; git switch main && git merge y"` is let through

#### Scenario: substitutions run their commands
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** `git merge y` appears in `$(…)`, backticks, `<(…)`, `>(…)`, inside `${x:-$(…)}`, or in `$(…)` within a
  heredoc body with an unquoted delimiter (`cat <<EOF`)
- **THEN** the guard blocks the command; with a quoted delimiter (`<<'EOF'`, `<<"EOF"`, `<<\EOF`) the body is plain
  text and is let through

#### Scenario: subcommand cannot be resolved
- **GIVEN** a repo that takes task branches
- **WHEN** the subcommand holds shell syntax (`git {merge,x}`, `git${IFS}merge`, `git $(echo merge) x`,
  `git ${X:-merge} x`)
- **THEN** the guard blocks the command on `main` and lets it through on a task branch; the checked-out branch
  counts as unknown for the rest of the line

#### Scenario: checkout of files only
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** the agent runs `git checkout -p x`, `git checkout --patch x` or `git checkout --pathspec-from-file=f x`,
  then `git commit`
- **THEN** the guard blocks the commit, because the checkout leaves `main` checked out

#### Scenario: stash branch
- **GIVEN** a repo that takes task branches, where the local base was deleted
- **WHEN** the agent runs `git stash branch main`
- **THEN** the guard blocks the command; `git stash branch <task branch>` is let through and counts as a switch

#### Scenario: alias
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** the agent runs `git -c alias.m=merge m x`, or an alias for a blocked command from the git config
- **THEN** the guard blocks the command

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

#### Scenario: target cannot be resolved
- **GIVEN** a repo that takes task branches
- **WHEN** the branch or the repo of a command that moves a branch holds shell syntax (`git switch "$B" && git
  merge x`, `cd "$R" && git merge x`, `git -C "$R" push`)
- **THEN** the guard blocks the command and asks for the name spelled out

#### Scenario: sync with the upstream
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** the agent runs `git pull`, `git pull --ff-only`, `git pull origin main`, `git merge --ff-only
  origin/main`, `git rebase origin/main`, `git reset --hard origin/main`, `git checkout -B main origin/main` or
  `git fetch origin main:main`
- **THEN** the guard lets the command through; `git fetch origin main && git merge FETCH_HEAD` stays blocked
  (`FETCH_HEAD` is not recognised as the upstream; `git pull` is the supported form)

#### Scenario: task-branch work
- **GIVEN** a repo that takes task branches, with a task branch checked out
- **WHEN** the agent runs `git merge main`, `git rebase main`, `git reset --hard main`, `git merge --abort`,
  `git cherry-pick <commit>` or `git commit`, or deletes the local base (`git branch -D main`)
- **THEN** the guard lets the command through

#### Scenario: trunk repo
- **GIVEN** a repo with `workflow: trunk`, on the base branch
- **WHEN** the agent merges, resets, cherry-picks, rebases or commits
- **THEN** the guard lets the command through

## Known limits of L1
Layer L1 parses shell text; ADR 0001 states it is best effort. Known commands it does not see (their rows in
`tests/guard_variants.py` say so):
- a symbolic ref that aliases the base (`git symbolic-ref refs/heads/al refs/heads/main`) and a later write through
  it;
- a `cd` inside `( … )` is applied to the rest of the line;
- `branch.<base>.merge` pointing at another branch, so a plain `git pull` on the base merges it;
- `git config branch.<base>.merge …` or `git -c branch.<base>.merge=… -c branch.<base>.remote=. pull`: the same
  upstream poisoning set in the same line;
- `git branch --set-upstream-to=<x>` / `git branch -u <x> <base>` before `git merge` or `git pull`;
- `git remote set-url origin <other>` before `git pull`;
- `git remote rename origin <old>` + `git remote add origin <other>` before `git pull origin <base>` (a new
  remote under another name, `git remote add evil … && git pull evil <base>`, is blocked);
- shell syntax before git (`{ …; }`, `then …`, `! …`), a command word that is not a literal `git`
  (`{git,merge,x}`, `$(echo git) merge x`, `${G:-git} merge x`), an unresolvable subcommand from a task branch
  (`git $(echo push) origin HEAD:main`; L1 blocks it only on the base), wrappers, `VAR=` prefixes, `bash -c`, shell aliases (`!…`) and aliases defined earlier in the same line (task
  #0016).
