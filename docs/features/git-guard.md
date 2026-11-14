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

#### Scenario: task branch and tags
- **GIVEN** a repo that takes task branches, with a task branch checked out
- **WHEN** the agent pushes the task branch (`git push -u origin <branch>`, `git push origin HEAD`, `git push`),
  deletes another task branch, or pushes tags
- **THEN** the guard lets the command through

#### Scenario: trunk repo
- **GIVEN** a repo with `workflow: trunk`, on the base branch
- **WHEN** the agent runs `git push origin main`, `git push` or `git push --all origin`
- **THEN** the guard lets the command through; with `--force`, `+main`, `--mirror` or `--delete main` it blocks
