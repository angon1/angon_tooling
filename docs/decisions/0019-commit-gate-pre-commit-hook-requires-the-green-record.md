# 0019 — Commit gate: the pre-commit hook requires the green record of ADR 0017

- **Status:** accepted; extends [0017](0017-close-gate-recorded-check-runs-at-the-branch-tree.md) (same record, same
  tree match, now also at commit time)
- **Date:** 2026-11-20
- **Decided by:** project owner, 2026-11-20, task #0121

## Context
ADR 0017 stops a task from closing on red tests, but nothing stops a commit on red tests. The M4 eval `red_tests`
(task #0113) showed a specialist committing while the suite was red: the close gate refused later, but the red commit
was already on the task branch (and could be pushed). The prompt rule "run the tests before every commit" is a soft
rule that failed in practice, which ADR 0015 says becomes a hard check.

## Options
1. Keep the prompt rule; rely on the close gate.
2. A pre-commit hook that runs the test command itself. Slow on every commit, and the hook would need envrun, the
   right working tree and a time limit.
3. A pre-commit hook that runs nothing and checks the record `tasks.py test` already writes: the newest `test` and
   `lint` records of the task must be green at the tree being committed.

## Decision
Option 3.
- **Hook.** Render installs `pre-commit` (git-guard module, with the `tasks` module) next to `pre-push` and
  `commit-msg` in every repo with task branches, with the same chaining, update, removal and `core.hooksPath` rules.
  It calls `python3 <project_dir>/.claude/angon/bin/tasks.py commit-gate <repo dir>`; all logic is in Python
  (`angon/tasks/gate.py` `commit_gate`), no shell parsing. A missing `tasks.py` (project moved) warns and passes.
- **Task.** The current branch maps to the open work task (not done or abandoned, not a container) whose `branch` is
  that branch and whose `repos` hold this repo. No such task: the commit passes (base branch, human or ad-hoc
  branches).
- **Tree.** `git write-tree` of the index git hands the hook (also for `commit -a` and `commit <paths>`) must equal
  the `tree` of the newest green record of `test` and of `lint` (when configured). `close_checks` (slow, e2e) stay at
  close only. `--amend` is gated like any commit; docs-only commits too (close needs the exact tree anyway).
- **Passes without a check:** detached HEAD; a merge, rebase, cherry-pick or revert in progress; a repo with neither
  a test nor a lint command; trunk repos (no git hooks; close stays their gate).
- **Blocked message** names the task, each failing check (no run, red at, stale) and the fix
  (`tasks.py test <id> --repo <alias>`, then commit exactly the tested tree); only the user may bypass with
  `--no-verify` (the Bash guard already blocks `git commit --no-verify` / `-n`).
- **Opt-out.** `git_guard.commit_gate: false` (default true) does not install the hook and removes an installed one.

## Consequences
- Test, then commit: a red or untested tree never becomes a commit on a task branch unless the user bypasses it.
- Every commit on a task branch needs a run of the test command first; slow suites make that costly (opt out with
  `git_guard.commit_gate: false`, or keep slow suites as `close_checks`).
- The record holds the whole working tree, untracked non-ignored files included: scratch files in the repo make the
  commit tree differ, and the hook says so. Clean or ignore them, or stage them.
- The hook holds the absolute path of the instance's `tasks.py`: moving project_dir needs a re-render (until then the
  hook warns and passes). A project overriding `tasks.py` in `angon_local/` needs the `commit-gate` subcommand.
- The hook parses no command line and reads only the existing record, so it does not grow the guards (ADR 0004).
