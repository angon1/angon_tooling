---
name: angon-update-db-map
description: Regenerate the schema map of one or all databases (docs/db/<db>/schema.md + schema.json) from the live catalog — deterministic, read-only, no LLM summarizing. Use after a migration, when session start reports a stale DB map, or when the user asks to refresh a database map.
argument-hint: "<db> | all"
---

# angon-update-db-map

Arguments: `$ARGUMENTS` (a database name from `docs/db/README.md`, or `all`).

1. Run `.claude/angon/bin/dbmcp list` to see the databases. For `all`, repeat steps 2–3 for
   each one.
2. Run `.claude/angon/bin/dbmcp map <db>`.
   - It builds the connection from the env (a local database: its repo's `.env`; a remote one: the system
     env), reads the catalog in one read-only transaction, and writes
     `schema.md` + `schema.json` to the database's map path.
   - If env vars are missing, it changes nothing and prints which variable names the user must add, where (the
     repo's `.env`, or an `export` in `~/.bashrc`), in which format. Relay exactly that to the user. Never ask for values in chat, and
     never read env files.
   - Before connecting it probes the server. A local database that is not running ("nothing accepts
     connections"): offer to start the stack (`/angon-ops`, `make up`) and retry once it is up.
     A host that "looks like a compose service name": dbmcp runs on the host, so the env file needs the
     host-side URL (localhost + the published port). Relay the message, and let the user fix the value.
   - Other connection errors: report them as printed (they never contain the password) and stop.
3. Report the change summary it printed (tables added/removed, column changes, alembic revision).
4. If the change affects an API (new or changed columns behind endpoints), mention that
   `docs/api-contracts.md` or the repo maps may need `/angon-update-project-map` or
   `/angon-update-repo-map <repo>`.
