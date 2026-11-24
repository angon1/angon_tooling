# patterns

## Purpose
The component `patterns` (package `adaptation`, in preset `recommended`) notices repeated work so the tooling can
offer to turn it into a project skill built from a recipe (`recipes.md`). A PostToolUse hook
(`components/patterns/hooks/pattern_count.py`, logic: `angon/patterns.py`, matcher `Bash|mcp__.*`) counts each
call under an argument-free key in `.claude/angon/state/patterns.json`: calls, distinct sessions (a ring of the last
3 short session ids), first and last day. No config key; the key rules and limits are constants. Decided by:
project owner, 2026-11-24, task #0164. Refs: ADR 0025.

Key rule: from the first line of a Bash command, leading `cd`/`pushd` segments, `NAME=value` tokens and angon's
`envrun <repo> --` are dropped; the key is the program's basename plus the next token only when that token matches
`^[a-z][a-z0-9_.:-]*$` (`npm run`, `make test-api`, `docker compose`); an MCP call's key is `mcp__<server>`.
Not counted: shell basics, git, gh and wrapper programs; bare interpreters (`python3 -c ...`); angon's own commands
(`.claude/angon/`, `angon_tooling/`, the ops Makefile targets); a call that starts with a repo's `test_command` or
`lint_command`; `mcp__angon-*`. Known gap: a plain token such as `deploy-prod-key123` passes the rule and is stored
as the second word of a key.

## Requirements

### Requirement: Deterministic counting, keys without arguments
The hook SHALL count every Bash and MCP call under the key of ADR 0025 and SHALL store no argument, path, env value,
output or full session id; it SHALL never print and SHALL exit 0.
Refs: ADR 0025 · task #0164 · `tests/test_patterns.py`

#### Scenario: a command with an env prefix and arguments
- **GIVEN** the `adaptation` package
- **WHEN** the agent runs `FOO=1 npm run e2e --watch`
- **THEN** the state file counts key `npm run` (call + session), and stores no argument, path or env value

#### Scenario: excluded commands
- **GIVEN** a call of `uv run --no-project ... pytest` equal to a repo's test command, or `git status`, or
  `python3 .claude/angon/bin/tasks.py`
- **WHEN** the hook runs
- **THEN** nothing is counted

#### Scenario: MCP servers
- **GIVEN** a call of `mcp__playwright__browser_click`
- **WHEN** the hook runs
- **THEN** key `mcp__playwright` is counted; `mcp__angon-<db>_ro__*` is not

#### Scenario: missing or corrupt state
- **GIVEN** a missing or corrupt state file
- **WHEN** the hook runs
- **THEN** it exits 0, prints nothing and rewrites it

### Requirement: Package off leaves nothing
Without the `adaptation` package render SHALL leave no PostToolUse entry, hook file or `state/patterns.json` of the
component (ADR 0022).
Refs: ADR 0022, 0025 · task #0164 · `tests/test_disabled_component.py`

#### Scenario: package off
- **GIVEN** a project without `adaptation`
- **WHEN** render runs
- **THEN** no PostToolUse entry, hook file or `state/patterns.json` remains
