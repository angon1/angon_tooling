# env-guard

## Purpose
The PreToolUse hook `components/env/hooks/env_guard.py` (logic: `angon/guards/env.py`) keeps env values out of the agent's context and out of
files: it blocks reads of env files, environment dumps and printing of secret variables. It is an accident
guard, not a security boundary. Env access modes per repo (`allowed` | `local` | `forbidden`, ADR 0007) decide
what is open. This file covers the cases added in tasks #0028, #0048 and #0231; the rest of the capability is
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
Inside `envrun <repo> [<repo> ...] -- <command>` the guard SHALL treat the names defined in the env files of each
named repo that is not `allowed` like mapped system env names: `<repo>/.env` of a `local` repo, `<repo>/.env` and
`<repo>/.env.local` of a `forbidden` one. Printing one with `echo`/`printf` is blocked, using it in a command is
not.
Refs: task #0028, task #0048, ADR 0007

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

### Requirement: Env access mode per repo
The guard SHALL apply the env access mode of the repo that holds the touched env file: `repos[].env_access`,
else the project default `env.access`, else `forbidden`. `allowed` opens the repo's env files, `local` opens only
its top-level `.env.local`, `forbidden` opens none. The block message SHALL name the repo, its mode and what the
mode opens.
Refs: ADR 0007, task #0048

#### Scenario: allowed repo
- **GIVEN** `svc-api` has `env_access: allowed`
- **WHEN** the agent Reads or edits `svc-api/.env`, or runs `cat svc-api/.env.production`
- **THEN** the hook allows it

#### Scenario: local repo opens .env.local
- **GIVEN** `svc-web` has `env_access: local` and git ignores `svc-web/.env.local`
- **WHEN** the agent Reads or Writes `svc-web/.env.local`, or runs `echo A=1 >> svc-web/.env.local`
- **THEN** the hook allows it

#### Scenario: local repo keeps .env closed
- **GIVEN** `svc-web` has `env_access: local`
- **WHEN** the agent Reads `svc-web/.env`, `svc-web/.env.production` or `svc-web/sub/.env.local`
- **THEN** the hook blocks it and the message names `web`, `local` and `svc-web/.env.local`

#### Scenario: forbidden is the default
- **GIVEN** no `env.access` and no `env_access` in the config
- **WHEN** the agent touches any env file, dumps the env or prints a mapped name
- **THEN** the hook blocks it as before task #0048

### Requirement: Local mode needs a gitignored .env.local
In a `local` repo the guard SHALL open `<repo>/.env.local` only when git ignores it.
Refs: ADR 0007, task #0048

#### Scenario: not ignored
- **GIVEN** `svc-web` is `local` and its `.gitignore` lacks `.env.local`
- **WHEN** the agent Reads or Writes `svc-web/.env.local`
- **THEN** the hook blocks it and tells the agent to add `.env.local` to `svc-web/.gitignore`

### Requirement: The process env follows the project default
Dumps of the process env (`env`, `printenv`, `set`, `export -p`), printing a mapped system name,
`/proc/*/environ` and env files outside every repo SHALL follow the project default `env.access`.
`envrun <repos> -- <dump>` SHALL pass only when the default and every named repo are `allowed`.
Refs: ADR 0007, task #0048

#### Scenario: allowed default
- **GIVEN** `env.access` is `allowed`
- **WHEN** the agent runs `env` or `echo "$QA_DB_URL"`
- **THEN** the hook allows it

#### Scenario: dump through a forbidden repo
- **GIVEN** `env.access` is `allowed` and `svc-api` is `forbidden`
- **WHEN** the agent runs `envrun api -- env`
- **THEN** the hook blocks it

