## Environment variables
- **Where the values live:** `envs/shared.env` (all repos) and `envs/<alias>.env` (one repo). These are private
  and outside every repo. Repos keep only `.env.example`.
- **`.env.example` = working local defaults.** It lists every name with a value that brings the local stack up
  as-is. That includes dev-only credentials of throwaway local containers (e.g. `POSTGRES_PASSWORD=angon`)
  and host-side URLs (`localhost:<published port>`). Writing those is fine and expected. Mark them with a
  `# dev-only` comment. Real, shared or remote credentials and API keys never go there: leave them empty.
- **Using the values:** run any command that needs config through
  `.claude/angon/bin/envrun <alias> -- <command>`, e.g. `envrun api -- uv run pytest` or
  `envrun infra -- docker compose up -d`. `shared.env` is always loaded too.
  For pipelines, use `envrun api -- sh -c '...'`.
- **Never read, print, copy or write env values.** No `cat`/`source`/Read of `*.env` files, no echoing
  secrets, no pasting values into code, configs, tests, task files or chat. A guard hook blocks the obvious
  cases. Code reads config from environment variables only.
- **Names are fine:**
  - `envrun --names <alias>` lists the defined names (values masked);
  - `envrun --check <alias>` compares them with the repo's `.env.example`;
  - `envrun --sync <alias>` adds missing names and fills empty ones with the `.env.example` defaults. Values
    that are already set are never touched. A database env alias syncs from its owner repo's example.
- **Missing variable:**
  - add it to the repo's `.env.example` (name plus its local default, or empty for a real secret);
  - run `--sync`;
  - if it is a real secret, ask the user to fill it in in `envs/<alias>.env` themselves. Never ask for a
    secret in chat.
