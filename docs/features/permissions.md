# permissions

## Purpose
Permission rules that render writes into `.claude/settings.json` when the `permissions` component is on: an
allowlist for read-only and bookkeeping commands, and each repo's git level (`repos[].git`) as `ask`/`allow`
rules that Claude Code enforces in every permission mode (ADR 0005).

## Requirements

### Requirement: Git level becomes permission rules
Render SHALL write, for each repo path `p`, rules for `git -C p commit|add|push` that follow the repo's git level
(`ask`: commit and push asked; `commit`: commit and add allowed, push asked; `push`: all allowed). The cwd forms
`git commit|add|push` run in any directory, so render SHALL write them only as `ask` rules (when the strictest
level of all repos asks) and never as `allow` rules. `gh pr create` SHALL follow the strictest level, `allow`
included. A repo without a `git` key has level `commit`.
Refs: ADR 0005, ADR 0008, task #0023, task #0050

#### Scenario: level ask
- **GIVEN** a repo `svc` with `"git": "ask"` and the permissions component on
- **WHEN** the project is rendered
- **THEN** `Bash(git -C svc commit *)`, `Bash(git -C svc push *)` and `Bash(gh pr create *)` are `ask` rules,
  so Claude Code prompts for every commit and push, also in auto and bypassPermissions mode

#### Scenario: level commit (default)
- **GIVEN** a repo `svc` with `"git": "commit"`, or no `git` key
- **WHEN** the project is rendered
- **THEN** `git -C svc commit` and `git -C svc add` are `allow` rules, and `git -C svc push`, `git push` and
  `gh pr create` are `ask` rules; `git commit` and `git add` get no rule (the mode's normal prompt applies)

#### Scenario: level push
- **GIVEN** a repo `svc` with `"git": "push"`
- **WHEN** the project is rendered
- **THEN** `git -C svc commit|add|push` and `gh pr create` are `allow` rules and nothing of them is asked; the
  cwd forms `git commit|add|push` get no rule

#### Scenario: mixed repos, cwd form
- **GIVEN** repo `a` with `"git": "push"` and repo `b` with `"git": "commit"`
- **WHEN** the project is rendered
- **THEN** `git -C a push` is allowed, `git -C b push` is asked, the cwd form `git push` and `gh pr create`
  are asked (the strictest level wins), and no cwd form is an `allow` rule

#### Scenario: permissions component off
- **GIVEN** a project without the permissions component
- **WHEN** the project is rendered
- **THEN** no commit or push rules are written; the level is only text in CLAUDE.md and the agent prompts

### Requirement: Worktree slots get the repo's git rules
For a repo with `repos[].worktrees: N`, render SHALL write the repo's read-only git rules and its git level rules
(`git -C <path> commit|add|push`) also for its path in each slot `k = 1..N`: `worktrees/<root dir name>-<k>`, plus
`/<prefix>` for a monorepo part (no rule for the bare slot root, as there is none for the bare git root). Repos
without the key render exactly as before.
Refs: ADR 0029 decision 10, task #0212

#### Scenario: git in a slot at level push
- **GIVEN** repo `svc-api` with `"git": "push"` and `worktrees: 2`
- **WHEN** the project is rendered
- **THEN** `git -C worktrees/svc-api-1 status|...` and `git -C worktrees/svc-api-{1,2} commit|add|push` are
  `allow` rules, so git in a slot needs no prompt; at level `ask` the slot's commit and push are `ask` rules

#### Scenario: monorepo part
- **GIVEN** parts `mono/web` and `mono/api` with `worktrees: 2`
- **WHEN** the project is rendered
- **THEN** the rules name `worktrees/mono-1/web`, `worktrees/mono-2/web` (and the same for `api`)

### Requirement: Config rules pass through
Render SHALL append `permissions.allow`, `permissions.ask` and `permissions.deny` from the config to the
rendered rules, and keep the `ask` rules of other components (db write servers) next to the git level rules.
Refs: task #0023

#### Scenario: project ask rule
- **GIVEN** a config with `"permissions": {"ask": ["Bash(docker compose down *)"]}`
- **WHEN** the project is rendered
- **THEN** `.claude/settings.json` asks for that rule next to the git level rules

#### Scenario: db write server and git level
- **GIVEN** the db and permissions components with a `read_write` database `local`
- **WHEN** the project is rendered
- **THEN** the `ask` list holds both `mcp__angon-local_rw__*` and the git level rules
