---
name: angon-ops
description: Operate the project's running services through the project Makefile — start, stop, restart (all or one service), status/health, read logs (summarized, not dumped), run all tests, and put repos on a fresh base branch. Use when the user asks to run/start/stop/restart the app or a service, check what is running, see or diagnose logs/errors, or refresh repos to main.
argument-hint: "up | down | restart [service] | status | logs [service] | test | fresh-main [repos]"
---

# angon-ops

Arguments: `$ARGUMENTS` (or the user's words: "restart the api", "why does web fail?").
Everything goes through the project `Makefile` (`make help` lists the targets). If a target prints
"not configured yet", offer `/angon-ops-setup` and stop.

| intent | command |
|---|---|
| start everything | `make up`, then `make status` |
| stop | `make down` (keeps data volumes) |
| restart one / all | `make restart s=<service>` / `make restart`, then `make status` |
| what is running | `make status` (or `make ps`) |
| logs | `make logs s=<service> n=<lines>` — see below |
| all tests | `make test` |
| fresh base branch | `make fresh-main repos="<alias> ..."` (or `./angon-get-fresh-main.sh`) |
| roadmap view | `make roadmap` (`milestone=M2.5`, `format=md`) |

## Logs — summarize, never dump
- Never run `make logs-follow` (it never ends) and never print hundreds of log lines into the conversation.
- Up to ~100 lines for one service: `make logs s=<service> n=100` and summarize yourself.
- More than that, several services, or "find out why X fails": delegate to **angon-log-reader** with the exact
  command(s) (`make logs s=api n=1000`, …) and the question. It returns errors grouped by cause, first/last
  occurrence, counts and the relevant stack-trace heads.

## After a start or restart
Check `make status`. If a service is unhealthy or exited: read its last logs (as above), name the most likely
cause (port in use, missing env var — `envrun --check <repo>`, failed migration, build error), and propose the
fix. Do not loop restarts: at most one retry, then report.

## Safety
- Destructive docker cleanup outside this project (foreign containers, prune) and anything that needs `sudo`:
  hand the exact command to the user up front. Auto mode blocks it even with an ok, and `!` has no TTY for a
  sudo password, so the user runs it in a separate terminal.
- "Port is already allocated" while `docker ps` shows nothing on it: check who holds it (`ss -ltnp`); another
  docker engine on the host (e.g. a native dockerd next to Docker Desktop in WSL) hides its containers from
  this CLI.
- `down -v`, `reset-db` or anything that deletes data: only when the user explicitly asks, after saying what
  will be lost.
- If env vars are missing, give the user the variable names and where they go (the repo's `.env`, or an
  `export` in `~/.bashrc` for a remote resource); never ask for values in chat.
- In a task, record what you ran and what you found in the task memo; save long log excerpts the user wants
  kept to the task's `logs/` (never `/tmp`).