### Requirement: Targets outside one repo take the strictest mode
The guard SHALL apply the strictest configured mode (the default and every repo's) when it cannot place a
target in one repo: a relative env path in a Bash line that contains `cd`, Grep/Glob based above the repos, an
unparseable command, `compose config` run outside a repo. Relative paths otherwise resolve against the event cwd
(`git -C <dir>`: that dir). Commands that read files elsewhere (`find`, `fd`, `xargs`, `env -C`) are not followed:
see Known limits.
Refs: ADR 0007, ADR 0008, task #0048, task #0050

#### Scenario: cd plus a relative path
- **GIVEN** `env.access` is `allowed` and `svc-api` is `forbidden`
- **WHEN** the agent runs `cd svc-api && cat .env` (or `cd svc-web && cat .env`)
- **THEN** the hook blocks it

#### Scenario: event cwd inside an allowed repo
- **GIVEN** `svc-api` is `allowed` and the shell's cwd is `svc-api`
- **WHEN** the agent runs `cat .env`
- **THEN** the hook allows it

#### Scenario: search above the repos
- **GIVEN** one repo is not `allowed`
- **WHEN** the agent Globs `**/.env` from project_dir
- **THEN** the hook blocks it

### Requirement: envrun layers .env.local over .env
`envrun <repo> -- <command>` SHALL load `<repo>/.env` and then `<repo>/.env.local`, when it exists, over the
process env, in every mode; `envrun --names` SHALL list the `.env.local` names marked `(.env.local)`.
Refs: ADR 0007, task #0048

#### Scenario: override
- **GIVEN** `svc-api/.env` sets `X=base` and `svc-api/.env.local` sets `X=local`
- **WHEN** the agent runs `envrun api -- <command>`
- **THEN** the command sees `X=local`

### Requirement: envrun says what to do about missing names
`envrun --check <repo>` SHALL, when names of `.env.example` are missing from `.env`, add a line naming
`envrun --sync <repo>` and that the user fills in a real secret themselves; `envrun --system` SHALL say for a
missing system env name that the user exports it in `~/.bashrc` and restarts Claude Code. The always-loaded
`CLAUDE.md` does not repeat these steps.
Refs: ADR 0015 ("Carriers on demand (task #0139)"), task #0139

#### Scenario: missing name
- **GIVEN** `svc-api/.env.example` lists `API_KEY` and `svc-api/.env` does not
- **WHEN** the agent runs `envrun --check api`
- **THEN** it exits 1 and names `envrun --sync api` and the user filling in a real secret

### Requirement: Invalid env access is rejected
`apply-config` and `render` SHALL reject an `env.access` or `repos[].env_access` value other than `allowed`,
`local`, `forbidden`, and an `env` that is not a map with only `access`.
Refs: ADR 0007, task #0048

#### Scenario: typo
- **WHEN** the config sets `env.access` to `open`
- **THEN** `apply-config` exits 1 and lists the valid values

### Requirement: Glob words that can match env files are checked
A Bash shell word with glob characters (`*`, `?`, `[...]`) SHALL be judged by its name only, never expanded on the
filesystem. When its last path part has a literal character and could match an env file name (`.env`, `.envrc`,
`.env.local`, `.env.x`, `x.env`) or writes `.env` literally in the name (`.env.prod*`, `prod*.env`), it SHALL take the mode of its literal directory prefix (relative to the event
cwd, `git -C <dir>`: that dir; outside every repo the project default); a glob in the directory part, or a
relative glob word in a line with `cd`, SHALL take the strictest configured mode. Only `allowed` opens it.
Example-only matches and globs such as `*.py`, `src/*` or `**/*.so` SHALL pass without touching the filesystem.
Refs: ADR 0007, ADR 0008, task #0049, task #0050

#### Scenario: glob in the directory part
- **GIVEN** `svc-api` is `forbidden`
- **WHEN** the agent runs `cat svc-*/.env` or `head **/.env*`
- **THEN** the command is blocked

#### Scenario: glob in an allowed repo
- **GIVEN** `svc-api` is `allowed`
- **WHEN** the agent runs `cat svc-api/.e*`
- **THEN** the command passes

#### Scenario: cd plus a glob
- **GIVEN** `svc-api` is `allowed`, `svc-web` is not, and the shell's cwd is `svc-api`
- **WHEN** the agent runs `cd ../svc-web && cat .en*`
- **THEN** the command is blocked (strictest mode)

#### Scenario: ordinary glob
- **WHEN** the agent runs `ls *.py`, `grep -r foo src/*`, `cat .env.exam*` or `du -ch /usr/lib/**/*.so`
- **THEN** the command passes at once

### Requirement: Exclude patterns are not paths
The guard SHALL skip the value of `--exclude` and `--exclude-dir` (written `--exclude=<v>` or `--exclude <v>`, any
command: rsync, tar, grep), since it names files the command does not touch. Every other word of the command is
checked as before, so a real env path next to an exclude is still blocked. `--exclude-from`, `--include` and other
flags are not skipped: `--exclude-from <file>` makes the command read that file.
Refs: task #0231, task #0245 (Opus review R2)

#### Scenario: rsync excluding .env
- **WHEN** the agent runs `rsync -a --exclude='.env' svc-api/ backup/` or `tar czf x.tgz --exclude .env svc-api`
- **THEN** the hook allows it

#### Scenario: exclude next to a real env path
- **WHEN** the agent runs `rsync -a --exclude=.env svc-api/.env.prod host:`
- **THEN** the hook blocks it

#### Scenario: exclude list read from an env file
- **WHEN** the agent runs `rsync -a --exclude-from=.env svc-api/ backup/`
- **THEN** the hook blocks it (rsync reads `.env`)

## Known limits
- Application or test output (tracebacks, a settings object's repr) and interpreters printing `os.environ`.
- Container env: `docker compose exec <svc> env|printenv`, `docker inspect` without `--format`. Not blocked; the
  env rules in the rendered `CLAUDE.md` tell the agent not to print it (soft rule).
- A bare `config` word as an argument of another compose subcommand (`docker compose run app config`) is
  blocked too.
- `cd` is not tracked: any relative env path in a line with `cd` takes the strictest mode, even when the `cd`
  leads into an `allowed` repo (name the file by its path from project_dir instead).
- `local` opens no directory search: a Grep/Glob for env files inside a `local` repo is blocked unless its `path`
  is the `.env.local` file itself.
- `compose config` reads the mode of the cwd's repo; `-f` and `--project-directory` are not read.
- A bare env name is placed at the cwd (or the `git -C` dir); commands that read elsewhere are not followed:
  `find svc-web -name .env -exec cat {} +`, `find . -name .env | xargs cat`, `fd`, `env -C svc-web cat .env`.
  With the default `forbidden` they are blocked; with an open project default (`env.access: allowed`) and a
  closed repo they pass (ADR 0008).
- Globs are judged by name, not expanded: a last part with no literal character (`cat config/*`) passes even when
  it would hit `config/prod.env`; a quoted glob is treated as a glob; brace forms (`.en{v,x}`) and `?` after
  `.env` (`.env?`) name no env file and pass; in a `local` repo a glob is closed: name `.env.local` literally.
  A glob whose literal text after `.env` starts an example suffix (`.env.exam*`, but also `.env.s*`, `.env.t*`)
  passes, even though `.env.s*` could hit `.env.staging`.
- Exclude values are skipped by flag name only, whatever the value holds; short forms (`tar -X <file>`),
  `--exclude-from` and `--filter`/`--include` are not skipped and stay blocked when their value names an env file.
