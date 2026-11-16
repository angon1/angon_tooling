# 0007 — Env access modes per repo: allowed, local, forbidden

- **Status:** accepted; narrowed by [0008](0008-narrowings-after-the-v0-2-0-review.md) (glob words by name, `find`/`xargs`/`env -C` not followed,
  `.env.local` in Vite/Next repos)
- **Date:** 2026-11-16
- **Decided by:** project owner, 2026-11-16, task #0048 (modes decided in task #0028)
- **Relates to:** [0004](0004-l1-covers-plausible-mistakes-only.md) (supersedes none)

## Context
The env guard (`modules/env/hooks/env_guard.py`) blocks every env file, every environment dump and the printing
of mapped secret names, in every repo, plus a static permission rule `Read(./**/.env)`. That fits a repo with
real or shared credentials. It gets in the way of a repo whose `.env` holds only throwaway local values, where
the agent cannot debug a config problem without asking the user, and of a team that wants the agent to keep its
own local overrides in a file without touching the user's `.env`.

The guard is an accident guard, not a security boundary (ADR 0004): it stops plausible mistakes, and what it
cannot read passes or is treated strictly.

## Options
1. **Keep one global rule.** Simple; no way to open a throwaway `.env`.
2. **A global on/off switch.** Opening one repo opens all of them, including ones with real credentials.
3. **A mode per repo with a project default:** `allowed` (the repo's env files and dumps are open), `local`
   (only the repo's gitignored `<repo>/.env.local` is open; `envrun` layers it over `.env`), `forbidden` (today's
   guard). The guard maps each touched path to a repo.

## Decision
Option 3. Config: `env.access` (project default) and `repos[].env_access` (override); values `allowed`,
`local`, `forbidden`; default `forbidden`, so existing projects keep today's behaviour. An unknown value is
rejected by `apply-config` and `render`.

The guard resolves a mode as follows:
- a file inside a repo → that repo's mode; a file outside every repo → the project default;
- the process / system env (dumps, mapped system names, `/proc/*/environ`) → the project default;
  `envrun <repos> -- <dump>` → the strictest of the default and the named repos;
- a target it cannot place in one repo → the strictest of all configured modes: a relative env path in a Bash
  line that contains `cd` (the guard does not track `cd`), Grep/Glob above the repos, an unparseable command,
  `compose config` run outside a repo.

Relative paths resolve against the event cwd (`git -C <dir>`: that dir). `local` opens only a top-level
`<repo>/.env.local` that git ignores. The `Read(./**/.env)` deny is rendered from the config: unchanged when no
repo is `allowed`, per non-allowed repo otherwise.

The guard reads the modes from the config at every call. The agent learns them from one generated list in the
env section of `CLAUDE.md` (default and per-repo modes, what each allows) and from the block message, which
names the repo, its mode and what that mode opens. No per-repo template lines.

## Consequences
- In an `allowed` repo real values enter the agent's context and the session transcript. That is the owner's
  choice per repo; the rendered rules still forbid copying values into tracked files, commits, task files or chat.
- The guard gains a repo lookup but no shell state: no `cd` tracking (ADR 0004). A `cd` plus a relative env
  path is treated strictly, so an agent in an `allowed` repo names files by their path from project_dir.
- Revisit if a repo needs finer modes (per file, read-only) or if the strictest fallback blocks too much.
