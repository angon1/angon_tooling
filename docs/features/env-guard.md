# env-guard

## Purpose
The PreToolUse hook `modules/env/hooks/env_guard.py` keeps env values out of the agent's context and out of
files: it blocks reads of env files, environment dumps and printing of secret variables. It is an accident
guard, not a security boundary. This file covers the cases added in task #0028; the rest of the capability is
documented when a task changes it.

## Requirements

### Requirement: Compose config is a dump
The guard SHALL block `docker compose config|convert` and `docker-compose config|convert`, also behind
`envrun`, unless a names-only flag (`--services`, `--volumes`, `--profiles`, `--images`, `-q`, `--quiet`) is given.
Refs: task #0028

#### Scenario: compose config behind envrun
- **WHEN** the agent runs `envrun api -- docker compose config`
- **THEN** the hook blocks it

#### Scenario: names only
- **WHEN** the agent runs `docker compose config --services`
- **THEN** the hook allows it

### Requirement: Repo env names are secrets under envrun
Inside `envrun <repo> [<repo> ...] -- <command>` the guard SHALL treat the names defined in each `<repo>/.env`
like mapped system env names: printing one with `echo`/`printf` is blocked, using it in a command is not.
Refs: task #0028

#### Scenario: echo a repo secret
- **GIVEN** `svc-api/.env` defines `API_KEY`
- **WHEN** the agent runs `envrun api -- sh -c 'echo $API_KEY'`
- **THEN** the hook blocks it

#### Scenario: use a repo secret
- **GIVEN** `svc-api/.env` defines `API_KEY`
- **WHEN** the agent runs `envrun api -- sh -c 'curl -H "X-Key: $API_KEY" http://localhost'`
- **THEN** the hook allows it

### Requirement: `.envrc` and `/proc/*/environ` are env files
The guard SHALL block reading or writing `.envrc` and `/proc/<pid>/environ` through Read/Edit/Write, Grep/Glob
and Bash, like `.env`.
Refs: task #0028

#### Scenario: direnv file
- **WHEN** the agent runs `cat .envrc` or Reads `svc-api/.envrc`
- **THEN** the hook blocks it

#### Scenario: process environment
- **WHEN** the agent runs `cat /proc/self/environ`
- **THEN** the hook blocks it

## Known limits
- Application or test output (tracebacks, a settings object's repr) and interpreters printing `os.environ`.
- Container env: `docker compose exec <svc> env|printenv`, `docker inspect` without `--format`. Not blocked; the
  env rules in the rendered `CLAUDE.md` tell the agent not to print it (soft rule).
- A bare `config` word as an argument of another compose subcommand (`docker compose run app config`) is
  blocked too.
