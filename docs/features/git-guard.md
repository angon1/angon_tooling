# git-guard

## Purpose
Two layers that keep the project's git rules (ADR 0001, narrowed by ADR 0003):
- **L1**: a PreToolUse hook on Bash that stops an agent from breaking the rules by accident. It is an accident
  guard, not a security boundary. The command variants it is tested against live in `tests/guard_variants.py`.
- **L2**: a git `pre-push` hook that render installs into `.git/hooks` of every repo with task branches. Git hands
  it the refs a push updates, so it rejects a `git push` to the base branch however the push was started.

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
Refs: ADR 0001, task #0014, task #0016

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

#### Scenario: subcommand cannot be resolved
- **GIVEN** a repo that takes task branches, on any branch
- **WHEN** the subcommand holds shell syntax and the rest of the line reads as a push to the base
  (`git $(echo push) origin HEAD:main`)
- **THEN** the guard blocks the command; `git $(echo push) origin HEAD:<task branch>` is let through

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

### Requirement: Render installs a pre-push hook that rejects base-branch updates
Render SHALL install a git pre-push hook in every configured repo that takes task branches, which rejects any
`git push` that updates or deletes the base branch, whatever started the push; an existing pre-push hook SHALL be
kept and run after the check; with `core.hooksPath` set render SHALL NOT install and SHALL warn; a trunk repo SHALL
get no hook, and a repo that becomes trunk, leaves the config or loses the git-guard module SHALL get its original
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
  git-guard module
- **WHEN** render runs
- **THEN** the repo has no angon hook, and a chained original is back in place; a hook without the angon marker is
  never touched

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
backtick, `<(…)` or `>(…)` substitution are, also inside `${…}` and in a heredoc body whose delimiter is unquoted. A
`cd` inside `( … )` or a substitution ends with it. It SHALL allow a sync of
the base with its own upstream (`@{u}`, `<remote>/<base>`), including (re)creating the base at its upstream. In a `workflow: trunk` repo it SHALL allow all of
these.
Refs: ADR 0001, task #0015 (decided by: project owner, 2026-11-14, task #0015), task #0016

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
- **WHEN** the agent runs `git -c alias.m=merge m x`, an alias for a blocked command from the git config, an alias
  defined earlier in the same line (`git config alias.m merge && git m x`, also `--global`), or a shell alias
  (`git -c alias.m='!git merge x' m`)
- **THEN** the guard blocks the command

#### Scenario: a cd in a subshell
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** the agent runs `(cd ../other-repo) && git merge x` or `echo $(cd ../other-repo) && git merge x`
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

### Requirement: PR merges are never run
The guard SHALL block a PR merge in any form: `gh pr merge` with any flags, prefix or wrapper, a gh alias that
expands to it (defined in the same line or in the gh config file), `gh api` calls to a REST merge endpoint
(`…/pulls/<n>/merge`, `…/merges`) with a non-GET method, GraphQL mutations that merge or write a branch ref
(`mergePullRequest`, `enablePullRequestAutoMerge`, `mergeBranch`, `updateRef(s)`, `deleteRef`), REST writes of
the base branch ref (`…/git/refs/heads/<base>`), contents API writes to the base (`…/contents/<path>` with
`branch=<base>` or no `branch` field), and any non-GET call on `…/branches/<base>/protection`, which would switch L3
off. It SHALL block a `gh api` write whose endpoint it cannot read and a
GraphQL call whose query it cannot read; a GET stays allowed. Render SHALL add `permissions.deny` rules for
`gh pr merge` to `.claude/settings.json`, merged with the project's own `permissions.deny`.
Refs: ADR 0001, task #0016 (decided by: project owner, 2026-11-14, task #0016)

#### Scenario: gh pr merge spellings
- **GIVEN** any directory
- **WHEN** the agent runs `gh pr merge 12`, `GH_TOKEN=x gh pr merge 12`, `gh -R o/r pr merge 12`,
  `/usr/bin/gh pr merge 12`, `timeout 30 gh pr merge 12`, `echo 12 | xargs gh pr merge`, `bash -c "gh pr merge 12"`,
  `eval 'gh pr merge 12'`, `find . -exec gh pr merge 12 \;`, `git rebase -x 'gh pr merge 12' …`,
  `$(echo gh) pr merge 12` or `{gh,pr,merge,12}`
- **THEN** the guard blocks the command and says merging PRs is a human action

#### Scenario: gh alias
- **GIVEN** any directory
- **WHEN** the agent defines a gh alias for a merge (`gh alias set m 'pr merge'`) or runs a gh alias from the gh
  config file that expands to one
- **THEN** the guard blocks the command; so does `gh alias set x pr && gh x merge 12` (an alias set earlier in the
  line); a missing or unreadable gh config file means no aliases

