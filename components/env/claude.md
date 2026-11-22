## Environment variables
- **Env access per repo** (`env.access`, `repos[].env_access`; the guard reads the config at every call):
{{env_access_list}}
  - `forbidden`: every rule below holds.
  - `local`: as forbidden, but you may read and write `<repo>/.env.local` (top level, gitignored: add
    `.env.local` to the repo's `.gitignore` first if it is missing). Put your own local overrides there; `envrun`
    loads it over `.env`. Never touch `.env` itself.
  - `allowed`: you may read and edit the repo's env files and print their values when the task needs it. Values
    still never go into tracked files, commits, task files or chat beyond what the task needs.
  - A blocked command names the repo and its mode. Name env files by their path from project_dir: a relative env
    path in a line with `cd` takes the strictest mode.
- **Local values live only in each repo's `.env`.** It is gitignored and copied from `.env.example`; the only
  other source is an optional gitignored `<repo>/.env.local` with overrides. Tools in the repo read them
  themselves (compose reads `<repo>/.env`, the app's settings loader reads its `.env`). For a command that does
  not, use `.claude/angon/bin/envrun <repo> -- <command>`. It loads `<repo>/.env`, then `<repo>/.env.local` if
  it exists, over the process env, e.g. `envrun api -- uv run pytest`. For pipelines, use
  `envrun api -- sh -c '...'`.
- **`.env.example` = working local defaults.** It lists every name with a value that brings the local stack up
  as-is. That includes dev-only credentials of throwaway local containers (e.g. `POSTGRES_PASSWORD=angon`)
  and host-side URLs (`localhost:<published port>`). Mark them with a `# dev-only` comment. Real, shared or
  remote credentials and API keys never go there: leave them empty.
- **Remote resources** (QA/staging databases, external API keys) are never in a file. The user exports them in
  `~/.bashrc`, and the config maps a key to the variable NAME:
{{system_env_list}}
  - Use one by its variable in a command (`curl -H "X-Api-Key: $NAME" ...`), or a database by its name through
    the db tooling. Never print, check by hand, copy or store the value.
  - `envrun --system` shows which names are set. For a missing one, tell the user exactly which
    `export NAME=...` to add to `~/.bashrc`, and that Claude Code must be restarted to see it.
  - A new remote resource: add the key and the name to `system_env` in the config (names only).
- **Never read, print, copy or write env values** unless the mode above opens them. No `cat`/`source`/Read of
  `.env` files, no `echo $SECRET`, no pasting values into code, configs, tests, task files or chat. A guard
  hook blocks the obvious cases. Code reads config from environment variables only.
- **Never print a container's env** either: no `docker compose exec <svc> env|printenv`, no `docker inspect`
  without a `--format` that picks non-env fields. The guard does not block these; the rule does.
- **Names are fine:**
  - `envrun --names <repo>` lists the names in `<repo>/.env` (values masked);
  - `envrun --check <repo>` compares them with the repo's `.env.example`;
  - `envrun --sync <repo>` creates `<repo>/.env` from `.env.example` if it is missing (only when git ignores
    it), adds missing names and fills empty ones with the defaults. Values that are already set are never
    touched;
  - `envrun --prune <repo>` lists the names `.env.example` no longer has; `--prune <repo> --yes` removes them
    (after the user's ok).
- **Missing variable:**
  - add it to the repo's `.env.example` (name plus its local default, or empty for a real secret);
  - run `--sync`;
  - if it is a real secret, ask the user to fill it in in `<repo>/.env` themselves. Never ask for a secret in
    chat.
- A repo with its own convention (direnv, a secret manager) keeps it. That is recorded in its repo rules,
  which win over this section.
