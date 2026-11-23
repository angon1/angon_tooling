---
paths:
  - "**/.env.example"
  - "**/.env.local"
---

# Env files: conventions and procedures
The hard rules are in "Environment variables" in CLAUDE.md; the commands in `.claude/angon/bin/envrun --help`.

## Access modes
- `forbidden`: no env file of the repo is open; values only through `envrun`.
- `local`: you may read and write `<repo>/.env.local` (top level, gitignored: add `.env.local` to the repo's
  `.gitignore` first if it is missing). Put your own local overrides there; `envrun` loads it over `.env`. Never
  touch `.env` itself.
- `allowed`: you may read and edit the repo's env files and print their values when the task needs it. Values still
  never go into tracked files, commits, task files or chat beyond what the task needs.
- A blocked command names the repo and its mode. Name env files by their path from project_dir: a relative env path
  in a line with `cd` takes the strictest mode.

## Where values live
- **Local values live only in each repo's `.env`**, gitignored and copied from `.env.example`, plus an optional
  gitignored `<repo>/.env.local` with overrides. Tools in the repo read them themselves (compose reads
  `<repo>/.env`, the app's settings loader reads its `.env`); for a command that does not, use `envrun`. Code reads
  config from environment variables only.
- **Remote resources** (QA/staging databases, external API keys) are never in a file. The user exports them in
  `~/.bashrc`; the config maps a key to the variable NAME (`system_env`, names only). Use one by its variable in a
  command (`curl -H "X-Api-Key: $NAME" ...`), or a database by its name through the db tooling; never print, check
  by hand, copy or store the value. `envrun --system` lists the names and says what to do with a missing one.

## `.env.example` = working local defaults
It lists every name with a value that brings the local stack up as-is. That includes dev-only credentials of
throwaway local containers (e.g. `POSTGRES_PASSWORD=angon`) and host-side URLs (`localhost:<published port>`): mark
them with a `# dev-only` comment. Real, shared or remote credentials and API keys never go there: leave them empty.

## Missing variable
1. Add it to the repo's `.env.example` (name plus its local default, or empty for a real secret).
2. Run `envrun --sync <repo>`.
3. A real secret: ask the user to fill it in in `<repo>/.env` themselves. Never ask for a secret in chat.

A repo with its own convention (direnv, a secret manager) keeps it. That is recorded in its repo rules, which win
over this file.