#### Scenario: REST and GraphQL
- **GIVEN** any directory
- **WHEN** the agent runs `gh api -X PUT repos/o/r/pulls/12/merge`, the same with a field and no method (a POST),
  `gh api graphql` with `mergePullRequest` in `-f query=…` or in a `-F query=@file`, `gh api repos/o/r/merges …`
  or `gh api -X PATCH repos/o/r/git/refs/heads/main …`, also with attached options (`-fmerge_method=squash`,
  `-fquery='mutation …'`, `-XPUT`) or a query string in the endpoint (`…/merge?x=1`)
- **THEN** the guard blocks the command

#### Scenario: other server-side writes of the base
- **GIVEN** any directory
- **WHEN** the agent runs `gh api repos/o/r/contents/a.txt -X PUT -f branch=main …`, the same without a `branch`
  field, or `gh api repos/o/r/branches/main/protection -X DELETE` (or a non-GET on a sub-path)
- **THEN** the guard blocks the command; a contents write with `-f branch=<task branch>` is let through

#### Scenario: reads stay allowed
- **GIVEN** any directory
- **WHEN** the agent runs `gh pr view 12 --json mergeable`, `gh api repos/o/r/pulls/12/merge` (GET), or a GraphQL
  query that reads `mergeable` / `merged`
- **THEN** the guard lets the command through

#### Scenario: deny rules rendered
- **GIVEN** a project with the git-guard module, with or without its own `permissions.deny`
- **WHEN** the tooling is rendered
- **THEN** `.claude/settings.json` denies `Bash(gh pr merge)` and `Bash(gh pr merge *)`, next to the project's own
  deny rules, each rule once

### Requirement: The pre-push hook is not switched off
The guard SHALL block, on every branch, a `git push` that may skip the pre-push hook (`--no-verify`,
`core.hooksPath` set by `-c`, `--config-env`, `GIT_CONFIG_PARAMETERS` or `GIT_CONFIG_KEY_<n>`, or a config file it
does not read: `-c include.path=…`, `GIT_CONFIG_GLOBAL`, `GIT_CONFIG_SYSTEM`), an assignment or `export` of
`GIT_CONFIG_*` naming `core.hooksPath`, any `git config` write of `core.hooksPath` (set, `--unset`, `--unset-all`,
`unset`), and `git send-pack` / `git http-push`, which push without the hook.
Refs: ADR 0001, task #0016 (decided by: project owner, 2026-11-14, task #0016)

#### Scenario: hook bypass on a task branch
- **GIVEN** a repo that takes task branches, with a task branch checked out
- **WHEN** the agent runs `git push --no-verify origin <branch>`, `git -c core.hooksPath=/dev/null push …` (any
  case of the key), `git --config-env=core.hooksPath=H push …`, or the push with `GIT_CONFIG_*` variables naming
  `core.hooksPath`
- **THEN** the guard blocks the command and names the pre-push hook

#### Scenario: hooks moved or skipped another way
- **GIVEN** any configured repo
- **WHEN** the agent runs `git config core.hooksPath <dir>`, `git config --unset core.hooksPath`,
  `export GIT_CONFIG_PARAMETERS="'core.hooksPath=…'"`, `GIT_CONFIG_GLOBAL=f git push …`,
  `git -c include.path=f push …`, `git send-pack …` or `git http-push …`
- **THEN** the guard blocks the command; `git send-pack` is pointed to `git push`; `git config --get core.hooksPath`
  is let through

### Requirement: Commands are found inside wrappers and nested shells
Every check above SHALL apply to a command behind shell keywords (`{`, `!`, `if`/`then`, `do`, `case … )`),
`VAR=` prefixes (`GIT_DIR` / `GIT_WORK_TREE` count as `--git-dir` / `--work-tree`), wrappers (`command`, `env` with
`-C` and `-S`, `time`, `exec`, `nohup`, `nice`, `timeout`, `stdbuf`, `setsid`, `sudo`, `doas`, `flock`, `ionice`,
`xargs`, `builtin`, `coproc`, `busybox`), and inside the shell text a command runs (`sh -c`/`bash -c` and other
shells, a shell's stdin from a heredoc, a here-string or a pipe from a literal `echo`/`printf`, `eval`, `trap`,
`su -c`, `script -c`, `watch`, `find -exec`, `git rebase -x`, `git submodule foreach`, `git bisect run`, a git shell
alias). Nested text starts from
the state of the outer line; a child process (`sh -c`, xargs, find) keeps a branch switch for the rest of the line
but not a `cd`, `eval` keeps both. A command word the guard cannot read (a variable or substitution) SHALL count as
git with the words after it, and the words after it count as a command of their own (`$SUDO git push …`); when
nothing after it can be read (`bash -c "$CMD"`, `eval "$X"`, a bare `$C`, a shell reading a pipe from another
program), it is blocked only in a repo that takes task branches with the base checked out. Nesting deeper than five levels SHALL be blocked.
Refs: ADR 0001, task #0016 (decided by: project owner, 2026-11-14, task #0016)

