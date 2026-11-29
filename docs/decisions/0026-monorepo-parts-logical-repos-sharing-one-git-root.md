# 0026 — Monorepo parts: logical repos sharing one git root (v1 sequential)

- **Status:** accepted; partly superseded by [0029](0029-parallel-work-on-git-worktrees-per-task.md)
  (decision 4, for worktree-enabled git roots only)
- **Date:** 2026-11-26
- **Decided by:** project owner, 2026-11-26, task #0169 (M7a plan, task #0168; plan accepted)
- **Relates to:** ADR 0013 (one agent per repo, contracts), ADR 0021 (config schema 3)

## Context
A monorepo holds several services in one git repo. angon models one repo per `repos[]` entry and schedules one
agent per repo; two entries pointing into one working tree would run in parallel on the same checkout, branch and
index. Most of the model is already keyed on `repos[].path` (gate, render, envrun, contracts), so a subdir path
almost works; what is missing is the notion of "same git repo".

## Decision
1. A **part** is a plain `repos[]` entry whose `path` is a subdir of a git repo. No new config key; schema stays 3.
2. Each repo's **git root** is derived whenever the config is read (validated load and the tasks reader): the nearest dir from the repo path up to project_dir
   (exclusive) that has a `.git` entry; none → the repo's own path. Kept in memory only, never written.
3. Repo paths must not overlap: an equal or nested path is a config error.
4. **v1 is sequential**: all parts of one git root are one busy unit. `next` holds a ready task on a part while a
   task on another part of the same root is in progress, or already picked for `parallel`; the reason names the
   root.
5. A task touching two parts of one root works on **one branch and one PR** in that repo (implemented in #0170).

## Consequences
- Monorepo services get their own specialist, path rule, test/lint command and contracts with no new config.
- No parallelism inside one monorepo; parallel parts need a worktree per task (v2, post-1.0, own ADR).
- Whole-repo git operations (gate, uncommitted rows, fresh-main, githooks, status) are scoped or deduplicated
  per root in #0170/#0171.

## Alternatives considered
- An explicit `git_root`/`monorepo` key: redundant with what git already says, a schema change. Rejected.
- `git rev-parse --show-toplevel` per repo: same answer, but a subprocess on every config load and a git binary in
  tests. A `.git` lookup bounded by project_dir gives it without either.
