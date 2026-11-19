# guards

## Purpose
The PreToolUse guard hooks (`tooling_guard.py` in core, `env_guard.py`, `git_guard.py`, `tmp_guard.py`) block an
agent's tool call by exiting 2. Claude Code treats any other non-zero exit as non-blocking, so a guard that crashes
would let the call through; this capability makes every guard fail closed. The rules of each guard live in its own
file ([env-guard.md](env-guard.md), [git-guard.md](git-guard.md)).

## Requirements

### Requirement: A crashing guard blocks
Every PreToolUse guard SHALL exit 2 on an uncaught exception, with a message on stderr that names the guard, the
exception, and says the user can run the command themselves with `!`. Other hooks (session status, statusline,
context monitor, usage guard, report capture) stay fail-open.
Refs: task #0110

#### Scenario: guard crashes on its input
- **GIVEN** a rendered project with the tooling, env, git and tmp guards
- **WHEN** a guard gets input it crashes on (e.g. a JSON value that is not an event object)
- **THEN** it exits 2 and prints `<guard>: crashed (<ExcType>: <message>) — blocked to be safe`, plus the hint to
  run the command yourself with `! <command>` if it is fine
