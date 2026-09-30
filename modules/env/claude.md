## Environment variables
- **Where the values live:** `envs/shared.env` (all repos) and `envs/<alias>.env` (one repo). These are private
  and outside every repo. Repos keep only `.env.example` with names and safe defaults.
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
  - `envrun --sync <alias>` appends missing names from `.env.example`, with their example defaults.
- **Missing variable:**
  - add it to the repo's `.env.example` (name plus a safe default or empty value);
  - run `--sync`;
  - ask the user to fill in the real value in `envs/<alias>.env` themselves. Never ask for a secret in chat.
