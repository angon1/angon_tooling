# patterns

## Purpose
The component `patterns` (package `adaptation`, in preset `recommended`) notices repeated work so the tooling can
offer to turn it into a project skill built from a recipe (`recipes.md`). A PostToolUse hook
(`components/patterns/hooks/pattern_count.py`, logic: `angon/patterns.py`, matcher `Bash|mcp__.*`) counts each
call under an argument-light key in `.claude/angon/state/patterns.json`: calls, distinct sessions (a ring of the last
3 short session ids), first and last day. At session start it proposes at most one repeated key as a project
skill and records the user's answer (task #0165). No config key; the key rules and limits are constants. Decided
by: project owner, 2026-11-24, tasks #0164, #0165, #0167. Refs: ADR 0025.

Key rule: from the first line of a Bash command, leading `cd`/`pushd` segments, `NAME=value` tokens and angon's
`envrun <repo> --` are dropped; the key is the program's basename plus the next token only when that token matches
`^[a-z][a-z0-9_.:-]*$` (`npm run`, `make test-api`, `docker compose`); an MCP call's key is `mcp__<server>`.
Not counted: shell basics, git, gh, wrapper programs and shell keywords (`for`, `while`, `if`, ...); bare
interpreters (`python3 -c ...`) and generic keys (bare `curl`, `npm install`, `pip install`, `uv pip`, `pnpm install`,
`yarn install`); angon's own commands (`.claude/angon/`, `angon_tooling/`, the ops Makefile targets); a call whose key
is the key of a repo's `test_command` or `lint_command` (also a narrowed test run); `mcp__angon-*`, `mcp__ide*`,
`mcp__claude_ai_*`. The keys are argument-light, not argument-free: a plain second token such as
`deploy-prod-key123` or a hostname is stored as the second word of a key in the local files; the export carries only
the program.

## Requirements

### Requirement: Deterministic counting, argument-light keys
The hook SHALL count every Bash and MCP call under the key of ADR 0025 and SHALL store no argument beyond one plain
second token, no path, env value, output or full session id; it SHALL never print and SHALL exit 0.
Refs: ADR 0025 · tasks #0164, #0167 · `tests/test_patterns.py`

#### Scenario: a command with an env prefix and arguments
- **GIVEN** the `adaptation` package
- **WHEN** the agent runs `FOO=1 npm run e2e --watch`
- **THEN** the state file counts key `npm run` (call + session), and stores no argument, path or env value

#### Scenario: excluded commands
- **GIVEN** a call of `uv run --no-project ... pytest` equal to a repo's test command, or `git status`, or
  `python3 .claude/angon/bin/tasks.py`
- **WHEN** the hook runs
- **THEN** nothing is counted

