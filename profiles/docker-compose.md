---
description: Infra repo holding the multi-service docker compose setup (no application code)
stack_tokens: docker-compose
---
## Rules
- `compose.yaml` builds services from sibling repo dirs (`build: { context: ../<repo> }`). Paths assume the project_dir layout — document that in the README.
- Every service has a `healthcheck`. Dependents use `depends_on: { <svc>: { condition: service_healthy } }`.
- Config comes from the environment: compose interpolates `${VAR}` from the process env. Run compose through the project's env loader when one exists (angon: `envrun <alias> -- docker compose ...`), otherwise from a git-ignored `.env`. `.env.example` lists every variable with safe dev defaults and is kept in sync.
- Pass config into containers with `environment:` + `${VAR}` interpolation, so the values come from the process
  env (envrun). Avoid `env_file:` pointing at a repo-local dotenv: values loaded through envrun never reach
  those containers, and the same variable ends up with two sources. If an `env_file:` is unavoidable, it must be
  git-ignored and documented as the only source of those variables.
- **No credentials in tracked compose text, not even interpolated:** never write
  `postgresql://user:${DB_PASSWORD}@db:5432/app`-style URLs in `compose.yaml` (secret scanners such as
  GitGuardian flag them as hard-coded passwords). Pass a whole `DATABASE_URL: ${DATABASE_URL}` from the env, or
  the components (`DB_USER`, `DB_PASSWORD`, …) and let the app build the URL.
- Data lives in named volumes (e.g. the Postgres data dir), never bind-mounted into the repo.
- Host ports are configurable (`"${API_HOST_PORT:-8000}:8000"`), with the defaults listed in `.env.example`. Other local projects often hold 5432/8000.
- Validate before committing: `docker compose config -q`.

## Knowledge
- Service-to-service URLs use compose service names (`http://api:8000`), not localhost. Host access goes through published ports.
- Postgres healthcheck: `pg_isready -U $$POSTGRES_USER -d $$POSTGRES_DB` (`$$` escapes `$` in compose).
- Run migrations with a one-shot service or the api's entrypoint (`alembic upgrade head` before starting the server). Pick one and document it.
- Useful commands: `docker compose up -d --build`, `docker compose logs -f <svc>`, `docker compose down -v` (also drops volumes — destructive).
- Smoke test in CI: `docker compose config -q && docker compose build`. An optional `up --wait` with healthchecks gives an end-to-end check.
