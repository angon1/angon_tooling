---
description: Dockerfile conventions for a service repo
stack_tokens: docker
---
## Rules
- One `Dockerfile` at the repo root. The image must build from the repo alone (`docker build .`), with no references to sibling repos.
- Multi-stage builds; the final stage is minimal (slim/alpine) and runs as a non-root user.
- Keep a `.dockerignore` (at least `.git`, `.venv`, `node_modules`, `__pycache__`, `.env`, `dist`/build output).
- No secrets in images or build args. Config comes from env at runtime.
- A container that writes into a mounted host dir (project_dir, a task's `tmp/`) runs with
  `--user "$(id -u):$(id -g)"`, so the files it leaves are not root-owned.
- Clean up only what you created: never `docker image|volume|system prune` or remove containers you did not
  start (they may belong to other projects on the host).

## Knowledge
- Order layers for caching: dependency manifests + lockfile → install deps → copy source → build.
- Pin base images to a minor version, and **check the current one instead of recalling it** (Docker Hub tags, or the project's release page). Use the current LTS for Node and the current major for Postgres unless the project pins otherwise.
- Expose one port and declare it with `EXPOSE`. The app binds `0.0.0.0` inside the container.
- `HEALTHCHECK` is optional when compose defines a healthcheck; prefer defining it in compose.
- Test a build locally with `docker build -t <name>:dev .` and `docker run --rm -p <port>:<port> <name>:dev`.
