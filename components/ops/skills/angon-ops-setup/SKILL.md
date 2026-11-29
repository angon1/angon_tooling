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
- the env: each repo's values live in its gitignored `.env` (`.claude/angon/bin/envrun --names <repo>`, names
  only). Compose reads `<project dir>/.env` by itself. Run it with `--project-directory <repo>` (the repo
  holding the compose file), so `${VAR}` interpolation and `env_file: .env` both read that one file;
- **a second source for the same variables** (e.g. an `env_file:` pointing at another repo's dotenv, or
  values duplicated across repos): report it to the user and propose one source. Do not change the compose
  file yourself here; that is a task in the infra repo.
- credentials written into compose text (e.g. `user:${PASSWORD}@host` URLs): report them too — secret
  scanners flag them; the fix is the same kind of infra task.
If there is no way to run the services yet (empty repos), say so and keep only `help`, `fresh-main` and
`test` working — the rest keeps the "not configured yet" message.

## 2. Write the Makefile
Keep the seeded header, `help`, `fresh-main`, `roadmap` and the closing `-include .claude/angon/tips.mk`. Targets (each with a `## description` for `make help`):
- `up` — start everything detached (`docker compose ... up -d --build` or the stack's equivalent);
- `down` — stop and remove containers, **keep volumes** (never `-v` here);
- `restart` — `s=<service>` restarts one service, empty restarts all (rebuild when the image is built
  locally: `up -d --build --no-deps $(s)`);
- `logs` — **bounded, never follows**: `logs --no-color --timestamps --tail=$(n) $(s)` (agents use this);
- `logs-follow` — the same with `-f`, for the user's own terminal only;
- `ps` — services, state and health;
- `status` — `ps` plus a quick health probe of each HTTP service (`curl -fsS` against its health endpoint,
  host port from the env var with the compose default), one line per service;
- `test` — every repo's test command, each in its own dir (`$(ENVRUN) <repo> --` only for a command that
  needs env and does not read the repo's `.env` itself); repos without tests are skipped;
- optional: `db-shell`, `migrate`, `seed` (only if the stack has them); `reset-db` (drops volumes) only if
  the user asks for it, and it must print what it will delete and require `CONFIRM=yes`.
Rules:
- never write values into the Makefile, never `source` or `--env-file` a `.env`: compose and the apps read
  their repo's `.env` themselves;
- compose: `-f <repo>/compose.yaml` (and `--project-directory` if relative paths need it), so targets work
  from project_dir;
- recipes are tab-indented; mark targets `.PHONY`.

## 3. Verify
- `make -n up down restart logs ps status test` — every target expands;
- if the services can run now and the user agrees: `make up`, `make status`, `make logs n=50`, and report.
Report the target list (`make help`) to the user. Day-to-day use: `/angon-ops`.
