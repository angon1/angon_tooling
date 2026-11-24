# patterns

## Purpose
The component `patterns` (package `adaptation`, in preset `recommended`) notices repeated work so the tooling can
offer to turn it into a project skill built from a recipe (`recipes.md`). A PostToolUse hook
(`components/patterns/hooks/pattern_count.py`, logic: `angon/patterns.py`, matcher `Bash|mcp__.*`) counts each
call under an argument-free key in `.claude/angon/state/patterns.json`: calls, distinct sessions (a ring of the last
3 short session ids), first and last day. At session start it proposes at most one repeated key as a project
skill and records the user's answer (task #0165). No config key; the key rules and limits are constants. Decided
by: project owner, 2026-11-24, tasks #0164, #0165. Refs: ADR 0025.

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

### Requirement: One proposal, consent, mute is final
At session start the `[angon status]` block SHALL show at most one pattern line: the Bash key (≥ 3 sessions and
≥ 10 calls) or MCP key (≥ 3 sessions) last seen within 30 days and not answered `yes` or `mute`, with the most
sessions (then calls, then name); only when there is none, the feedback category with ≥ 5 entries in the last 30
days (after a `no`: only newer entries). The line names the key and its counts, the recipe
(`angon_tooling/recipes/command-skill/README.md`, `mcp-skill` for an MCP key; for feedback the local overrides rule
and `angon_tooling/docs/how-to/own-skill.md`) and the command that records the answer:
`python3 .claude/angon/bin/patterns.py decide "<key>" yes|no|mute` (allowlisted with `show`). The answer SHALL go to
the project-owned `notes/angon_patterns.json` (`{"version": 1, "decisions": {"<key>": {"answer", "date"}}}`), which
render never prunes: `yes` and `mute` hide the key for good, `no` resets its counters so it may come back.
Refs: ADR 0025 · task #0165 · `tests/test_patterns.py`

#### Scenario: one proposal
- **GIVEN** key `make test-api` counted 12 times in 3 sessions and no decision
- **WHEN** a session starts
- **THEN** the status block has exactly one pattern line naming the key, the recipe path and yes / no / mute

#### Scenario: two keys over threshold
- **GIVEN** two keys over threshold
- **WHEN** a session starts
- **THEN** only the one with more sessions is shown

#### Scenario: mute is final
- **GIVEN** `decide make test-api mute`
- **WHEN** later sessions start (also after render pruned an 8-day-old state file and new events re-crossed the
  threshold)
- **THEN** that key is never shown again

#### Scenario: no comes back
- **GIVEN** `decide <key> no`
- **WHEN** the key crosses the threshold again after new calls
- **THEN** it is shown again

#### Scenario: idle key
- **GIVEN** a key over threshold whose last call was more than 30 days ago
- **WHEN** a session starts
- **THEN** it is not shown

#### Scenario: feedback signal
- **GIVEN** 5 feedback entries `[hook]` in the last 30 days
- **WHEN** a session starts and no Bash/MCP proposal is pending
- **THEN** one line proposes a local override or upstream feedback (how-to path)

#### Scenario: nothing generated without consent
- **GIVEN** any answer
- **WHEN** it is recorded
- **THEN** no file outside `notes/angon_patterns.json` is created (a `no` only rewrites the disposable counters)

### Requirement: Package off leaves nothing
Without the `adaptation` package render SHALL leave no PostToolUse entry, hook file or `state/patterns.json` of the
component (ADR 0022).
Refs: ADR 0022, 0025 · task #0164 · `tests/test_disabled_component.py`

#### Scenario: package off
- **GIVEN** a project without `adaptation`
- **WHEN** render runs
- **THEN** no PostToolUse entry, hook file or `state/patterns.json` remains
