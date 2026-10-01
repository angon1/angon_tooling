---
name: angon-ops-setup
description: Write or refresh the project's helper Makefile in project_dir — targets to start, stop, restart, inspect and test the project's services (docker compose and/or dev servers) through envrun, plus fresh-main. Use when the user asks for a Makefile / run scripts / helper commands, when `make up` says "not configured yet", or after the stack changed (new service, compose file moved).
argument-hint: "[what to add or change]"
---

# angon-ops-setup

Write `Makefile` in project_dir (it is project-owned: you write it, re-renders never touch it).
Arguments: `$ARGUMENTS`

## 1. Find how the project runs
Read only what you need (use **angon-code-searcher** for large repos):
- compose files: `compose.yaml` / `docker-compose.yml` in the repos (an infra repo, or per app repo); their
  services, healthchecks, ports, profiles, and which env file / variables they expect (`.env.example`);
- per repo: how it runs outside docker (README, package scripts, Makefile, pyproject) and its test command
  (Repos table in CLAUDE.md);
- the env aliases: `.claude/angon/bin/envrun --names <alias>` (names only) — which alias holds the compose
  variables (often the infra repo's alias);
- **`env_file:` entries in the compose files:** a service that loads a repo-local dotenv does not get the values
  that `envrun` injects — they only feed `${VAR}` interpolation. Report every such service to the user, with
  the variables involved, and propose switching to `environment: {VAR: ${VAR}}` (the docker-compose profile
  rule). Do not change the compose file yourself here; that is a task in the infra repo.
- credentials written into compose text (e.g. `user:${PASSWORD}@host` URLs): report them too — secret
  scanners flag them; the fix is the same kind of infra task.
If there is no way to run the services yet (empty repos), say so and keep only `help`, `fresh-main` and
`test` working — the rest keeps the "not configured yet" message.

## 2. Write the Makefile
Keep the seeded header, `help` and `fresh-main`. Targets (each with a `## description` for `make help`):
- `up` — start everything detached (`docker compose ... up -d --build` or the stack's equivalent);
- `down` — stop and remove containers, **keep volumes** (never `-v` here);
- `restart` — `s=<service>` restarts one service, empty restarts all (rebuild when the image is built
  locally: `up -d --build --no-deps $(s)`);
- `logs` — **bounded, never follows**: `logs --no-color --timestamps --tail=$(n) $(s)` (agents use this);
- `logs-follow` — the same with `-f`, for the user's own terminal only;
- `ps` — services, state and health;
- `status` — `ps` plus a quick health probe of each HTTP service (`curl -fsS` against its health endpoint,
  host port from the env var with the compose default), one line per service;
- `test` — every repo's test command, each in its own dir, through envrun if it needs env;
- optional: `db-shell`, `migrate`, `seed` (only if the stack has them); `reset-db` (drops volumes) only if
  the user asks for it, and it must print what it will delete and require `CONFIRM=yes`.
Rules:
- every command that needs env runs as `$(ENVRUN) <alias> -- <command>`; never write values, never `source`
  env files, never `--env-file envs/...`;
- compose: `-f <repo>/compose.yaml` (and `--project-directory` if relative paths need it), so targets work
  from project_dir;
- recipes are tab-indented; mark targets `.PHONY`.

## 3. Verify
- `make -n up down restart logs ps status test` — every target expands;
- if the services can run now and the user agrees: `make up`, `make status`, `make logs n=50`, and report.
Report the target list (`make help`) to the user. Day-to-day use: `/angon-ops`.
