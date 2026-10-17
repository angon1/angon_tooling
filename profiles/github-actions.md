---
description: GitHub Actions CI workflows
stack_tokens: github-actions
---
## Rules
- CI lives in `.github/workflows/ci.yml` and runs on `push` and `pull_request` to the base branch. Jobs: lint, test (and build where relevant).
- CI runs the **same commands** as local development (e.g. `uv run pytest`, `npm test`). No CI-only magic.
- Services a test needs (e.g. Postgres) run as `services:` containers with healthchecks — not mocked away.
- No secrets in workflow files. Use repository secrets, and only when truly needed.

## Knowledge
- Pin actions to their **current** major version. Check it, don't recall it: `gh api repos/<owner>/<action>/releases/latest --jq .tag_name`.
  As of 2026-09: `actions/checkout@v7`, `actions/setup-node@v7` (with `cache: npm`), `astral-sh/setup-uv@v10.2.0` (with `enable-cache: true`). Note: setup-uv publishes no floating major tag (`@v10` fails at "Set up job"), so pin the full version.
  A "Node.js XX is deprecated" annotation in a run means an action is outdated — bump it.
- Postgres service: image `postgres:<ver>`, `env` POSTGRES_USER/PASSWORD/DB, `ports: ["5432:5432"]`, `options: --health-cmd pg_isready --health-interval 5s --health-retries 10`. Tests connect via `localhost:5432`.
- Use `concurrency: { group: ci-${{ github.ref }}, cancel-in-progress: true }` to cancel superseded runs.
- Check workflow status with `gh run list` / `gh run view <id> --log-failed`.