#### Scenario: wrappers and shell syntax
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** the agent runs `FOO=1 git merge x`, `{ git merge x; }`, `if true; then git merge x; fi`, `! git merge x`,
  `env git merge x`, `timeout 5 git merge x`, `for b in x; do git merge $b; done` or `case a in a) git merge x;; esac`
- **THEN** the guard blocks the command

#### Scenario: nested shells
- **GIVEN** a repo that takes task branches
- **WHEN** the agent runs `bash -c "git merge x"` or `eval git merge x` with `main` checked out, or
  `bash -c 'git switch main' && git merge x` from a task branch
- **THEN** the guard blocks the command; `bash -c 'git merge main'` on a task branch is let through

#### Scenario: a shell reading its stdin
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** the agent runs `echo 'git merge x' | bash`, `bash <<< 'git merge x'`, `bash <<'EOF'` with
  `git merge x` in the body, or `curl … | bash`; or `bash <<'EOF'` with `gh pr merge 12` anywhere
- **THEN** the guard blocks the command; `bash <<'EOF'` with `pytest -q` and `echo 'pytest -q' | bash` are let
  through, and `cat <<'EOF' > notes.md` keeps its body as plain text

#### Scenario: a command after a variable
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** the agent runs `${S:-} git merge x`, `$E git merge x`, `$(echo env) git merge x` or `$X gh pr merge 12`
- **THEN** the guard blocks the command; `$PYTHON -m pytest -q`, `$(which python3) -m pytest -q` and
  `${VENV:-.venv}/bin/pytest -q` are let through

#### Scenario: command word not a literal git
- **GIVEN** a repo that takes task branches, with `main` checked out
- **WHEN** the agent runs `{git,merge,x}`, `$(echo git) merge x` or `${G:-git} merge x`
- **THEN** the guard blocks the command

#### Scenario: unreadable command text
- **GIVEN** a repo that takes task branches
- **WHEN** the agent runs `bash -c "$CMD"` or `eval "$X"`
- **THEN** the guard blocks the command with `main` checked out and lets it through on a task branch or outside a
  repo (`eval "$(pyenv init -)"`)

#### Scenario: normal work
- **GIVEN** a repo that takes task branches, on any branch
- **WHEN** the agent runs `bash -c 'pytest -q'`, `git ls-files | xargs grep foo`, `env FOO=1 make test`,
  `time pytest`, `command -v git`, `python3 -c '…'` or `$VENV/bin/python -m pytest`
- **THEN** the guard lets the command through

## Known limits of L1
Layer L1 parses shell text; ADR 0001 states it is best effort. Known commands it does not see (their rows in
`tests/guard_variants.py` say so):
- a symbolic ref that aliases the base (`git symbolic-ref refs/heads/al refs/heads/main`) and a later write through
  it;
- `branch.<base>.merge` pointing at another branch, so a plain `git pull` on the base merges it;
- `git config branch.<base>.merge …` or `git -c branch.<base>.merge=… -c branch.<base>.remote=. pull`: the same
  upstream poisoning set in the same line;
- `git branch --set-upstream-to=<x>` / `git branch -u <x> <base>` before `git merge` or `git pull`;
- `git remote set-url origin <other>` before `git pull`;
- `git remote rename origin <old>` + `git remote add origin <other>` before `git pull origin <base>` (a new
  remote under another name, `git remote add evil … && git pull evil <base>`, is blocked);
- interpreters and script files: `python3 -c "subprocess.run(['gh', 'pr', 'merge', …])"` (N8), `bash x.sh`,
  `source x.sh` and `. <(echo …)` (sourced text), make or npm scripts;
- `parallel git merge ::: x` (GNU parallel builds its commands from `:::` lists);
- HTTP clients that call the REST API directly (`curl -X PUT …/pulls/12/merge`);
- command text it cannot read, outside a repo on the base: `C='gh pr merge 12'; $C`, `bash -c "$CMD"` or
  `curl … | bash` from a task branch or the project dir (decided by: project owner, 2026-11-14, task #0016);
- a `GIT_CONFIG_GLOBAL` / `GIT_CONFIG_SYSTEM` exported earlier in the line or in an earlier command;
- git config values that run commands (`core.pager`, `sequence.editor`, `core.sshCommand`), gh extensions;
- `gh api` calls whose method and path look like reads but are not (the guard trusts GET).

## Known limits of L2
ADR 0003 states what the pre-push hook does not see:
- `git push --no-verify` and a `core.hooksPath` override (`-c`, env, config write) skip the hook; L1 blocks the
  literal forms;
- plumbing pushes, `git send-pack` and `git http-push`, run no pre-push hook; L1 blocks them by name;
- a command that deletes or rewrites `.git/hooks/pre-push`;
- pushes from other clones of the remote;
- a repo that is not cloned at render time gets the hook on the next render.
