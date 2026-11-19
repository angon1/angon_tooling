# Features

What this repo does now: one file per capability, requirements with scenarios. It changes in the same task
as the behavior it describes.

| capability | file | one line |
|---|---|---|
| claude-code-compat | [claude-code-compat.md](claude-code-compat.md) | session status warns when Claude Code is outside the tested version range; the context monitor says once when it cannot read token usage from a large transcript |
| code-index | [code-index.md](code-index.md) | `code_index.py build|query|explain`: deterministic code index (Python `ast`, TS/JS regex, contract edges from the registry) queried instead of a map; fixture overlay `indexed` (map variant (c)) |
| contracts | [contracts.md](contracts.md) | config key `contracts`: the registry of contract files (provider source, consumer copies), validated with every finding at once, read through `angon.contracts.registry`; `discover --deep` proposes a registry from same-hash copies across repos (adopt confirms it); `contracts.py list/show/who-consumes`; freeze; `contracts.py diff [--task]` with additive/breaking classification (`angon.contracts.openapi.classify`); `contracts.py check [--task]` and the state file `.claude/angon/state/contracts.json`; drift alert at session start (state file stale by base shas); `tasks.py close` checks (`--additive`, `--skip`); where agents read shapes (`contracts.py show`, `docs/api-contracts.md` narrative only) and what briefs carry |
| env-guard | [env-guard.md](env-guard.md) | hook that keeps env values out of context: env files (also `.envrc`, `/proc/*/environ`), dumps (also `compose config`), repo `.env` names under envrun; env access modes per repo (allowed / local / forbidden) |
| evals | [evals.md](evals.md) | `scripts/run_evals.py` runs eval scenarios k times per arm with headless Claude Code on the fixture: rate, checks on artifacts and transcript, process measures (reads, greps, map queries, tokens), models, version and cost; `--dry-run`; map eval on four map arms incl. `angon-graphify` |
| fixture | [fixture.md](fixture.md) | `scripts/make_fixture.py` builds the offline shop fixture project (api, web, worker) with a contract copy that equals its source |
| git-guard | [git-guard.md](git-guard.md) | hook that enforces the git rules on the agent's Bash commands (plausible mistakes: no PR merges, no moves or pushes of the base branch, no switching off the pre-push or commit-msg hook), plus the git hooks render installs: pre-push (L2) and commit-msg (commit subject format) |
| hud | [hud.md](hud.md) | optional statusLine module: in-progress task(s) with the next memo step (`hud.max_tasks`), model, context %, branch of the task's repos, open PRs, usage, contract drift (from the state file); never fails, fits `COLUMNS` |
| permissions | [permissions.md](permissions.md) | rendered permission rules: allowlist, each repo's git level as ask/allow rules (ADR 0005), config passthrough |
| render | [render.md](render.md) | `angon.py render`: manifest entries outside project_dir are ignored; the `angon/` library is copied to `.claude/angon/lib/` |
| roadmap | [roadmap.md](roadmap.md) | `roadmap.py` / `make roadmap`: read-only milestone, backlog and ideas views over `task.json`, box text fitted to the terminal, Markdown, or the auto-refreshing `tasks/ROADMAP.html` written by `build-map` |
| tasks | [tasks.md](tasks.md) | the `angon.tasks` library with `tasks.py` as its CLI; task graph rules: dead dependencies in `replan`, insert-before, parent cycles, idea children, container start, broken links on the status page, batch prevalidation, writer lock, `close` as the one way to done, `closed` timestamp, `stats` report (process and outcome metrics) |
| versioning | [versioning.md](versioning.md) | `VERSION`, `angon.py --version`, `python3 -m angon --version`, the version in the instance manifest, the local test matrix result for releases |
