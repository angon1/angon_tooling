## Environment variables
- **Env values never enter your context or any file** unless the access mode below opens them: no Read/`cat`/`source`
  of `.env` files, no `echo $SECRET`, no values in files or chat (guarded). Never print a container's env
  (`docker compose exec <svc> env`, `docker inspect` without `--format`): unguarded.
{{env_access_list}}
- `.claude/angon/bin/envrun <repo> -- <command>` runs with a repo's env (`envrun --help`). New variables: the repo's
  `.env.example` (its rules load when you open it). Never ask for a secret in chat.
