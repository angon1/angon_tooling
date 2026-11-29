# doctor

## Purpose
`python3 angon_tooling/scripts/angon.py doctor` says what is wrong with a project's instance and how to fix it,
without changing anything. It runs the checks other parts of the tooling already make (session status, apply-config,
render) in one place. Server-side branch protection (layer L3) is not checked.

## Requirements

### Requirement: Read-only report with one fix line per problem
The doctor SHALL print `angon doctor: no problems found` and exit 0 when it finds nothing, and otherwise
`angon doctor: N problem(s)` followed by one `- <problem>` line and one `  fix: <what to do>` line per problem,
and exit 1. It SHALL write no file.
Refs: task #0151

#### Scenario: healthy instance
- **GIVEN** a rendered instance (core, git-guard, tasks; one repo with task branches), an unchanged config and
  Claude Code 2.1.x
- **WHEN** the doctor runs
- **THEN** it prints `angon doctor: no problems found`, exits 0 and no file under project_dir changed

### Requirement: Detected problems
The doctor SHALL report each of these:
- Claude Code outside the tested range (`TESTED_CLAUDE_CODE`, the same check as the session status; an unreadable
  version is not reported);
- `.claude/angon.config.json` that apply-config would reject (old schema with its migration steps, unknown key,
  any validation error);
- in each repo that gets the git hooks, a missing pre-push, commit-msg or pre-commit hook (absent, not angon's, or
  not executable), or `core.hooksPath` set (the hooks are inactive);
- an `angon_local/` override whose upstream file changed since the last render;
- a stale instance (tooling moved, config or `angon_local/` changed since the last render) or no render yet;
- a valid config that lacks keys the current version asks for (the same check as `angon.py init-step`), e.g.
  after an update.
Refs: task #0151, task #0197

#### Scenario: unsupported Claude Code
- **GIVEN** `claude --version` prints `2.2.0 (Claude Code)` and the tested range is 2.1–2.1
- **WHEN** the doctor runs
- **THEN** it reports `Claude Code 2.2.0 is outside the tested range 2.1–2.1` with a fix line and exits 1

#### Scenario: old schema or unknown key
- **GIVEN** the config has `"schema_version": 2`, or a key options.json does not list
- **WHEN** the doctor runs
- **THEN** it reports the apply-config error (the migration steps, or `unknown config keys: ...`) with the fix
  line "fix a copy in notes/angon.config.draft.json, then apply-config and render"

#### Scenario: missing git hook
- **GIVEN** a repo with task branches whose `.git/hooks/pre-push` (or commit-msg, pre-commit) was deleted
- **WHEN** the doctor runs
- **THEN** it reports `<repo>: the git <hook> hook is not installed` with the fix "run render"

#### Scenario: outdated override
- **GIVEN** an `angon_local/` file overriding an upstream file whose content differs from the one recorded at the
  last render
- **WHEN** the doctor runs
- **THEN** it reports the override with the fix "compare, merge or delete it, then render" (after that render the
  manifest records the new upstream file, as with render's own one-time warning)

#### Scenario: stale instance
- **GIVEN** the config changed after the last render
- **WHEN** the doctor runs
- **THEN** it reports `the instance is stale: angon.config.json changed since the last render` with the fix
  "render, then restart the session"

#### Scenario: config lacks keys the current version asks for
- **GIVEN** a rendered instance whose config then lost a key the current version asks for (`language`)
- **WHEN** the doctor runs
- **THEN** it reports `the config lacks keys this angon version asks for: language` with the fix "run
  `/angon-init` (or `angon.py init-step`), answer the missing keys in the draft, then apply-config, render and
  restart the session", and the stale-instance fix says to answer the missing keys first instead of "render"
- **AND** no draft is written