#### Scenario: narrowed test run
- **GIVEN** a repo test command `uv run --no-project --python 3.13 --with pytest pytest -q tests`
- **WHEN** the agent runs `uv run --no-project --python 3.13 --with pytest pytest -q tests/test_x.py`
- **THEN** nothing is counted (its key `uv run` is the test command's key)

#### Scenario: shell keywords and generic keys
- **GIVEN** a call of `for f in a b; do make e2e $f; done`, `if true; then make e2e; fi`, `npm install x` or
  `curl -s https://...`
- **WHEN** the hook runs
- **THEN** nothing is counted

#### Scenario: MCP servers
- **GIVEN** a call of `mcp__playwright__browser_click`
- **WHEN** the hook runs
- **THEN** key `mcp__playwright` is counted; `mcp__angon-<db>_ro__*`, `mcp__ide__*` and `mcp__claude_ai_*` are not

#### Scenario: missing or corrupt state
- **GIVEN** a missing or corrupt state file
- **WHEN** the hook runs
- **THEN** it exits 0, prints nothing and rewrites it

### Requirement: One proposal, consent, never is final
At session start (source `startup` or none) the `[angon status]` block SHALL show at most one pattern line: the Bash
or MCP key (≥ 3 sessions and ≥ 10 calls) last seen within 30 days and not answered `now` or `never`, with the most
sessions (then calls, then name). After `/compact`, `/clear` or a resume the line SHALL NOT be shown again. The line
names the key and its counts, the recipe (`angon_tooling/recipes/command-skill/README.md`, `mcp-skill` for an MCP
key) and the command that records the answer: `python3 .claude/angon/bin/patterns.py decide "<key>" now|not-now|never`
(allowlisted with `show`). The answer SHALL go to the project-owned `notes/angon_patterns.json`
(`{"version": 1, "decisions": {"<key>": {"answer", "date"}}}`), which render never prunes: `now` (build it) and
`never` hide the key for good, `not-now` resets its counters so it comes back at the next crossing. After `never` the
agent SHALL tell the user they can come back to it by reviewing the saved patterns (`patterns.py show`) or by asking.
Any other answer (also the earlier `yes`, `no`, `mute`) or a non-string date makes the file invalid: the status shows
one `Patterns unavailable: ...` line and `show` / `decide` exit 1 with a message.
Refs: ADR 0025 · tasks #0165, #0167 · `tests/test_patterns.py`

#### Scenario: one proposal
- **GIVEN** key `make test-api` counted 12 times in 3 sessions and no decision
- **WHEN** a session starts
- **THEN** the status block has exactly one pattern line naming the key, the recipe path and now / not-now / never

#### Scenario: two keys over threshold
- **GIVEN** two keys over threshold
- **WHEN** a session starts
- **THEN** only the one with more sessions is shown

#### Scenario: only at startup
- **GIVEN** a key over threshold
- **WHEN** the status is built after `/compact`, `/clear` or a resume
- **THEN** it has no pattern line

#### Scenario: MCP key needs the calls
- **GIVEN** key `mcp__playwright` counted 9 times in 3 sessions
- **WHEN** a session starts
- **THEN** it is not shown

#### Scenario: never is final
- **GIVEN** `decide make test-api never` (the output tells the agent to point the user to `patterns.py show`)
- **WHEN** later sessions start (also after render pruned an 8-day-old state file and new events re-crossed the
  threshold)
- **THEN** that key is never shown again

#### Scenario: not-now comes back
- **GIVEN** `decide <key> not-now`
- **WHEN** the key crosses the threshold again after new calls
- **THEN** it is shown again

#### Scenario: idle key
- **GIVEN** a key over threshold whose last call was more than 30 days ago
- **WHEN** a session starts
- **THEN** it is not shown

#### Scenario: old answers are not mapped
- **GIVEN** a decision with answer `mute`, or a date that is not a string
- **WHEN** a session starts, or `patterns.py show` runs
- **THEN** the status shows `Patterns unavailable: ...` and `show` exits 1 with a message (no traceback)

#### Scenario: nothing generated without consent
- **GIVEN** any answer
- **WHEN** it is recorded
- **THEN** no file outside `notes/angon_patterns.json` is created (a `not-now` only rewrites the disposable counters)

### Requirement: Export reduced to programs
`tasks.py stats --json` SHALL export each key and each decision reduced to its program (or `mcp__<server>`) plus
`has_second` (a second token existed), with the counts or the answer and date; no full key and no session id.
Refs: ADR 0025 · task #0167 · `tests/test_patterns.py`

#### Scenario: hostname not exported
- **GIVEN** key `ssh prod-db.internal.acme.com` in the state file
- **WHEN** `tasks.py stats --json` runs
- **THEN** its `patterns.keys` row is `{"key": "ssh", "has_second": true, ...}` and the hostname appears nowhere

### Requirement: Package off leaves nothing
Without the `adaptation` package render SHALL leave no PostToolUse entry, hook file or `state/patterns.json` of the
component (ADR 0022).
Refs: ADR 0022, 0025 · task #0164 · `tests/test_disabled_component.py`

#### Scenario: package off
- **GIVEN** a project without `adaptation`
- **WHEN** render runs
- **THEN** no PostToolUse entry, hook file or `state/patterns.json` remains
