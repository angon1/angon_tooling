## Databases
{{db_list}}

- Index: `docs/db/README.md`. Schema maps (`docs/db/<db>/schema.md`) are generated from the live catalog —
  read the map for schema questions; never edit it by hand.
- **Live data, query plans, index analysis, DB health → delegate to `angon-db-specialist`.** Only it has the
  database MCP servers; neither you nor other specialists connect to a database directly. Other specialists
  read the schema map, and report when they need live data.
- Schema changes go through migrations in the owner repo (its specialist writes them). After a migration
  is applied, run `/angon-update-db-map <db>`. Session start flags a map whose alembic revision is stale.
- "Check X in the qa database" → brief `angon-db-specialist` with the database by name (`qa`). The
  tooling builds the connection from the configured variable names: a local database from its repo's `.env`,
  a remote one from the user's system env. Nobody reads, prints or needs the password.
- If a variable is missing, `.claude/angon/bin/dbmcp check <db>` prints exactly which names the user must add
  and where (repo `.env`, or `export` in `~/.bashrc` + restart). Never ask for a credential in chat.
  It also probes the server. dbmcp runs on the host, so a compose database needs its host-side URL
  (localhost + the published port), not the in-network one (`db:5432`). The container must be running.
- The MCP servers are defined inline in the specialist's agent file (there is no `.mcp.json`). Claude Code
  starts them only in a trusted project folder; if the specialist reports missing database tools while
  `dbmcp check` passes, the user must accept the trust dialog for project_dir.
- Writes are possible only on a local read_write database, through `angon-<db>_rw`, and each one asks the user.
